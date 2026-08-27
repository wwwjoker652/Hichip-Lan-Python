"""Authenticated pure-Python client for HiChip TF-card recording downloads."""

from datetime import date
from pathlib import Path
import struct
import time
from typing import Callable, Optional

from .crypto import derive_v22_public_key, derive_v22_session_key, ext_decrypt, ext_encrypt
from .login import build_login_payload
from .protocol import COMMAND_MAGIC, DOWNLOAD_HEADER_SIZE, DOWNLOAD_MAGIC, CommandPacket
from .records import (
    DownloadInfo, MonthDays, RecordFile, build_day_query, build_month_query,
    build_start_download, build_stop_download, parse_download_info,
    parse_month_days, parse_record_page,
)
from .session import LOGIN_COMMAND, LOGIN_EXTENSION_FLAG, read_command
from .transport import HandshakeTimeout, HiChipTransport


QUERY_DAY = 0x418B
QUERY_MONTH = 0x4189
START_DOWNLOAD = 0x4131
STOP_DOWNLOAD = 0x4123
START_CHANNEL = 0x00100000


def _signed(value: int) -> int:
    return struct.unpack("<i", struct.pack("<I", value))[0]


class CameraCommandError(RuntimeError):
    def __init__(self, command: int, status: int):
        super().__init__("camera command 0x%08x failed with status %d" % (command, status))
        self.command = command
        self.status = status


class HiChipClient:
    def __init__(self, transport: HiChipTransport, key: bytes, *, timeout: float = 10.0):
        self.transport = transport
        self.key = key
        self.timeout = timeout
        self._closed = False

    @classmethod
    def connect(cls, uid: str, username: str, password: str, *,
                camera_ip: Optional[str] = None, connect_timeout: float = 8.0,
                command_timeout: float = 10.0, connect_attempts: int = 3) -> "HiChipClient":
        random_value = __import__("secrets").randbelow(0x7FFFFFFF)
        initial_key = derive_v22_session_key(uid, password, username, random_value)
        login = build_login_payload(username, password, uid, initial_key)
        request = CommandPacket(
            LOGIN_COMMAND, login.encrypted,
            field16=LOGIN_EXTENSION_FLAG | ((login.checksum & 0xFFFF) << 8),
            field20=random_value,
        )
        if connect_attempts < 1:
            raise ValueError("connect_attempts must be positive")
        for attempt in range(connect_attempts):
            try:
                transport = HiChipTransport.connect(
                    uid, camera_ip=camera_ip, timeout=connect_timeout
                )
                break
            except HandshakeTimeout:
                if attempt + 1 == connect_attempts:
                    raise
                # Some firmware needs a short cooldown after the preceding
                # client closes before it answers F141 again.
                time.sleep(1.0)
        try:
            transport.write(0, request.pack(), timeout=command_timeout)
            response = read_command(transport, 0, command_timeout)
            status = _signed(response.field12)
            if response.command != LOGIN_COMMAND or status < 0:
                raise CameraCommandError(response.command, status)
            key = derive_v22_public_key(
                uid, username, password, login.user_challenge, login.password_challenge
            )
            return cls(transport, key, timeout=command_timeout)
        except BaseException:
            transport.close()
            raise

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self.transport.close()

    def __enter__(self) -> "HiChipClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def send_command(self, command: int, payload: bytes = b"", *, encrypted: bool = True) -> None:
        wire_payload = ext_encrypt(payload, self.key) if encrypted else payload
        self.transport.write(0, CommandPacket(command, wire_payload).pack(), timeout=self.timeout)

    def receive_command(self, expected: Optional[int] = None, *,
                        encrypted: bool = True, timeout: Optional[float] = None,
                        check_status: bool = True) -> CommandPacket:
        response = read_command(self.transport, 0, self.timeout if timeout is None else timeout)
        if expected is not None and response.command != expected:
            raise ValueError("expected response 0x%08x, got 0x%08x" % (expected, response.command))
        status = _signed(response.field12)
        if check_status and status < 0:
            raise CameraCommandError(response.command, status)
        payload = ext_decrypt(response.payload, self.key) if encrypted and response.payload else b""
        return CommandPacket(response.command, payload, response.field12,
                             response.field16, response.field20)

    def query_records(self, day: date, event_type: int = 0, *,
                      prime_month: bool = True) -> list[RecordFile]:
        # The official client always primes the firmware's record index with a
        # month query before requesting a day.
        if prime_month:
            self.query_month(day.year, day.month)
        self.send_command(QUERY_DAY, build_day_query(day, event_type))
        result: list[RecordFile] = []
        while True:
            page = parse_record_page(self.receive_command(QUERY_DAY).payload)
            result.extend(page.records)
            if page.is_last:
                return result

    def query_month(self, year: int, month: int) -> MonthDays:
        self.send_command(QUERY_MONTH, build_month_query(year, month))
        return parse_month_days(self.receive_command(QUERY_MONTH).payload)

    def start_download_channel(self) -> None:
        # This is the application-level side effect produced by
        # HIP2PStartChannel(session, 5).  This camera reports -1 even though it
        # opens channel 5 successfully, so the status is intentionally ignored.
        self.send_command(START_CHANNEL, b"\x00", encrypted=False)
        self.receive_command(START_CHANNEL, encrypted=False, check_status=False)

    def stop_download(self) -> None:
        self.send_command(STOP_DOWNLOAD, build_stop_download())
        self.receive_command(STOP_DOWNLOAD)

    def download_record(self, record: RecordFile, output: Path, *,
                        progress: Optional[Callable[[int, int], None]] = None,
                        max_bytes: Optional[int] = None) -> DownloadInfo:
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        self.start_download_channel()
        self.send_command(START_DOWNLOAD, build_start_download(record.start))
        info = parse_download_info(self.receive_command(START_DOWNLOAD).payload)
        received = 0
        completed = False
        try:
            with output.open("wb") as stream:
                while True:
                    header = self.transport.read_exact(5, DOWNLOAD_HEADER_SIZE, timeout=self.timeout)
                    magic, length, metadata = struct.unpack("<3I", header)
                    if magic != DOWNLOAD_MAGIC:
                        raise ValueError("unexpected channel 5 magic 0x%08x" % magic)
                    if length > 16 * 1024 * 1024:
                        raise ValueError("unreasonable channel 5 chunk length %d" % length)
                    payload = self.transport.read_exact(5, length, timeout=self.timeout)
                    writable = payload
                    if max_bytes is not None:
                        writable = writable[:max(0, max_bytes - received)]
                    stream.write(writable)
                    received += len(writable)
                    if progress is not None:
                        progress(received, info.file_size)
                    if max_bytes is not None and received >= max_bytes:
                        break
                    if metadata == 2:
                        completed = True
                        break
            return info
        except BaseException:
            if output.exists() and output.stat().st_size == 0:
                output.unlink()
            raise
        finally:
            try:
                self.stop_download()
            except Exception:
                # The media result is authoritative; some firmware closes the
                # transfer before emitting the stop acknowledgement.
                if not completed and max_bytes is None:
                    raise
