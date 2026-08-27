import struct
import tempfile
import unittest
from pathlib import Path

from convert_hxv import extract_media, nal_type


def block(magic, payload, timestamp, flags=0):
    return magic + struct.pack("<III", len(payload), timestamp, flags) + payload


class HxvConversionTests(unittest.TestCase):
    def test_extracts_hevc_and_strips_pcma_prefix(self):
        parameter = b"\x00\x00\x00\x01\x40\x01"
        frame1 = b"\x00\x00\x00\x01\x26\x01\xaa"
        frame2 = b"\x00\x00\x00\x01\x02\x01\xbb"
        alaw1 = bytes(range(160))
        alaw2 = bytes(reversed(range(160)))
        hxv = (b"HXVT" + struct.pack("<III", 1920, 1080, 0) +
               block(b"HXVF", parameter, 1000, 1) +
               block(b"HXVF", frame1, 1000, 1) +
               block(b"HXAF", b"\x00\x01\x50\x00" + alaw1, 1036) +
               block(b"HXVF", frame2, 1500, 2) +
               block(b"HXAF", b"\x00\x01\x50\x00" + alaw2, 1056) +
               block(b"HXFI", b"", 500, 0))
        try:
            temporary_context = tempfile.TemporaryDirectory()
        except FileNotFoundError:
            self.skipTest("environment has no writable temporary directory")
        with temporary_context as temporary:
            root = Path(temporary)
            source = root / "sample.hxv"
            video = root / "video.h265"
            audio = root / "audio.alaw"
            source.write_bytes(hxv)
            info = extract_media(source, video, audio)
            self.assertEqual(video.read_bytes(), parameter + frame1 + frame2)
            self.assertEqual(audio.read_bytes(), alaw1 + alaw2)
        self.assertEqual(info["video_frames"], 2)
        self.assertEqual(info["audio_blocks"], 2)
        self.assertAlmostEqual(info["fps"], 2.0)
        self.assertAlmostEqual(info["audio_offset"], 0.036)
        self.assertEqual(info["audio_prefix"], "00015000")

    def test_nal_type(self):
        self.assertEqual(nal_type(b"\x00\x00\x00\x01\x26\x01"), 19)
        self.assertIsNone(nal_type(b"not annex b"))


if __name__ == "__main__":
    unittest.main()
