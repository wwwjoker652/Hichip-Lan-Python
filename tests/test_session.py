import struct
import unittest

from hichip import CommandPacket, build_v22_login_request


class SessionTests(unittest.TestCase):
    def test_v22_login_header_carries_checksum_and_random(self):
        request, random_value, checksum = build_v22_login_request(
            "DEMO-123456-ABCDE",
            "admin",
            "example-only",
            random_value=0x029CB0A0,
        )
        packet = CommandPacket.unpack(request)
        self.assertEqual(len(request), 712)
        self.assertEqual(packet.command, 0x1000)
        self.assertEqual(len(packet.payload), 688)
        self.assertEqual(packet.field16 & 0xFF, 0x0A)
        self.assertEqual(packet.field16 >> 8, checksum)
        self.assertEqual(packet.field20, random_value)
        self.assertEqual(struct.unpack_from("<I", request, 20)[0], 0x029CB0A0)


if __name__ == "__main__":
    unittest.main()
