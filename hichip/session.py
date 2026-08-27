"""Minimal authenticated HiChip session operations."""

from dataclasses import dataclass
import secrets
import struct
import time
from typing import Optional

from .crypto import derive_v22_session_key
from .login import build_login_payload
from .protocol import COMMAND_HEADER_SIZE, COMMAND_MAGIC, MAX_COMMAND_PAYLOAD, CommandPacket
from .transport import HiChipTransport


LOGIN_COMMAND = 0x1000
LOGIN_EXTENSION_FLAG = 0x0A


@dataclass(frozen=True)
class LoginResult:
    """Parsed response and timings from one V2.2 login attempt."""

    response: CommandPacket
    random_value: int
    checksum: int
    connect_seconds: float
    response_seconds: float

    @property
    def status(self) -> int:
        """Return the signed command status carried at header offset 12."""
        return struct.unpack("<i", struct.pack("<I", self.response.field12))[0]

    @property
    def accepted(self) -> bool:
        return self.response.command == LOGIN_COMMAND and self.status >= 0


def build_v22_login_request(
    uid: str,
    username: str,
    password: str,
    *,
    random_value: Optional[int] = None,
) -> tuple[bytes, int, int]:
    """Build the exact NewExt ``0x1000`` request sent on channel 0.

    The extension word contains byte flag 0x0A followed by the uint16 sum of
    the 688-byte plaintext body.  Header field20 carries the random value used
    by ``P2PInitEDncryptpwdExt`` to derive the initial session key.
    """
    if random_value is None:
        # Java stores this value in a signed int[] but the observed device only
        # needs a positive decimal value copied into the uint32 command header.
        random_value = secrets.randbelow(0x7FFFFFFF)
    if not 0 <= random_value <= 0x7FFFFFFF:
        raise ValueError("random_value must be between 0 and 0x7fffffff")

    key = derive_v22_session_key(uid, password, username, random_value)
    login = build_login_payload(username, password, uid, key)
    checksum = login.checksum & 0xFFFF
    field16 = LOGIN_EXTENSION_FLAG | (checksum << 8)
    request = CommandPacket(
        command=LOGIN_COMMAND,
        payload=login.encrypted,
        field16=field16,
        field20=random_value,
    ).pack()
    return request, random_value, checksum


def read_command(transport: HiChipTransport, channel: int, timeout: float) -> CommandPacket:
    """Read one complete application command from a reliable channel."""
    deadline = time.monotonic() + timeout
    header = transport.read_exact(channel, COMMAND_HEADER_SIZE, timeout=timeout)
    magic, length, command, field12, field16, field20 = struct.unpack("<6I", header)
    if magic != COMMAND_MAGIC:
        raise ValueError("unexpected command magic 0x%08x" % magic)
    if length > MAX_COMMAND_PAYLOAD:
        raise ValueError("command payload exceeds %d bytes" % MAX_COMMAND_PAYLOAD)
    remaining = max(0.0, deadline - time.monotonic())
    payload = transport.read_exact(channel, length, timeout=remaining) if length else b""
    return CommandPacket(command, payload, field12, field16, field20)


def login_v22(
    uid: str,
    username: str,
    password: str,
    *,
    camera_ip: Optional[str] = None,
    connect_timeout: float = 5.0,
    response_timeout: float = 5.0,
    random_value: Optional[int] = None,
) -> LoginResult:
    """Connect directly over LAN, perform one V2.2 login, then close."""
    request, actual_random, checksum = build_v22_login_request(
        uid, username, password, random_value=random_value
    )
    started = time.monotonic()
    transport = HiChipTransport.connect(uid, camera_ip=camera_ip, timeout=connect_timeout)
    connected = time.monotonic()
    try:
        transport.write(0, request, timeout=response_timeout)
        sent = time.monotonic()
        response = read_command(transport, 0, response_timeout)
        finished = time.monotonic()
        return LoginResult(
            response=response,
            random_value=actual_random,
            checksum=checksum,
            connect_seconds=connected - started,
            response_seconds=finished - sent,
        )
    finally:
        transport.close()
