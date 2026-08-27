import unittest

from hichip import AES128


class AESTests(unittest.TestCase):
    def test_nist_aes128_vector(self):
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        plain = bytes.fromhex("00112233445566778899aabbccddeeff")
        cipher = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")
        aes = AES128(key)
        self.assertEqual(aes.encrypt_block(plain), cipher)
        self.assertEqual(aes.decrypt_block(cipher), plain)


if __name__ == "__main__":
    unittest.main()
