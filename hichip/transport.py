"""Pure Python HiChip/PPCS-compatible LAN transport.

This module implements the byte-level protocol recovered from
``libHiChipP2P.so``.  It deliberately implements the same-subnet direct path;
cloud registration, NAT traversal, relay fallback, IPv6 and super-device modes
are outside its scope.
"""

from dataclasses import dataclass, field
import re
import socket
import struct
import threading
import time
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


FRAME_HELLO = 0xF100
FRAME_HELLO_ACK = 0xF101
FRAME_LAN_SEARCH = 0xF130
FRAME_PUNCH = 0xF141
FRAME_P2P_READY = 0xF142
FRAME_DATA = 0xF1D0
FRAME_DATA_ACK = 0xF1D1
FRAME_ALIVE = 0xF1E0
FRAME_ALIVE_ACK = 0xF1E1
FRAME_CLOSE = 0xF1F0

DATA_MARKER = 0xD1
MAX_FRAGMENT_SIZE = 1024
MAX_ACK_SEQUENCES = 24
DEFAULT_DISCOVERY_PORT = 32108

_FRAME_HEADER = struct.Struct(">HH")
_DATA_HEADER = struct.Struct(">BBH")
_UID_PATTERN = re.compile(r"^([A-Za-z]+)-(\d+)-([A-Za-z]+)$")


class TransportError(Exception):
    """Base class for transport failures."""


class ProtocolError(TransportError):
    """A received datagram is not a valid HiChip transport frame."""


class HandshakeTimeout(TransportError):
    """No matching camera completed the LAN handshake in time."""


class TransportTimeout(TransportError):
    """A reliable read or write exceeded its deadline."""


class SessionClosed(TransportError):
    """The operation requires a running session."""


@dataclass(frozen=True)
class P2PFrame:
    frame_type: int
    body: bytes = b""

    def pack(self) -> bytes:
        if not 0 <= self.frame_type <= 0xFFFF:
            raise ValueError("frame_type must fit in uint16")
        if len(self.body) > 0xFFFF:
            raise ValueError("frame body exceeds uint16 length")
        return _FRAME_HEADER.pack(self.frame_type, len(self.body)) + self.body

    @classmethod
    def unpack(cls, datagram: bytes) -> "P2PFrame":
        if len(datagram) < _FRAME_HEADER.size:
            raise ProtocolError("truncated F1 frame header")
        frame_type, body_length = _FRAME_HEADER.unpack_from(datagram)
        if len(datagram) != _FRAME_HEADER.size + body_length:
            raise ProtocolError(
                "F1 frame length mismatch: header says %d, datagram has %d"
                % (body_length, len(datagram) - _FRAME_HEADER.size)
            )
        return cls(frame_type, datagram[_FRAME_HEADER.size:])


@dataclass(frozen=True)
class DataFragment:
    channel: int
    sequence: int
    payload: bytes


@dataclass(frozen=True)
class AckFrame:
    channel: int
    sequences: Tuple[int, ...]


def encode_device_id(uid: str) -> bytes:
    """Encode ``PREFIX-123456-SUFFIX`` as the native 20-byte DID structure."""
    match = _UID_PATTERN.fullmatch(uid)
    if match is None:
        raise ValueError("UID must have the form LETTERS-DECIMAL-LETTERS")
    prefix, number_text, suffix = match.groups()
    prefix_bytes = prefix.encode("ascii")
    suffix_bytes = suffix.encode("ascii")
    number = int(number_text, 10)
    if len(prefix_bytes) > 8 or len(suffix_bytes) > 8:
        raise ValueError("UID prefix and suffix must each fit in 8 ASCII bytes")
    if not 0 <= number <= 0xFFFFFFFF:
        raise ValueError("UID decimal component must fit in uint32")
    return struct.pack(">8sI8s", prefix_bytes, number, suffix_bytes)


def decode_device_id(encoded: bytes) -> str:
    if len(encoded) != 20:
        raise ValueError("binary device ID must be exactly 20 bytes")
    prefix, number, suffix = struct.unpack(">8sI8s", encoded)
    try:
        prefix_text = prefix.rstrip(b"\x00").decode("ascii")
        suffix_text = suffix.rstrip(b"\x00").decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError("binary device ID contains non-ASCII text") from exc
    return "%s-%06d-%s" % (prefix_text, number, suffix_text)


