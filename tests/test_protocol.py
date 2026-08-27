import struct
import unittest

from hichip import CommandPacket, DownloadChunk, build_extended_command


class ProtocolTests(unittest.TestCase):
    def test_command_round_trip(self):
        packet = CommandPacket(0x1000, b"payload", field12=1, field20=2)
        self.assertEqual(CommandPacket.unpack(packet.pack()), packet)
        self.assertEqual(len(packet.pack()), 24 + 7)

    def test_extended_command_bytes(self):
        raw = build_extended_command(0x1001, b"abc", 0x1234)
        self.assertEqual(raw[16:19], bytes.fromhex("0a3412"))
        self.assertEqual(CommandPacket.unpack(raw).payload, b"abc")

    def test_download_chunk_round_trip(self):
        chunk = DownloadChunk(b"\x00\x01video", 0x12345678)
        raw = chunk.pack()
        self.assertEqual(struct.unpack_from("<I", raw)[0], 0x88888888)
        self.assertEqual(DownloadChunk.unpack(raw), chunk)

    def test_rejects_bad_lengths(self):
        with self.assertRaises(ValueError):
            CommandPacket.unpack(CommandPacket(1, b"abc").pack()[:-1])
        with self.assertRaises(ValueError):
            DownloadChunk.unpack(DownloadChunk(b"abc").pack()[:-1])


if __name__ == "__main__":
    unittest.main()
