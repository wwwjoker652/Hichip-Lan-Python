"""Structures used by HiChip TF-card listing and record upload commands."""

from dataclasses import dataclass
from datetime import date, datetime
import struct


@dataclass(frozen=True, order=True)
class STimeDay:
    year: int
    month: int
    day: int
    hour: int = 0
    minute: int = 0
    second: int = 0

    @classmethod
    def from_datetime(cls, value: datetime) -> "STimeDay":
        return cls(value.year, value.month, value.day, value.hour, value.minute, value.second)

    def to_datetime(self) -> datetime:
        return datetime(self.year, self.month, self.day, self.hour, self.minute, self.second)

    def pack(self) -> bytes:
        return struct.pack("<H6B", self.year, self.month, self.day,
                           self.hour, self.minute, self.second, 0)

    @classmethod
    def unpack(cls, data: bytes, offset: int = 0) -> "STimeDay":
        if len(data) < offset + 8:
            raise ValueError("truncated STimeDay")
        year, month, day, hour, minute, second, _ = struct.unpack_from("<H6B", data, offset)
        return cls(year, month, day, hour, minute, second)


@dataclass(frozen=True)
class RecordFile:
    start: STimeDay
    end: STimeDay
    size: int
    event_type: int

    @classmethod
    def unpack(cls, data: bytes, offset: int = 0) -> "RecordFile":
        if len(data) < offset + 24:
            raise ValueError("truncated record file")
        return cls(STimeDay.unpack(data, offset), STimeDay.unpack(data, offset + 8),
                   struct.unpack_from("<I", data, offset + 16)[0], data[offset + 20])


@dataclass(frozen=True)
class RecordPage:
    records: tuple[RecordFile, ...]
    is_last: bool


@dataclass(frozen=True)
class DownloadInfo:
    file_size: int
    width: int
    height: int
    audio_type: int
    sample: int
    bit: int
    channels: int
    file_type: int
    video_type: int


@dataclass(frozen=True)
class MonthDays:
    year: int
    month: int
    days: tuple[int, ...]


def build_month_query(year: int, month: int) -> bytes:
    if not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")
    return struct.pack("<HBBI", year, month, 0, 0)


def parse_month_days(payload: bytes) -> MonthDays:
    if len(payload) < 35:
        raise ValueError("month response is shorter than 35 bytes")
    year, month, count = struct.unpack_from("<HBB", payload)
    days = tuple(index + 1 for index, present in enumerate(payload[4:35]) if present == 1)
    # Firmware supplies both a count and a 31-byte bitmap.  Trust the bitmap,
    # but reject clearly corrupt decrypted data.
    if count != len(days):
        raise ValueError("month response count %d does not match bitmap (%d)" %
                         (count, len(days)))
    return MonthDays(year, month, days)


def build_day_query(day: date, event_type: int = 0, channel: int = 0) -> bytes:
    if not 0 <= event_type <= 255:
        raise ValueError("event_type must fit in one byte")
    return struct.pack("<4IB7x", channel, day.year, day.month, day.day, event_type)


def parse_record_page(payload: bytes) -> RecordPage:
    if len(payload) < 12:
        raise ValueError("record page is shorter than 12 bytes")
    count = struct.unpack_from("<H", payload, 10)[0]
    required = 12 + count * 24
    if len(payload) < required:
        raise ValueError("record page declares %d records but is truncated" % count)
    records = tuple(RecordFile.unpack(payload, 12 + index * 24) for index in range(count))
    return RecordPage(records, payload[8] != 0)


def build_start_download(start: STimeDay, channel: int = 0) -> bytes:
    return struct.pack("<I", channel) + start.pack() + struct.pack("<II", 2, 0)


def parse_download_info(payload: bytes) -> DownloadInfo:
    if len(payload) < 14:
        raise ValueError("download response is shorter than 14 bytes")
    size_mib, width, height = struct.unpack_from("<IHH", payload)
    # HiCamera.ThreadReceiveDownloadVideo uses this field as MiB and multiplies
    # it by 1024*1024 before tracking download progress.
    return DownloadInfo(size_mib * 1024 * 1024, width, height, *payload[8:14])


def build_stop_download(channel: int = 0) -> bytes:
    return struct.pack("<II", channel, 0)
