"""Convert a HiChip HXV recording to an HEVC/AAC MP4."""

import argparse
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from typing import Optional


VALID_BLOCKS = {b"HXVF", b"HXAF", b"HXFI"}
AUDIO_SAMPLE_RATE = 8000
AUDIO_PACKET_SAMPLES = 160


def nal_type(payload: bytes) -> Optional[int]:
    if payload.startswith(b"\x00\x00\x00\x01") and len(payload) >= 6:
        return (payload[4] >> 1) & 0x3F
    if payload.startswith(b"\x00\x00\x01") and len(payload) >= 5:
        return (payload[3] >> 1) & 0x3F
    return None


def _timestamp_delta(newer: int, older: int) -> int:
    """Return a signed 32-bit millisecond timestamp difference."""
    return ((newer - older + 0x80000000) & 0xFFFFFFFF) - 0x80000000


def extract_media(source: Path, hevc_output: Path, alaw_output: Path) -> dict:
    video_blocks = audio_blocks = video_frames = 0
    video_first = video_last = audio_first = audio_last = None
    audio_samples = 0
    audio_prefix = None
    with (source.open("rb") as stream, hevc_output.open("wb") as video,
          alaw_output.open("wb") as audio):
        header = stream.read(16)
        if len(header) != 16 or header[:4] != b"HXVT":
            raise ValueError("input is not a HiChip HXV file")
        width, height, _ = struct.unpack_from("<III", header, 4)
        while True:
            block_offset = stream.tell()
            block_header = stream.read(16)
            if not block_header:
                break
            if len(block_header) != 16:
                raise ValueError("truncated HXV block header at offset %d" % block_offset)
            magic = block_header[:4]
            size, timestamp, flags = struct.unpack_from("<III", block_header, 4)
            if magic not in VALID_BLOCKS:
                raise ValueError("unknown HXV block %r at offset %d" % (magic, block_offset))
            payload = stream.read(size)
            if len(payload) != size:
                raise ValueError("truncated %s payload at offset %d" %
                                 (magic.decode("ascii"), block_offset))
            if magic == b"HXVF":
                video.write(payload)
                video_blocks += 1
                kind = nal_type(payload)
                if kind is not None and kind <= 31:
                    video_frames += 1
                    if video_first is None:
                        video_first = timestamp
                    video_last = timestamp
            elif magic == b"HXAF":
                audio_blocks += 1
                if len(payload) == AUDIO_PACKET_SAMPLES + 4:
                    prefix = payload[:4]
                    if audio_prefix is None:
                        audio_prefix = prefix
                    elif prefix != audio_prefix:
                        raise ValueError("inconsistent HXAF private prefix at offset %d" %
                                         block_offset)
                    encoded = payload[4:]
                elif len(payload) == AUDIO_PACKET_SAMPLES:
                    encoded = payload
                else:
                    raise ValueError(
                        "unsupported HXAF payload length %d at offset %d; "
                        "expected 160/164-byte G.711 A-law" % (len(payload), block_offset)
                    )
                audio.write(encoded)
                audio_samples += len(encoded)
                if audio_first is None:
                    audio_first = timestamp
                audio_last = timestamp
            elif magic == b"HXFI":
                trailing = stream.read(1)
                if trailing:
                    raise ValueError("unexpected bytes after HXFI index")
                break
    video_duration = 0.0
    if video_first is not None and video_last is not None:
        video_duration = ((video_last - video_first) & 0xFFFFFFFF) / 1000.0
    audio_duration = audio_samples / float(AUDIO_SAMPLE_RATE)
    fps = ((video_frames - 1) / video_duration
           if video_duration > 0 and video_frames > 1 else 25.0)
    first_values = [value for value in (video_first, audio_first) if value is not None]
    timeline_first = min(first_values) if first_values else 0
    video_offset = (_timestamp_delta(video_first, timeline_first) / 1000.0
                    if video_first is not None else 0.0)
    audio_offset = (_timestamp_delta(audio_first, timeline_first) / 1000.0
                    if audio_first is not None else 0.0)
    return {
        "width": width, "height": height, "video_blocks": video_blocks,
        "video_frames": video_frames, "audio_blocks": audio_blocks,
        "video_duration": video_duration, "audio_duration": audio_duration,
        "fps": fps, "video_offset": video_offset, "audio_offset": audio_offset,
        "audio_samples": audio_samples,
        "audio_prefix": audio_prefix.hex() if audio_prefix is not None else None,
    }


