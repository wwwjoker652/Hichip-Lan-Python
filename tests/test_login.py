import unittest

from hichip import (
    INITIAL_KEY, build_login_field, build_login_payload, decode_login_field,
    decrypt_login_payload, mix_userpass_ext, unmix_userpass_ext,
)


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.user_challenge = bytes(range(32))
        self.password_challenge = bytes(range(0x80, 0xA0))

    def test_both_native_permutations_round_trip(self):
        encrypted = bytes(range(256)) + bytes(range(32))
        for is_password in (False, True):
            mixed = mix_userpass_ext(encrypted, self.user_challenge, is_password)
            restored, challenge = unmix_userpass_ext(mixed, is_password)
            self.assertEqual(restored, encrypted)
            self.assertEqual(challenge, self.user_challenge)

    def test_field_build_and_decode(self):
        field = build_login_field("admin", "UID-123", INITIAL_KEY, self.user_challenge)
        value, uid, challenge = decode_login_field(field, INITIAL_KEY)
        self.assertEqual(len(field), 342)
        self.assertEqual(value, b"admin" + b"0" * 251)
        self.assertEqual(uid, b"UID-123" + b"0" * 25)
        self.assertEqual(challenge, self.user_challenge)

    def test_688_byte_login_and_outer_25_block_cap(self):
        result = build_login_payload(
            "admin", "secret", "UID-123", INITIAL_KEY,
            self.user_challenge, self.password_challenge,
        )
        self.assertEqual(len(result.plaintext), 688)
        self.assertEqual(len(result.encrypted), 688)
        self.assertNotEqual(result.encrypted[:400], result.plaintext[:400])
        self.assertEqual(result.encrypted[400:], result.plaintext[400:])
        self.assertEqual(decrypt_login_payload(result.encrypted, INITIAL_KEY), result.plaintext)
        self.assertEqual(result.checksum, sum(result.plaintext))


if __name__ == "__main__":
    unittest.main()
