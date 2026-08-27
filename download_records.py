"""List and download HiChip camera TF-card recordings without the APK."""

import argparse
from datetime import date, datetime, time
import getpass
import os
from pathlib import Path
import sys

from hichip.client import HiChipClient


def parse_clock(value: str) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use HH:MM[:SS]") from exc


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uid", required=True)
    parser.add_argument("--camera-ip")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--start", type=parse_clock)
    parser.add_argument("--end", type=parse_clock)
    parser.add_argument("--output-directory", type=Path, default=Path("downloads"))
    parser.add_argument("--list-only", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--index", type=int, action="append",
                        help="download only this displayed zero-based index; repeatable")
    parser.add_argument("--connect-timeout", type=float, default=8.0)
    parser.add_argument("--command-timeout", type=float, default=15.0)
    parser.add_argument("--max-bytes", type=int, help=argparse.SUPPRESS)
    return parser.parse_args()


def main() -> int:
    args = arguments()
    password = os.environ.get("HICHIP_CAMERA_PASSWORD")
    if password is None:
        password = getpass.getpass("Camera password: ")
    if args.start and args.end and args.start > args.end:
        print("ERROR: --start must not be later than --end", file=sys.stderr)
        return 2

    try:
        with HiChipClient.connect(
            args.uid, args.username, password, camera_ip=args.camera_ip,
            connect_timeout=args.connect_timeout, command_timeout=args.command_timeout,
        ) as camera:
            print("LOGIN_ACCEPTED")
            month_days = camera.query_month(args.date.year, args.date.month)
            print("recording_days=%s" % (",".join(map(str, month_days.days)) or "none"))
            records = camera.query_records(args.date, prime_month=False)
            selected = []
            for index, record in enumerate(records):
                start = record.start.to_datetime()
                end = record.end.to_datetime()
                include = True
                if args.start is not None:
                    include = end.time() >= args.start
                if include and args.end is not None:
                    include = start.time() <= args.end
                marker = "*" if include else " "
                print("%s[%d] %s - %s  %d MiB  event=%d" % (
                    marker, index, start.isoformat(" "), end.isoformat(" "),
                    record.size, record.event_type,
                ))
                if include:
                    selected.append((index, record))

            if args.index is not None:
                wanted = set(args.index)
                selected = [(i, r) for i, r in selected if i in wanted]
                missing = wanted.difference(i for i, _ in selected)
                if missing:
                    raise ValueError("selected indexes not present/in time range: %s" % sorted(missing))
            print("records_total=%d records_selected=%d" % (len(records), len(selected)))
            if args.list_only:
                return 0
            args.output_directory.mkdir(parents=True, exist_ok=True)
            for position, (index, record) in enumerate(selected, 1):
                start = record.start.to_datetime()
                output = args.output_directory / (start.strftime("%Y%m%d_%H%M%S") + ".hxv")
                if output.exists() and not args.overwrite:
                    raise FileExistsError("output already exists (use --overwrite): %s" % output)
                last_percent = [-1]
                def progress(done, total):
                    percent = 100 if total == 0 else min(100, done * 100 // total)
                    if percent != last_percent[0] and (percent % 5 == 0 or done == total):
                        print("download[%d/%d] index=%d %d/%d (%d%%)" %
                              (position, len(selected), index, done, total, percent))
                        last_percent[0] = percent
                info = camera.download_record(record, output, progress=progress,
                                              max_bytes=args.max_bytes)
                print("SAVED %s announced_size=%d video=%dx%d" %
                      (output.resolve(), info.file_size, info.width, info.height))
        return 0
    except Exception as exc:
        print("DOWNLOAD_ERROR: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
