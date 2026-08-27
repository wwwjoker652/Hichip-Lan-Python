"""Pure Python pieces of the HiChip camera payload protocol."""

from .aes import AES128
from .crypto import (
    EXT_MASK, INITIAL_KEY, basic_decrypt, basic_encrypt,
    derive_legacy_session_key, derive_v22_data_b, derive_v22_key_a,
    derive_v22_public_key, derive_v22_session_key, ext_decrypt, ext_encrypt,
)
from .login import (
    LoginPayload, build_login_field, build_login_payload, decode_login_field,
    decrypt_login_payload, generate_challenge, mix_userpass_ext, unmix_userpass_ext,
)
from .protocol import CommandPacket, DownloadChunk, build_extended_command
from .records import DownloadInfo, RecordFile, RecordPage, STimeDay
from .client import CameraCommandError, HiChipClient
from .session import (
    LOGIN_COMMAND, LOGIN_EXTENSION_FLAG, LoginResult, build_v22_login_request,
    login_v22, read_command,
)
from .transport import (
    AckFrame, DataFragment, HandshakeTimeout, HiChipTransport, P2PFrame,
    ProtocolError, SessionClosed, TransportError, TransportTimeout,
    decode_device_id, encode_device_id, pack_ack_frame, pack_data_frame,
    unpack_ack_frame, unpack_data_frame,
)

__all__ = [
    "AES128", "EXT_MASK", "INITIAL_KEY", "basic_decrypt", "basic_encrypt",
    "derive_legacy_session_key", "derive_v22_data_b", "derive_v22_key_a",
    "derive_v22_public_key", "derive_v22_session_key", "ext_decrypt", "ext_encrypt",
    "LoginPayload", "build_login_field", "build_login_payload", "decode_login_field",
    "decrypt_login_payload", "generate_challenge", "mix_userpass_ext", "unmix_userpass_ext",
    "CommandPacket", "DownloadChunk", "build_extended_command",
    "DownloadInfo", "RecordFile", "RecordPage", "STimeDay",
    "CameraCommandError", "HiChipClient",
    "LOGIN_COMMAND", "LOGIN_EXTENSION_FLAG", "LoginResult",
    "build_v22_login_request", "login_v22", "read_command",
    "AckFrame", "DataFragment", "HandshakeTimeout", "HiChipTransport", "P2PFrame",
    "ProtocolError", "SessionClosed", "TransportError", "TransportTimeout",
    "decode_device_id", "encode_device_id", "pack_ack_frame", "pack_data_frame",
    "unpack_ack_frame", "unpack_data_frame",
]
