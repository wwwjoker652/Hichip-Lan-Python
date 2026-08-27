"""One-shot direct-LAN login probe; never prints credentials."""

import argparse
import getpass
import os
import sys

from hichip import login_v22


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uid", required=True)
    parser.add_argument("--camera-ip")
    parser.add_argument("--username", default="admin")
    parser.add_argument(
        "--password-env",
        default="HICHIP_CAMERA_PASSWORD",
        help="environment variable containing the camera password",
    )
    parser.add_argument("--connect-timeout", type=float, default=5.0)
    parser.add_argument("--response-timeout", type=float, default=5.0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    password = os.environ.get(args.password_env)
    if password is None:
        if not sys.stdin.isatty():
            print("LOGIN_ERROR: password environment variable is not set", file=sys.stderr)
            return 2
        password = getpass.getpass("Camera password: ")

    try:
        result = login_v22(
            args.uid,
            args.username,
            password,
            camera_ip=args.camera_ip,
            connect_timeout=args.connect_timeout,
            response_timeout=args.response_timeout,
        )
    except Exception as exc:
        print("LOGIN_ERROR: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1

    print("transport_connect_seconds=%.3f" % result.connect_seconds)
    print("login_response_seconds=%.3f" % result.response_seconds)
    print("response_command=0x%08x" % result.response.command)
    print("response_status=%d" % result.status)
    print("response_payload_length=%d" % len(result.response.payload))
    print("LOGIN_ACCEPTED" if result.accepted else "LOGIN_REJECTED")
    return 0 if result.accepted else 3


if __name__ == "__main__":
    raise SystemExit(main())
