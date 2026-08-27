import unittest
from datetime import date, datetime
import struct

from hichip.records import (
    STimeDay, build_day_query, build_month_query, build_start_download,
    build_stop_download, parse_download_info, parse_month_days, parse_record_page,
)


class RecordProtocolTests(unittest.TestCase):
    def test_time_day_capture_vector(self):
        value = STimeDay.from_datetime(datetime(2026, 8, 18, 16, 49, 48))
        self.assertEqual(value.pack().hex(), "ea07081210313000")
        self.assertEqual(STimeDay.unpack(value.pack()), value)

    def test_day_query_and_upload_vectors(self):
        self.assertEqual(build_month_query(2026, 8).hex(), "ea07080000000000")
        self.assertEqual(build_day_query(date(2026, 8, 18)).hex(),
                         "00000000ea07000008000000120000000000000000000000")
        start = STimeDay(2026, 8, 18, 16, 49, 48)
        self.assertEqual(build_start_download(start).hex(),
                         "00000000ea070812103130000200000000000000")
        self.assertEqual(build_stop_download(), b"\x00" * 8)

    def test_month_days(self):
        bitmap = bytearray(31)
        bitmap[0] = bitmap[17] = 1
        month = parse_month_days(struct.pack("<HBB", 2026, 8, 2) + bitmap)
        self.assertEqual(month.days, (1, 18))

    def test_record_page(self):
        record = (STimeDay(2026, 8, 18, 1, 2, 3).pack() +
                  STimeDay(2026, 8, 18, 1, 12, 3).pack() +
                  struct.pack("<IB3x", 12345, 2))
        page = parse_record_page(b"\x00" * 8 + b"\x01\x00" + struct.pack("<H", 1) + record)
        self.assertTrue(page.is_last)
        self.assertEqual(page.records[0].size, 12345)
        self.assertEqual(page.records[0].event_type, 2)

    def test_download_info(self):
        info = parse_download_info(struct.pack("<IHH6B2x", 12, 1920, 1080,
                                               1, 8, 16, 1, 3, 2))
        self.assertEqual(info.file_size, 12582912)
        self.assertEqual((info.width, info.height), (1920, 1080))


if __name__ == "__main__":
    unittest.main()
