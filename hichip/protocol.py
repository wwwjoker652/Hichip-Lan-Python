"""Binary headers around HiChip command and download payloads.

This module intentionally stops before the 8-byte F1/PPCS transport envelope,
which belongs to libHiChipP2P and is not yet fully reconstructed.
"""

from dataclasses import dataclass
import struct

COMMAND_MAGIC = 0x99999999
DOWNLOAD_MAGIC = 0x88888888
COMMAND_HEADER_SIZE = 24
DOWNLOAD_HEADER_SIZE = 12
MAX_COMMAND_PAYLOAD = 10240


@dataclass(frozen=True)
class CommandPacket:
    command: int
    payload: bytes = b""
    field12: int = 0
    field16: int = 0
    field20: int = 0

    def pack(self) -> bytes:
        if len(self.payload) > MAX_COMMAND_PAYLOAD:
            raise ValueError(f"command payload exceeds {MAX_COMMAND_PAYLOAD} bytes")
        header = struct.pack(
            "<6I", COMMAND_MAGIC, len(self.payload), self.command,
            self.field12, self.field16, self.field20,
        )
        return header + self.payload

    @classmethod
    def unpack(cls, data: bytes) -> "CommandPacket":
        if len(data) < COMMAND_HEADER_SIZE:
            raise ValueError("truncated command header")
        magic, length, command, field12, field16, field20 = struct.unpack_from("<6I", data)
        if magic != COMMAND_MAGIC:
            raise ValueError(f"unexpected command magic 0x{magic:08x}")
        if length > MAX_COMMAND_PAYLOAD:
            raise ValueError(f"command payload exceeds {MAX_COMMAND_PAYLOAD} bytes")
        if len(data) != COMMAND_HEADER_SIZE + length:
            raise ValueError("command packet length does not match header")
        return cls(command, data[COMMAND_HEADER_SIZE:], field12, field16, field20)


def build_extended_command(command: int, payload: bytes, extension_state: int) -> bytes:
    """Pack Cmd_RequestExt: byte 16 is 0x0a and bytes 17..18 hold a u16."""
    if not 0 <= extension_state <= 0xFFFF:
        raise ValueError("extension_state must fit in uint16")
    field16 = 0x0A | (extension_state << 8)
    return CommandPacket(command, payload, field16=field16).pack()


@dataclass(frozen=True)
class DownloadChunk:
    payload: bytes
    metadata: int = 0

    def pack(self) -> bytes:
        return struct.pack("<3I", DOWNLOAD_MAGIC, len(self.payload), self.metadata) + self.payload

    @classmethod
    def unpack(cls, data: bytes) -> "DownloadChunk":
        if len(data) < DOWNLOAD_HEADER_SIZE:
            raise ValueError("truncated download header")
        magic, length, metadata = struct.unpack_from("<3I", data)
        if magic != DOWNLOAD_MAGIC:
            raise ValueError(f"unexpected download magic 0x{magic:08x}")
        if len(data) != DOWNLOAD_HEADER_SIZE + length:
            raise ValueError("download chunk length does not match header")
        return cls(data[DOWNLOAD_HEADER_SIZE:], metadata)
