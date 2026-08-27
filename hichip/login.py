"""Construction and decoding of HiChip's extended login payload."""

from dataclasses import dataclass
import secrets
from typing import Optional, Union

from .crypto import MAX_AES_BLOCKS, basic_decrypt, basic_encrypt


USER_RANGES = (
    ("input", 0, 14), ("challenge", 0, 4), ("input", 14, 12),
    ("challenge", 4, 5), ("input", 26, 35), ("challenge", 9, 7),
    ("input", 61, 33), ("challenge", 16, 3), ("input", 94, 85),
    ("challenge", 19, 1), ("input", 179, 57), ("challenge", 20, 8),
    ("input", 236, 16), ("challenge", 28, 4), ("input", 252, 36),
)
PASSWORD_RANGES = (
    ("input", 0, 22), ("challenge", 0, 4), ("input", 22, 6),
    ("challenge", 4, 5), ("input", 28, 38), ("challenge", 9, 7),
    ("input", 66, 39), ("challenge", 16, 3), ("input", 105, 75),
    ("challenge", 19, 1), ("input", 180, 40), ("challenge", 20, 8),
    ("input", 220, 13), ("challenge", 28, 4), ("input", 233, 55),
)


TextOrBytes = Union[str, bytes]


def _as_bytes(value: TextOrBytes) -> bytes:
    return value.encode("utf-8") if isinstance(value, str) else bytes(value)


def generate_challenge(randbelow=None) -> bytes:
    """Generate a structurally valid 32-byte challenge.

    The native code uses libc rand seeded from tv_usec.  Random bytes are
    transmitted inside the mixed field, so protocol compatibility depends on
    their shape rather than reproducing a particular libc PRNG sequence.
    """
    choose = randbelow or secrets.randbelow
    result = bytearray(choose(161) for _ in range(32))
    result[choose(32)] = 0x80 + choose(32)
    return bytes(result)


def mix_userpass_ext(encrypted: bytes, challenge: bytes, is_password: bool = False) -> bytes:
    """Port of HI_P2P_Deal_Encrypt_UserPass_EXT."""
    if len(encrypted) != 288:
        raise ValueError("encrypted user/password buffer must be 288 bytes")
    if len(challenge) != 32:
        raise ValueError("challenge must be 32 bytes")
    ranges = PASSWORD_RANGES if is_password else USER_RANGES
    output = bytearray()
    for source, start, length in ranges:
        source_data = challenge if source == "challenge" else encrypted
        output.extend(source_data[start:start + length])
    if len(output) != 320:
        raise AssertionError("invalid internal permutation")
    return bytes(output)


def unmix_userpass_ext(mixed: bytes, is_password: bool = False) -> tuple[bytes, bytes]:
    """Inverse the native permutation, returning (AES ciphertext, challenge)."""
    if len(mixed) != 320:
        raise ValueError("mixed user/password field must be 320 bytes")
    encrypted = bytearray(288)
    challenge = bytearray(32)
    ranges = PASSWORD_RANGES if is_password else USER_RANGES
    offset = 0
    for source, start, length in ranges:
        target = challenge if source == "challenge" else encrypted
        target[start:start + length] = mixed[offset:offset + length]
        offset += length
    return bytes(encrypted), bytes(challenge)


def build_login_field(
    value: TextOrBytes,
    uid: TextOrBytes,
    key: bytes,
    challenge: bytes,
    is_password: bool = False,
) -> bytes:
    """Build the 342-byte Java-side login field (320 mixed + 22 zero bytes)."""
    value_bytes = _as_bytes(value)
    uid_bytes = _as_bytes(uid)
    if len(value_bytes) > 256:
        raise ValueError("encoded username/password exceeds 256 bytes")
    if len(uid_bytes) > 32:
        raise ValueError("encoded UID exceeds 32 bytes")
    # P2PEDncrypt2Ext copies the Java value and UID into a fresh native buffer,
    # then fills both unused regions with the ASCII character ``0``.
    plain = value_bytes.ljust(256, b"0") + uid_bytes.ljust(32, b"0")
    # 288 bytes = 18 blocks, below the native 25-block cap.
    encrypted = basic_encrypt(plain, key)
    return mix_userpass_ext(encrypted, challenge, is_password) + b"\x00" * 22


def decode_login_field(field: bytes, key: bytes, is_password: bool = False) -> tuple[bytes, bytes, bytes]:
    """Return (padded value, padded UID, challenge) from a 342-byte field."""
    if len(field) != 342:
        raise ValueError("login field must be 342 bytes")
    encrypted, challenge = unmix_userpass_ext(field[:320], is_password)
    plain = basic_decrypt(encrypted, key)
    return plain[:256], plain[256:288], challenge


@dataclass(frozen=True)
class LoginPayload:
    """Intermediate artifacts needed to compare Python output with a capture."""

    plaintext: bytes
    encrypted: bytes
    checksum: int
    user_challenge: bytes
    password_challenge: bytes


def build_login_payload(
    username: TextOrBytes,
    password: TextOrBytes,
    uid: TextOrBytes,
    key: bytes,
    user_challenge: Optional[bytes] = None,
    password_challenge: Optional[bytes] = None,
) -> LoginPayload:
    """Build the 688-byte login payload and its native outer encryption.

    ThreadSendIOCtrl encrypts only the first 25 AES blocks (400 bytes).  The
    remaining 288 bytes are deliberately left unchanged, matching the .so.
    """
    user_challenge = user_challenge or generate_challenge()
    password_challenge = password_challenge or generate_challenge()
    user_field = build_login_field(username, uid, key, user_challenge, False)
    password_field = build_login_field(password, uid, key, password_challenge, True)
    plaintext = b"\x00" * 4 + user_field + password_field
    if len(plaintext) != 688:
        raise AssertionError("invalid login payload size")
    encrypted = basic_encrypt(plaintext, key, max_blocks=MAX_AES_BLOCKS)
    return LoginPayload(
        plaintext=plaintext,
        encrypted=encrypted,
        checksum=sum(plaintext),
        user_challenge=user_challenge,
        password_challenge=password_challenge,
    )


def decrypt_login_payload(payload: bytes, key: bytes) -> bytes:
    if len(payload) != 688:
        raise ValueError("login payload must be 688 bytes")
    return basic_decrypt(payload, key, max_blocks=MAX_AES_BLOCKS)