def pack_data_frame(channel: int, sequence: int, payload: bytes) -> bytes:
    if not 0 <= channel <= 0xFF:
        raise ValueError("channel must fit in uint8")
    if not 0 <= sequence <= 0xFFFF:
        raise ValueError("sequence must fit in uint16")
    if len(payload) > MAX_FRAGMENT_SIZE:
        raise ValueError("data fragment exceeds %d bytes" % MAX_FRAGMENT_SIZE)
    body = _DATA_HEADER.pack(DATA_MARKER, channel, sequence) + bytes(payload)
    return P2PFrame(FRAME_DATA, body).pack()


def unpack_data_frame(frame: P2PFrame) -> DataFragment:
    if frame.frame_type != FRAME_DATA:
        raise ProtocolError("expected F1D0 data frame")
    if len(frame.body) < _DATA_HEADER.size:
        raise ProtocolError("truncated F1D0 body")
    marker, channel, sequence = _DATA_HEADER.unpack_from(frame.body)
    if marker != DATA_MARKER:
        raise ProtocolError("unexpected F1D0 marker 0x%02x" % marker)
    payload = frame.body[_DATA_HEADER.size:]
    if len(payload) > MAX_FRAGMENT_SIZE:
        raise ProtocolError("F1D0 fragment exceeds %d bytes" % MAX_FRAGMENT_SIZE)
    return DataFragment(channel, sequence, payload)


def pack_ack_frame(channel: int, sequences: Iterable[int]) -> bytes:
    if not 0 <= channel <= 0xFF:
        raise ValueError("channel must fit in uint8")
    values = tuple(sequences)
    if not values or len(values) > MAX_ACK_SEQUENCES:
        raise ValueError("ACK must contain between 1 and %d sequences" % MAX_ACK_SEQUENCES)
    if any(not 0 <= value <= 0xFFFF for value in values):
        raise ValueError("ACK sequence must fit in uint16")
    body = _DATA_HEADER.pack(DATA_MARKER, channel, len(values))
    body += struct.pack(">%dH" % len(values), *values)
    return P2PFrame(FRAME_DATA_ACK, body).pack()


def unpack_ack_frame(frame: P2PFrame) -> AckFrame:
    if frame.frame_type != FRAME_DATA_ACK:
        raise ProtocolError("expected F1D1 ACK frame")
    if len(frame.body) < _DATA_HEADER.size:
        raise ProtocolError("truncated F1D1 body")
    marker, channel, count = _DATA_HEADER.unpack_from(frame.body)
    if marker != DATA_MARKER:
        raise ProtocolError("unexpected F1D1 marker 0x%02x" % marker)
    if not 1 <= count <= MAX_ACK_SEQUENCES:
        raise ProtocolError("invalid F1D1 ACK count %d" % count)
    expected_length = _DATA_HEADER.size + 2 * count
    if len(frame.body) != expected_length:
        raise ProtocolError("F1D1 ACK count does not match body length")
    sequences = struct.unpack_from(">%dH" % count, frame.body, _DATA_HEADER.size)
    return AckFrame(channel, tuple(sequences))


def _future_distance(sequence: int, expected: int) -> int:
    return (sequence - expected) & 0xFFFF


@dataclass
class _PendingTransmission:
    datagram: bytes
    last_sent: float
    retries: int = 0


@dataclass
class _ChannelState:
    tx_next: int = 0
    tx_unacked: Dict[int, _PendingTransmission] = field(default_factory=dict)
    rx_expected: int = 0
    rx_pending: Dict[int, bytes] = field(default_factory=dict)
    rx_buffer: bytearray = field(default_factory=bytearray)
    ack_pending: List[int] = field(default_factory=list)


