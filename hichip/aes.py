"""Small dependency-free AES-128 implementation.

The protocol uses AES blocks in an ECB-like construction.  Keeping the block
cipher here avoids any APK, Android shared library, OpenSSL or PyCryptodome
runtime dependency.
"""

SBOX = bytes.fromhex(
    "637c777bf26b6fc53001672bfed7ab76"
    "ca82c97dfa5947f0add4a2af9ca472c0"
    "b7fd9326363ff7cc34a5e5f171d83115"
    "04c723c31896059a071280e2eb27b275"
    "09832c1a1b6e5aa0523bd6b329e32f84"
    "53d100ed20fcb15b6acbbe394a4c58cf"
    "d0efaafb434d338545f9027f503c9fa8"
    "51a3408f929d38f5bcb6da2110fff3d2"
    "cd0c13ec5f974417c4a77e3d645d1973"
    "60814fdc222a908846eeb814de5e0bdb"
    "e0323a0a4906245cc2d3ac629195e479"
    "e7c8376d8dd54ea96c56f4ea657aae08"
    "ba78252e1ca6b4c6e8dd741f4bbd8b8a"
    "703eb5664803f60e613557b986c11d9e"
    "e1f8981169d98e949b1e87e9ce5528df"
    "8ca1890dbfe6426841992d0fb054bb16"
)
INV_SBOX = bytes([next(i for i, value in enumerate(SBOX) if value == x) for x in range(256)])
RCON = (0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(value: int) -> int:
    return ((value << 1) ^ (0x11B if value & 0x80 else 0)) & 0xFF


def _mul(a: int, b: int) -> int:
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = _xtime(a)
        b >>= 1
    return result


class AES128:
    """AES-128 single-block encryptor/decryptor."""

    block_size = 16

    def __init__(self, key: bytes):
        if len(key) != 16:
            raise ValueError("AES-128 key must be exactly 16 bytes")
        self.round_keys = self._expand_key(key)

    @staticmethod
    def _expand_key(key: bytes) -> tuple[bytes, ...]:
        expanded = bytearray(key)
        generated = 16
        rcon_index = 1
        while generated < 176:
            temp = bytearray(expanded[generated - 4:generated])
            if generated % 16 == 0:
                temp[:] = temp[1:] + temp[:1]
                temp[:] = bytes(SBOX[x] for x in temp)
                temp[0] ^= RCON[rcon_index]
                rcon_index += 1
            for value in temp:
                expanded.append(expanded[generated - 16] ^ value)
                generated += 1
        return tuple(bytes(expanded[i:i + 16]) for i in range(0, 176, 16))

    @staticmethod
    def _add_round_key(state: bytearray, key: bytes) -> None:
        for i in range(16):
            state[i] ^= key[i]

    @staticmethod
    def _shift_rows(state: bytearray) -> None:
        old = state[:]
        for row in range(4):
            for col in range(4):
                state[4 * col + row] = old[4 * ((col + row) % 4) + row]

    @staticmethod
    def _inv_shift_rows(state: bytearray) -> None:
        old = state[:]
        for row in range(4):
            for col in range(4):
                state[4 * col + row] = old[4 * ((col - row) % 4) + row]

    @staticmethod
    def _mix_columns(state: bytearray) -> None:
        for col in range(4):
            i = 4 * col
            a, b, c, d = state[i:i + 4]
            state[i:i + 4] = bytes((
                _mul(a, 2) ^ _mul(b, 3) ^ c ^ d,
                a ^ _mul(b, 2) ^ _mul(c, 3) ^ d,
                a ^ b ^ _mul(c, 2) ^ _mul(d, 3),
                _mul(a, 3) ^ b ^ c ^ _mul(d, 2),
            ))

    @staticmethod
    def _inv_mix_columns(state: bytearray) -> None:
        for col in range(4):
            i = 4 * col
            a, b, c, d = state[i:i + 4]
            state[i:i + 4] = bytes((
                _mul(a, 14) ^ _mul(b, 11) ^ _mul(c, 13) ^ _mul(d, 9),
                _mul(a, 9) ^ _mul(b, 14) ^ _mul(c, 11) ^ _mul(d, 13),
                _mul(a, 13) ^ _mul(b, 9) ^ _mul(c, 14) ^ _mul(d, 11),
                _mul(a, 11) ^ _mul(b, 13) ^ _mul(c, 9) ^ _mul(d, 14),
            ))

    def encrypt_block(self, block: bytes) -> bytes:
        if len(block) != 16:
            raise ValueError("AES block must be exactly 16 bytes")
        state = bytearray(block)
        self._add_round_key(state, self.round_keys[0])
        for round_number in range(1, 10):
            state[:] = bytes(SBOX[x] for x in state)
            self._shift_rows(state)
            self._mix_columns(state)
            self._add_round_key(state, self.round_keys[round_number])
        state[:] = bytes(SBOX[x] for x in state)
        self._shift_rows(state)
        self._add_round_key(state, self.round_keys[10])
        return bytes(state)

    def decrypt_block(self, block: bytes) -> bytes:
        if len(block) != 16:
            raise ValueError("AES block must be exactly 16 bytes")
        state = bytearray(block)
        self._add_round_key(state, self.round_keys[10])
        for round_number in range(9, 0, -1):
            self._inv_shift_rows(state)
            state[:] = bytes(INV_SBOX[x] for x in state)
            self._add_round_key(state, self.round_keys[round_number])
            self._inv_mix_columns(state)
        self._inv_shift_rows(state)
        state[:] = bytes(INV_SBOX[x] for x in state)
        self._add_round_key(state, self.round_keys[0])
        return bytes(state)
