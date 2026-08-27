"""Detect local object motion in day/night surveillance video.

The detector uses grayscale temporal structure, global illumination correction,
connected components and temporal hysteresis.  It never depends on color.
"""

import argparse
import csv
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Iterable, Optional, Sequence

import cv2
import numpy as np


@dataclass
class Thresholds:
    pixel: float
    component_ratio: float
    changed_ratio: float


@dataclass
class FrameMetric:
    time: float
    candidate: bool
    changed_ratio: float
    component_ratio: float
    global_shift: float
    global_change: bool
    boxes: list[tuple[int, int, int, int]]


def parse_roi(value: str) -> tuple[float, float, float, float]:
    try:
        values = tuple(float(part) for part in value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("ROI must be x,y,width,height") from exc
    if len(values) != 4 or any(item < 0 or item > 1 for item in values):
        raise argparse.ArgumentTypeError("ROI values must be normalized numbers from 0 to 1")
    x, y, width, height = values
    if x + width > 1 or y + height > 1:
        raise argparse.ArgumentTypeError("ROI extends outside the frame")
    return values


def video_info(path: Path) -> tuple[float, int, int, float]:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError("cannot open video: %s" % path)
    fps = capture.get(cv2.CAP_PROP_FPS) or 0.0
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    capture.release()
    duration = count / fps if fps > 0 else 0.0
    return fps, width, height, duration


def build_valid_mask(width: int, height: int,
                     excluded: Sequence[tuple[float, float, float, float]]) -> np.ndarray:
    mask = np.full((height, width), 255, dtype=np.uint8)
    for x, y, roi_width, roi_height in excluded:
        left = round(x * width)
        top = round(y * height)
        right = round((x + roi_width) * width)
        bottom = round((y + roi_height) * height)
        cv2.rectangle(mask, (left, top), (right, bottom), 0, -1)
    return mask


def preprocess(frame: np.ndarray, analysis_width: int) -> tuple[np.ndarray, np.ndarray]:
    source_height, source_width = frame.shape[:2]
    width = min(analysis_width, source_width)
    height = max(1, round(source_height * width / source_width))
    resized = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    # Blurring suppresses HEVC block/ringing noise and night-vision sensor noise.
    gray = cv2.GaussianBlur(gray, (7, 7), 0)
    return resized, gray


def sampled_frames(path: Path, analysis_fps: float, analysis_width: int):
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError("cannot open video: %s" % path)
    source_fps = capture.get(cv2.CAP_PROP_FPS) or analysis_fps
    step = max(1, round(source_fps / analysis_fps))
    frame_index = 0
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if frame_index % step == 0:
                timestamp = frame_index / source_fps
                color, gray = preprocess(frame, analysis_width)
                yield timestamp, color, gray
            frame_index += 1
    finally:
        capture.release()


def corrected_difference(previous: np.ndarray, current: np.ndarray,
                         valid_mask: np.ndarray) -> tuple[np.ndarray, float, float]:
    signed = current.astype(np.int16) - previous.astype(np.int16)
    valid_values = signed[valid_mask != 0]
    global_shift = float(np.median(valid_values)) if valid_values.size else 0.0
    corrected = np.abs(signed.astype(np.float32) - global_shift)
    corrected[valid_mask == 0] = 0
    raw_changed = float(np.mean(np.abs(valid_values) > 25)) if valid_values.size else 0.0
    return corrected, global_shift, raw_changed


def component_metrics(diff: np.ndarray, valid_mask: np.ndarray, pixel_threshold: float,
                      minimum_component_ratio: float):
    binary = np.where(diff >= pixel_threshold, 255, 0).astype(np.uint8)
    binary = cv2.bitwise_and(binary, valid_mask)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    valid_area = max(1, cv2.countNonZero(valid_mask))
    minimum_area = valid_area * minimum_component_ratio
    boxes = []
    total_area = 0.0
    maximum_area = 0.0
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < minimum_area:
            continue
        maximum_area = max(maximum_area, area)
        total_area += area
        boxes.append(cv2.boundingRect(contour))
    return total_area / valid_area, maximum_area / valid_area, boxes, binary


def calibrate(background: Path, analysis_fps: float, analysis_width: int,
              excluded, minimum_pixel: float, minimum_component_ratio: float,
              minimum_changed_ratio: float) -> tuple[Thresholds, dict]:
    previous = None
    noise_quantiles = []
    valid_mask = None
    for _, _, gray in sampled_frames(background, analysis_fps, analysis_width):
        if valid_mask is None:
            valid_mask = build_valid_mask(gray.shape[1], gray.shape[0], excluded)
        if previous is not None:
            diff, _, _ = corrected_difference(previous, gray, valid_mask)
            values = diff[valid_mask != 0]
            if values.size:
                noise_quantiles.append(float(np.percentile(values, 99.5)))
        previous = gray
    if not noise_quantiles or valid_mask is None:
        raise ValueError("background video has too few readable frames")
    pixel = max(minimum_pixel, float(np.percentile(noise_quantiles, 99.0)) + 3.0)

    component_values = []
    changed_values = []
    previous = None
    for _, _, gray in sampled_frames(background, analysis_fps, analysis_width):
        if previous is not None:
            diff, shift, raw_changed = corrected_difference(previous, gray, valid_mask)
            if not (abs(shift) > 30 and raw_changed > 0.5):
                changed, component, _, _ = component_metrics(
                    diff, valid_mask, pixel, minimum_component_ratio
                )
                changed_values.append(changed)
                component_values.append(component)
        previous = gray
    component = max(minimum_component_ratio,
                    float(np.percentile(component_values, 99.5)) * 1.5)
    changed = max(minimum_changed_ratio,
                  float(np.percentile(changed_values, 99.5)) * 1.5)
    return Thresholds(pixel, component, changed), {
        "frames": len(noise_quantiles) + 1,
        "noise_q995_median": float(np.median(noise_quantiles)),
        "noise_q995_p99": float(np.percentile(noise_quantiles, 99.0)),
        "background_component_p995": float(np.percentile(component_values, 99.5)),
        "background_changed_p995": float(np.percentile(changed_values, 99.5)),
    }


def format_time(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    secs, milliseconds = divmod(milliseconds, 1000)
    return "%02d:%02d:%02d.%03d" % (hours, minutes, secs, milliseconds)


def build_intervals(metrics: Sequence[FrameMetric], minimum_hits: int,
                    idle_hold: float, pre_roll: float, post_roll: float,
                    duration: float) -> list[dict]:
    hits = [metric.time for metric in metrics if metric.candidate and not metric.global_change]
    if not hits:
        return []
    groups = []
    current = [hits[0]]
    for timestamp in hits[1:]:
        if timestamp - current[-1] <= idle_hold:
            current.append(timestamp)
        else:
            groups.append(current)
            current = [timestamp]
    groups.append(current)
    intervals = []
    for group in groups:
        if len(group) < minimum_hits:
            continue
        start = max(0.0, group[0] - pre_roll)
        end = min(duration, group[-1] + post_roll)
        if intervals and start <= intervals[-1]["end"]:
            intervals[-1]["end"] = max(intervals[-1]["end"], end)
            intervals[-1]["end_text"] = format_time(intervals[-1]["end"])
            intervals[-1]["hits"] += len(group)
        else:
            intervals.append({
                "start": round(start, 3), "end": round(end, 3),
                "start_text": format_time(start), "end_text": format_time(end),
                "hits": len(group),
            })
    return intervals


def analyze(source: Path, thresholds: Thresholds, analysis_fps: float,
            analysis_width: int, excluded, minimum_component_ratio: float,
            output_video: Optional[Path]) -> tuple[list[FrameMetric], dict]:
    metrics = []
    previous = None
    valid_mask = None
    writer = None
    global_events = 0
    try:
        for timestamp, color, gray in sampled_frames(source, analysis_fps, analysis_width):
            if valid_mask is None:
                valid_mask = build_valid_mask(gray.shape[1], gray.shape[0], excluded)
                if output_video is not None:
                    output_video.parent.mkdir(parents=True, exist_ok=True)
                    writer = cv2.VideoWriter(
                        str(output_video), cv2.VideoWriter_fourcc(*"mp4v"),
                        analysis_fps, (color.shape[1], color.shape[0])
                    )
                    if not writer.isOpened():
                        raise RuntimeError("cannot create annotated video: %s" % output_video)
            if previous is None:
                previous = gray
                continue
            diff, shift, raw_changed = corrected_difference(previous, gray, valid_mask)
            global_change = abs(shift) > 30 and raw_changed > 0.5
            if global_change:
                global_events += 1
                changed = component = 0.0
                boxes = []
            else:
                changed, component, boxes, _ = component_metrics(
                    diff, valid_mask, thresholds.pixel, minimum_component_ratio
                )
            candidate = (not global_change and component >= thresholds.component_ratio
                         and changed >= thresholds.changed_ratio)
            metric = FrameMetric(timestamp, candidate, changed, component,
                                 shift, global_change, boxes)
            metrics.append(metric)
            if writer is not None:
                for x, y, width, height in boxes:
                    cv2.rectangle(color, (x, y), (x + width, y + height),
                                  (0, 255, 0) if candidate else (0, 180, 255), 2)
                for x, y, width, height in excluded:
                    left, top = round(x * color.shape[1]), round(y * color.shape[0])
                    right = round((x + width) * color.shape[1])
                    bottom = round((y + height) * color.shape[0])
                    cv2.rectangle(color, (left, top), (right, bottom), (0, 0, 255), 1)
                label = ("MOTION" if candidate else
                         "GLOBAL LIGHT CHANGE" if global_change else "still")
                cv2.putText(color, "%s  %s  area=%.4f" %
                            (format_time(timestamp), label, changed),
                            (12, color.shape[0] - 18), cv2.FONT_HERSHEY_SIMPLEX,
                            0.55, (0, 255, 0) if candidate else (255, 255, 255), 2)
                writer.write(color)
            previous = gray
    finally:
        if writer is not None:
            writer.release()
    return metrics, {"analyzed_frames": len(metrics) + 1,
                     "global_light_events": global_events}


def write_scores(path: Path, metrics: Iterable[FrameMetric]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["seconds", "time", "candidate", "changed_ratio",
                         "component_ratio", "global_shift", "global_change"])
        for item in metrics:
            writer.writerow(["%.3f" % item.time, format_time(item.time), int(item.candidate),
                             "%.8f" % item.changed_ratio,
                             "%.8f" % item.component_ratio,
                             "%.3f" % item.global_shift, int(item.global_change)])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--background", type=Path,
                        help="known no-motion video used to calibrate noise thresholds")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--scores-csv", type=Path)
    parser.add_argument("--annotated-video", type=Path)
    parser.add_argument("--analysis-fps", type=float, default=2.0)
    parser.add_argument("--analysis-width", type=int, default=640)
    parser.add_argument("--exclude-roi", action="append", type=parse_roi, default=[])
    parser.add_argument("--pixel-threshold", type=float, default=14.0)
    parser.add_argument("--component-ratio", type=float, default=0.0008)
    parser.add_argument("--changed-ratio", type=float, default=0.0015)
    parser.add_argument("--minimum-hits", type=int, default=2)
    parser.add_argument("--idle-hold", type=float, default=3.0)
    parser.add_argument("--pre-roll", type=float, default=2.0)
    parser.add_argument("--post-roll", type=float, default=3.0)
    args = parser.parse_args()
    if args.analysis_fps <= 0 or args.analysis_width < 64:
        parser.error("analysis FPS must be positive and width at least 64")
    _, width, height, duration = video_info(args.input)
    if args.background:
        thresholds, calibration = calibrate(
            args.background, args.analysis_fps, args.analysis_width, args.exclude_roi,
            args.pixel_threshold, args.component_ratio, args.changed_ratio,
        )
    else:
        thresholds = Thresholds(args.pixel_threshold, args.component_ratio,
                                args.changed_ratio)
        calibration = None
    metrics, analysis = analyze(
        args.input, thresholds, args.analysis_fps, args.analysis_width,
        args.exclude_roi, args.component_ratio, args.annotated_video,
    )
    intervals = build_intervals(
        metrics, args.minimum_hits, args.idle_hold, args.pre_roll,
        args.post_roll, duration,
    )
    output = args.output or args.input.with_suffix(".motion.json")
    scores = args.scores_csv or output.with_suffix(".scores.csv")
    result = {
        "input": str(args.input.resolve()),
        "background": str(args.background.resolve()) if args.background else None,
        "video": {"width": width, "height": height, "duration": duration},
        "analysis": {"fps": args.analysis_fps, "width": args.analysis_width,
                     **analysis},
        "thresholds": {"pixel": thresholds.pixel,
                       "component_ratio": thresholds.component_ratio,
                       "changed_ratio": thresholds.changed_ratio},
        "excluded_rois": args.exclude_roi,
        "calibration": calibration,
        "motion_intervals": intervals,
        "motion_seconds": round(sum(item["end"] - item["start"] for item in intervals), 3),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_scores(scores, metrics)
    print("thresholds pixel=%.2f component=%.6f changed=%.6f" %
          (thresholds.pixel, thresholds.component_ratio, thresholds.changed_ratio))
    print("motion_intervals=%d motion_seconds=%.3f" %
          (len(intervals), result["motion_seconds"]))
    for index, item in enumerate(intervals):
        print("[%d] %s - %s hits=%d" %
              (index, item["start_text"], item["end_text"], item["hits"]))
    print("json=%s" % output.resolve())
    print("scores=%s" % scores.resolve())
    if args.annotated_video:
        print("annotated=%s" % args.annotated_video.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