class HiChipTransport:
    """A direct-LAN reliable HiChip transport session.

    Use :meth:`connect` to construct an active instance.  All socket work runs
    in one receiver/maintenance thread after the synchronous handshake.
    """

    def __init__(
        self,
        sock: socket.socket,
        peer: Tuple[str, int],
        uid: str,
        *,
        send_window: int = 16,
        retransmit_timeout: float = 0.25,
        max_retries: int = 20,
        ack_flush_interval: float = 0.02,
        heartbeat_interval: float = 0.32,
        peer_timeout: float = 5.0,
        receive_window: int = 4096,
    ):
        if send_window <= 0 or receive_window <= 0:
            raise ValueError("send_window and receive_window must be positive")
        self.uid = uid
        self.device_id = encode_device_id(uid)
        self.peer = peer
        self._socket = sock
        self._send_window = send_window
        self._retransmit_timeout = retransmit_timeout
        self._max_retries = max_retries
        self._ack_flush_interval = ack_flush_interval
        self._heartbeat_interval = heartbeat_interval
        self._peer_timeout = peer_timeout
        self._receive_window = min(receive_window, 0x7FFF)
        self._channels: Dict[int, _ChannelState] = {}
        self._condition = threading.Condition(threading.RLock())
        self._send_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._running = True
        self._closing = False
        self._failure: Optional[BaseException] = None
        now = time.monotonic()
        self._last_received = now
        self._last_heartbeat = now
        self._socket.settimeout(self._ack_flush_interval)
        self._thread = threading.Thread(
            target=self._receiver_loop,
            name="HiChipTransport-%s:%d" % peer,
            daemon=True,
        )
        self._thread.start()

    @classmethod
    def connect(
        cls,
        uid: str,
        *,
        camera_ip: Optional[str] = None,
        broadcast_addresses: Optional[Sequence[str]] = None,
        discovery_port: int = DEFAULT_DISCOVERY_PORT,
        local_address: Tuple[str, int] = ("0.0.0.0", 0),
        timeout: float = 5.0,
        probe_interval: float = 0.20,
        **transport_options,
    ) -> "HiChipTransport":
        """Discover and connect to ``uid`` on the local IPv4 network.

        Supplying ``camera_ip`` is recommended.  It is used both as a unicast
        discovery target and to derive the common /24 broadcast fallback.  A
        caller that knows the actual subnet broadcast should pass it through
        ``broadcast_addresses``.
        """
        if timeout <= 0 or probe_interval <= 0:
            raise ValueError("timeout and probe_interval must be positive")
        if not 1 <= discovery_port <= 65535:
            raise ValueError("discovery_port must be in 1..65535")
        device_id = encode_device_id(uid)
        targets: List[str] = []
        if camera_ip is not None:
            socket.inet_aton(camera_ip)
            targets.append(camera_ip)
            octets = camera_ip.split(".")
            if len(octets) == 4:
                targets.append(".".join(octets[:3] + ["255"]))
        if broadcast_addresses:
            targets.extend(broadcast_addresses)
        targets.append("255.255.255.255")
        targets = list(dict.fromkeys(targets))

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(local_address)
            # Windows otherwise turns an ICMP "port unreachable" for any one
            # broadcast/unicast probe into WSAECONNRESET on the next recvfrom.
            # UDP discovery must continue listening for the other targets.
            if hasattr(sock, "ioctl") and hasattr(socket, "SIO_UDP_CONNRESET"):
                sock.ioctl(socket.SIO_UDP_CONNRESET, False)
            peer = cls._perform_handshake(
                sock, device_id, targets, discovery_port,
                camera_ip, timeout, probe_interval,
            )
            return cls(sock, peer, uid, **transport_options)
        except BaseException:
            sock.close()
            raise

    @staticmethod
    def _perform_handshake(
        sock: socket.socket,
        device_id: bytes,
        targets: Sequence[str],
        discovery_port: int,
        camera_ip: Optional[str],
        timeout: float,
        probe_interval: float,
    ) -> Tuple[str, int]:
        search = P2PFrame(FRAME_LAN_SEARCH).pack()
        ready = P2PFrame(FRAME_P2P_READY, device_id).pack()
        alive = P2PFrame(FRAME_ALIVE).pack()
        alive_ack = P2PFrame(FRAME_ALIVE_ACK).pack()
        deadline = time.monotonic() + timeout
        next_probe = 0.0
        next_alive = float("inf")
        peer: Optional[Tuple[str, int]] = None

        while True:
            now = time.monotonic()
            if now >= deadline:
                raise HandshakeTimeout("no matching F141/F1E0 response before timeout")
            if peer is None and now >= next_probe:
                for target in targets:
                    # Native sends each LAN search twice.
                    sock.sendto(search, (target, discovery_port))
                    sock.sendto(search, (target, discovery_port))
                next_probe = now + probe_interval
            elif peer is not None and now >= next_alive:
                sock.sendto(alive, peer)
                next_alive = now + probe_interval

            wake_at = min(deadline, next_probe if peer is None else next_alive)
            sock.settimeout(max(0.001, min(0.10, wake_at - time.monotonic())))
            try:
                datagram, endpoint = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except ConnectionResetError:
                # A non-target discovery address may reject UDP while the
                # matching camera is still about to respond.
                continue
            try:
                frame = P2PFrame.unpack(datagram)
            except ProtocolError:
                continue

            if frame.frame_type == FRAME_PUNCH:
                if frame.body != device_id:
                    continue
                if camera_ip is not None and endpoint[0] != camera_ip:
                    continue
                peer = (endpoint[0], endpoint[1])
                for _ in range(3):
                    sock.sendto(ready, peer)
                    time.sleep(0.02)
                next_alive = time.monotonic()
                continue
            if peer is None or endpoint != peer:
                continue
            if frame.frame_type == FRAME_ALIVE:
                sock.sendto(alive_ack, peer)
                return peer
            if frame.frame_type == FRAME_ALIVE_ACK:
                return peer

    def _channel(self, channel: int) -> _ChannelState:
        if not 0 <= channel <= 7:
            raise ValueError("native configuration supports channels 0..7")
        state = self._channels.get(channel)
        if state is None:
            state = _ChannelState()
            self._channels[channel] = state
        return state

    def _check_running(self) -> None:
        if self._failure is not None:
            raise TransportError("transport failed") from self._failure
        if not self._running:
            raise SessionClosed("transport session is closed")

    def _send_raw(self, datagram: bytes) -> None:
        with self._send_lock:
            self._socket.sendto(datagram, self.peer)

    def _fail(self, error: BaseException) -> None:
        with self._condition:
            if self._failure is None and not self._closing:
                self._failure = error
            self._running = False
            self._condition.notify_all()

    def _receiver_loop(self) -> None:
        while self._running:
            try:
                datagram, endpoint = self._socket.recvfrom(65535)
                if endpoint != self.peer:
                    continue
                frame = P2PFrame.unpack(datagram)
                self._last_received = time.monotonic()
                self._handle_frame(frame)
            except socket.timeout:
                pass
            except ConnectionResetError:
                # Treat asynchronous UDP ICMP errors as packet loss.  Reliable
                # data retransmission and peer timeout handle the real failure.
                pass
            except OSError as exc:
                if not self._closing:
                    self._fail(exc)
                break
            except ProtocolError:
                # A malformed UDP datagram is isolated; it does not poison an
                # otherwise valid session.
                pass
            except BaseException as exc:
                self._fail(exc)
                break
            try:
                self._maintenance()
            except BaseException as exc:
                self._fail(exc)
                break

    def _handle_frame(self, frame: P2PFrame) -> None:
        if frame.frame_type == FRAME_DATA:
            self._handle_data(unpack_data_frame(frame))
        elif frame.frame_type == FRAME_DATA_ACK:
            self._handle_ack(unpack_ack_frame(frame))
        elif frame.frame_type == FRAME_ALIVE:
            self._send_raw(P2PFrame(FRAME_ALIVE_ACK).pack())
        elif frame.frame_type == FRAME_CLOSE:
            self._fail(SessionClosed("camera closed the transport session"))

    def _handle_data(self, fragment: DataFragment) -> None:
        flush = False
        with self._condition:
            state = self._channel(fragment.channel)
            state.ack_pending.append(fragment.sequence)
            flush = len(state.ack_pending) >= MAX_ACK_SEQUENCES
            distance = _future_distance(fragment.sequence, state.rx_expected)
            if distance == 0:
                state.rx_buffer.extend(fragment.payload)
                state.rx_expected = (state.rx_expected + 1) & 0xFFFF
                while state.rx_expected in state.rx_pending:
                    state.rx_buffer.extend(state.rx_pending.pop(state.rx_expected))
                    state.rx_expected = (state.rx_expected + 1) & 0xFFFF
                self._condition.notify_all()
            elif 0 < distance <= self._receive_window:
                state.rx_pending.setdefault(fragment.sequence, fragment.payload)
            # Old/duplicate packets are acknowledged again but not appended.
        if flush:
            self._flush_acks(fragment.channel)

    def _handle_ack(self, ack: AckFrame) -> None:
        with self._condition:
            state = self._channel(ack.channel)
            for sequence in ack.sequences:
                state.tx_unacked.pop(sequence, None)
            self._condition.notify_all()

    def _flush_acks(self, only_channel: Optional[int] = None) -> None:
        outgoing: List[bytes] = []
        with self._condition:
            channels = [only_channel] if only_channel is not None else list(self._channels)
            for channel in channels:
                state = self._channels.get(channel)
                if state is None:
                    continue
                while state.ack_pending:
                    values = state.ack_pending[:MAX_ACK_SEQUENCES]
                    del state.ack_pending[:len(values)]
                    outgoing.append(pack_ack_frame(channel, values))
        for datagram in outgoing:
            self._send_raw(datagram)

    def _maintenance(self) -> None:
        now = time.monotonic()
        self._flush_acks()
        retransmissions: List[bytes] = []
        with self._condition:
            for state in self._channels.values():
                for pending in state.tx_unacked.values():
                    if now - pending.last_sent < self._retransmit_timeout:
                        continue
                    if pending.retries >= self._max_retries:
                        raise TransportTimeout("reliable packet exceeded retry limit")
                    pending.retries += 1
                    pending.last_sent = now
                    retransmissions.append(pending.datagram)
        for datagram in retransmissions:
            self._send_raw(datagram)
        if now - self._last_heartbeat >= self._heartbeat_interval:
            self._send_raw(P2PFrame(FRAME_ALIVE).pack())
            self._last_heartbeat = now
        if self._peer_timeout and now - self._last_received >= self._peer_timeout:
            raise TransportTimeout("camera stopped responding to transport heartbeats")

    def write(self, channel: int, data: bytes, timeout: float = 5.0) -> int:
        """Reliably write bytes to one logical channel and wait for all ACKs."""
        payload = bytes(data)
        if not payload:
            return 0
        deadline = time.monotonic() + timeout
        owned_sequences: List[int] = []
        with self._write_lock:
            for offset in range(0, len(payload), MAX_FRAGMENT_SIZE):
                chunk = payload[offset:offset + MAX_FRAGMENT_SIZE]
                with self._condition:
                    state = self._channel(channel)
                    while len(state.tx_unacked) >= self._send_window:
                        self._check_running()
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            self._fail(TransportTimeout("write window did not drain"))
                            raise TransportTimeout("write window did not drain")
                        self._condition.wait(remaining)
                    self._check_running()
                    sequence = state.tx_next
                    state.tx_next = (state.tx_next + 1) & 0xFFFF
                    if sequence in state.tx_unacked:
                        self._fail(TransportError("sequence wrapped while still unacknowledged"))
                        raise TransportError("sequence wrapped while still unacknowledged")
                    datagram = pack_data_frame(channel, sequence, chunk)
                    state.tx_unacked[sequence] = _PendingTransmission(
                        datagram=datagram,
                        last_sent=time.monotonic(),
                    )
                    owned_sequences.append(sequence)
                try:
                    self._send_raw(datagram)
                except OSError as exc:
                    self._fail(exc)
                    raise TransportError("UDP send failed") from exc

            with self._condition:
                state = self._channel(channel)
                while any(sequence in state.tx_unacked for sequence in owned_sequences):
                    self._check_running()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self._fail(TransportTimeout("write was not fully acknowledged"))
                        raise TransportTimeout("write was not fully acknowledged")
                    self._condition.wait(remaining)
        return len(payload)

    def available(self, channel: int) -> int:
        with self._condition:
            return len(self._channel(channel).rx_buffer)

    def read(self, channel: int, size: int, timeout: Optional[float] = None) -> bytes:
        """Read up to ``size`` reassembled bytes, waiting for at least one byte."""
        if size < 0:
            raise ValueError("size must not be negative")
        if size == 0:
            return b""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._condition:
            state = self._channel(channel)
            while not state.rx_buffer:
                self._check_running()
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise TransportTimeout("read timed out")
                self._condition.wait(remaining)
            count = min(size, len(state.rx_buffer))
            result = bytes(state.rx_buffer[:count])
            del state.rx_buffer[:count]
            return result

    def read_exact(self, channel: int, size: int, timeout: Optional[float] = None) -> bytes:
        """Read exactly ``size`` bytes or raise :class:`TransportTimeout`."""
        if size < 0:
            raise ValueError("size must not be negative")
        deadline = None if timeout is None else time.monotonic() + timeout
        result = bytearray()
        while len(result) < size:
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise TransportTimeout("exact read timed out")
            result.extend(self.read(channel, size - len(result), remaining))
        return bytes(result)

    @property
    def is_running(self) -> bool:
        return self._running and self._failure is None

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            if self._running:
                try:
                    self._flush_acks()
                    self._send_raw(P2PFrame(FRAME_CLOSE).pack())
                except OSError:
                    pass
        finally:
            with self._condition:
                self._running = False
                self._condition.notify_all()
            self._socket.close()
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=1.0)

    def __enter__(self) -> "HiChipTransport":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
