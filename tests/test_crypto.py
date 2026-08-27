import unittest
from hashlib import md5

from hichip import (
    INITIAL_KEY, basic_decrypt, basic_encrypt, derive_legacy_session_key,
    derive_v22_session_key, ext_decrypt, ext_encrypt,
)
from hichip.crypto import _marker_positions


class CryptoTests(unittest.TestCase):
    def test_basic_round_trip_and_unprocessed_tail(self):
        plain = bytes(range(256)) * 2
        encrypted = basic_encrypt(plain, INITIAL_KEY)
        self.assertNotEqual(encrypted[:400], plain[:400])
        self.assertEqual(encrypted[400:], plain[400:])
        self.assertEqual(basic_decrypt(encrypted, INITIAL_KEY), plain)

    def test_ext_capture_month_vector(self):
        plain = bytes.fromhex("ea07080000000000")
        self.assertEqual(ext_encrypt(plain, INITIAL_KEY).hex(), "8b3b3a5f6a29355e")

    def test_ext_capture_stop_vector(self):
        plain = b"\x00" * 8
        self.assertEqual(ext_encrypt(plain, INITIAL_KEY).hex(), "613c325f6a29355e")

    def test_ext_round_trip_with_blocks_and_tail(self):
        plain = bytes(range(67))
        self.assertEqual(ext_decrypt(ext_encrypt(plain, INITIAL_KEY), INITIAL_KEY), plain)

    def test_session_keys_are_stable_and_sized(self):
        legacy = derive_legacy_session_key("AAAA-000000-ABCDE", "secret")
        v22 = derive_v22_session_key("AAAA-000000-ABCDE", "secret", "admin", 123456789)
        self.assertEqual(len(legacy), 16)
        self.assertEqual(len(v22), 16)
        self.assertEqual(legacy, derive_legacy_session_key("AAAA-000000-ABCDE", "secret"))
        self.assertEqual(v22, derive_v22_session_key("AAAA-000000-ABCDE", "secret", "admin", 123456789))
        self.assertNotEqual(legacy, v22)

    def test_v22_marker_matching_is_native_case_sensitive(self):
        digest = md5(b"sample").hexdigest()
        positions = _marker_positions(digest, "C0E7B5A", 6)
        expected = bytes(index for wanted in "075" for index, actual in enumerate(digest)
                         if actual == wanted)[:6]
        self.assertEqual(positions, expected)


if __name__ == "__main__":
    unittest.main()