def extract_video(source: Path, hevc_output: Path) -> dict:
    """Backward-compatible video extraction helper."""
    with tempfile.TemporaryDirectory(prefix="hichip_audio_") as temporary:
        return extract_media(source, hevc_output, Path(temporary) / "audio.alaw")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fps", type=float,
                        help="override frame rate inferred from HXV timestamps")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--keep-hevc", type=Path,
                        help="also keep the extracted Annex-B HEVC stream here")
    parser.add_argument("--keep-alaw", type=Path,
                        help="also keep the extracted 8 kHz mono PCMA stream here")
    parser.add_argument("--audio-bitrate", default="32k")
    parser.add_argument("--video-only", action="store_true",
                        help="skip HXAF audio and create the old video-only MP4")
    args = parser.parse_args()
    if args.output.exists() and not args.overwrite:
        raise FileExistsError("output exists; pass --overwrite: %s" % args.output)
    ffmpeg = shutil.which(args.ffmpeg)
    if ffmpeg is None:
        raise FileNotFoundError("ffmpeg executable was not found")
    args.output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="hichip_hxv_") as temporary:
        extracted = Path(temporary) / "video.h265"
        extracted_audio = Path(temporary) / "audio.alaw"
        info = extract_media(args.input, extracted, extracted_audio)
        fps = args.fps if args.fps is not None else info["fps"]
        if fps <= 0:
            raise ValueError("frame rate must be positive")
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "warning",
            "-y" if args.overwrite else "-n",
            "-fflags", "+genpts",
        ]
        if info["video_offset"] > 0:
            command += ["-itsoffset", "%.6f" % info["video_offset"]]
        command += ["-r", "%.9f" % fps,
            "-f", "hevc", "-i", str(extracted),
        ]
        include_audio = info["audio_blocks"] > 0 and not args.video_only
        if include_audio:
            if info["audio_offset"] > 0:
                command += ["-itsoffset", "%.6f" % info["audio_offset"]]
            command += [
                "-f", "alaw", "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "1",
                "-i", str(extracted_audio),
            ]
        command += ["-map", "0:v:0"]
        if include_audio:
            command += ["-map", "1:a:0"]
        command += ["-c:v", "copy", "-tag:v", "hvc1"]
        if include_audio:
            command += [
                "-c:a", "aac", "-b:a", args.audio_bitrate,
                "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "1",
            ]
        command += ["-movflags", "+faststart", str(args.output)]
        subprocess.run(command, check=True)
        if args.keep_hevc is not None:
            args.keep_hevc.parent.mkdir(parents=True, exist_ok=True)
            if args.keep_hevc.exists() and not args.overwrite:
                raise FileExistsError("HEVC output exists; pass --overwrite: %s" %
                                      args.keep_hevc)
            shutil.copyfile(extracted, args.keep_hevc)
        if args.keep_alaw is not None:
            args.keep_alaw.parent.mkdir(parents=True, exist_ok=True)
            if args.keep_alaw.exists() and not args.overwrite:
                raise FileExistsError("A-law output exists; pass --overwrite: %s" %
                                      args.keep_alaw)
            shutil.copyfile(extracted_audio, args.keep_alaw)

    print("input=%s" % args.input.resolve())
    print("output=%s" % args.output.resolve())
    print("video=%dx%d frames=%d duration=%.3fs fps=%.6f" %
          (info["width"], info["height"], info["video_frames"],
           info["video_duration"], fps))
    print("audio=pcma sample_rate=%d channels=1 packets=%d duration=%.3fs offset=%.3fs" %
          (AUDIO_SAMPLE_RATE, info["audio_blocks"], info["audio_duration"],
           info["audio_offset"]))
    print("hxaf_prefix=%s video_blocks=%d" %
          (info["audio_prefix"] or "none", info["video_blocks"]))
    print("MP4_SAVED_VIDEO_ONLY" if args.video_only or not info["audio_blocks"]
          else "MP4_SAVED_WITH_AUDIO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
