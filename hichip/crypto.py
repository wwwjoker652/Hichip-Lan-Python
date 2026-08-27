"""HiChip payload cryptography recovered from libHiChipAndroid.so."""

from hashlib import md5
from typing import Union

from .aes import AES128

INITIAL_KEY = b"hichip2105" + b"\x00" * 6
EXT_MASK = b"a<2_j)5^?#h](9*%0$l>@m}/6!~t)`q[&5.:0|+8{,'"
MAX_AES_BLOCKS = 25


TextOrBytes = Union[str, bytes]


def _as_bytes(value: TextOrBytes) -> bytes:
    return value.encode("utf-8") if isinstance(value, str) else bytes(value)


def basic_encrypt(data: bytes, key: bytes, max_blocks: int = MAX_AES_BLOCKS) -> bytes:
    """XOR 0x3f then AES-encrypt complete blocks; preserve the tail unchanged."""
    result = bytearray(data)
    aes = AES128(key)
    block_count = min(len(result) // 16, max_blocks)
    for offset in range(0, block_count * 16, 16):
        prepared = bytes(value ^ 0x3F for value in result[offset:offset + 16])
        result[offset:offset + 16] = aes.encrypt_block(prepared)
    return bytes(result)


def basic_decrypt(data: bytes, key: bytes, max_blocks: int = MAX_AES_BLOCKS) -> bytes:
    """Inverse of :func:`basic_encrypt` for complete, processed blocks."""
    result = bytearray(data)
    aes = AES128(key)
    block_count = min(len(result) // 16, max_blocks)
    for offset in range(0, block_count * 16, 16):
        plain = aes.decrypt_block(bytes(result[offset:offset + 16]))
        result[offset:offset + 16] = bytes(value ^ 0x3F for value in plain)
    return bytes(result)


def ext_encrypt(data: bytes, key: bytes) -> bytes:
    encrypted = bytearray(basic_encrypt(data, key))
    for i in range(len(encrypted)):
        encrypted[i] ^= EXT_MASK[i % len(EXT_MASK)]
    return bytes(encrypted)


def ext_decrypt(data: bytes, key: bytes) -> bytes:
    unmasked = bytes(value ^ EXT_MASK[i % len(EXT_MASK)] for i, value in enumerate(data))
    return basic_decrypt(unmasked, key)


def _credential(uid: TextOrBytes, password: TextOrBytes) -> bytes:
    value = (_as_bytes(uid) + _as_bytes(password))[:32]
    return value.ljust(32, b"0")


def derive_legacy_session_key(uid: TextOrBytes, password: TextOrBytes) -> bytes:
    return basic_encrypt(_credential(uid, password), INITIAL_KEY)[:16]


def derive_v22_session_key(
    uid: TextOrBytes,
    password: TextOrBytes,
    username: TextOrBytes,
    random_value: int,
) -> bytes:
    """Port of P2PInitEDncryptpwdExt (the initial V2.2 key derivation)."""
    seed = str(random_value).encode("ascii") + _as_bytes(password) + _as_bytes(uid) + _as_bytes(username)
    temporary_key = md5(seed).hexdigest().encode("ascii")[:16]
    return basic_encrypt(_credential(uid, password), temporary_key)[:16]


def _marker_positions(digest: str, marker: str, limit: int) -> bytes:
    """Collect digest indexes exactly as the native V2.2 routines do."""
    result = bytearray()
    # HI_P2P_MD5_Get uses the lowercase alphabet while the marker literals
    # contain uppercase A-F.  The native comparison is case-sensitive: only
    # marker digits can match.  This seemingly odd detail is intentional.
    for wanted in marker:
        for index, actual in enumerate(digest):
            if actual == wanted:
                result.append(index)
                if len(result) == limit:
                    return bytes(result)
    return bytes(result)


def _fill_from_challenge(prefix: bytes, challenge: bytes, ranges) -> bytes:
    if len(challenge) != 32:
        raise ValueError("V2.2 challenge must be exactly 32 bytes")
    result = bytearray(prefix)
    for range_index, (low, high) in enumerate(ranges):
        taken = 0
        for value in challenge:
            if low <= value <= high:
                result.append(value)
                taken += 1
                if len(result) == 16:
                    return bytes(result)
                # The native control-flow flag lets each of its first four
                # category scans contribute at most two challenge bytes.
                if range_index < 4 and taken == 2:
                    break
    raise ValueError("challenge did not provide enough bytes for V2.2 key material")


def derive_v22_key_a(uid: TextOrBytes, username: TextOrBytes,
                     password: TextOrBytes, challenge: bytes) -> bytes:
    seed = _as_bytes(uid) + b"&" + _as_bytes(username) + b"*" + _as_bytes(password)
    prefix = _marker_positions(md5(seed).hexdigest(), "C0E7B5A", 6)
    return _fill_from_challenge(prefix, challenge, (
        (79, 110), (48, 78), (0, 47), (111, 160),
        (129, 160), (55, 99), (0, 54), (100, 128),
    ))


def derive_v22_data_b(uid: TextOrBytes, username: TextOrBytes,
                      password: TextOrBytes, challenge: bytes) -> bytes:
    seed = _as_bytes(username) + b"@" + _as_bytes(uid) + b"-" + _as_bytes(password)
    prefix = _marker_positions(md5(seed).hexdigest(), "D839F0B1", 7)
    return _fill_from_challenge(prefix, challenge, (
        (68, 105), (61, 67), (0, 60), (106, 160),
        (140, 160), (77, 139), (0, 45), (46, 76),
    ))


def derive_v22_public_key(uid: TextOrBytes, username: TextOrBytes,
                          password: TextOrBytes, user_challenge: bytes,
                          password_challenge: bytes) -> bytes:
    """Derive the post-login key installed by ``P2PPublicKey``."""
    key_a = derive_v22_key_a(uid, username, password, user_challenge)
    data_b = derive_v22_data_b(uid, username, password, password_challenge)
    return basic_encrypt(data_b, key_a)[:16]
