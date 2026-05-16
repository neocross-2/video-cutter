"""ffmpeg operations: audio extraction, duration probe, video cutting."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from pathlib import Path

log = logging.getLogger("video-cutter.video_ops")


def get_duration(mp4_path: str) -> float:
    """Return video duration in seconds via ffprobe."""
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "json", mp4_path,
        ],
        capture_output=True, text=True, check=True,
    )
    return float(json.loads(result.stdout)["format"]["duration"])


def extract_audio(mp4_path: str, output_dir: str) -> str:
    """Extract 16kHz mono pcm_s16le wav from mp4."""
    os.makedirs(output_dir, exist_ok=True)
    out_path = os.path.join(output_dir, Path(mp4_path).stem + ".wav")
    t0 = time.monotonic()
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", mp4_path,
            "-vn", "-acodec", "pcm_s16le",
            "-ar", "16000", "-ac", "1",
            out_path,
        ],
        check=True, capture_output=True,
    )
    log.debug("extract_audio ffmpeg ran in %.2fs", time.monotonic() - t0)
    return out_path


def compute_keep_intervals(
    duration: float, cuts: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """Return intervals to keep after removing `cuts` from [0, duration]."""
    merged: list[list[float]] = []
    for s, e in sorted(cuts):
        s = max(0.0, s)
        e = min(duration, e)
        if e <= s:
            continue
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    keeps: list[tuple[float, float]] = []
    prev_end = 0.0
    for s, e in merged:
        if s > prev_end:
            keeps.append((prev_end, s))
        prev_end = e
    if prev_end < duration:
        keeps.append((prev_end, duration))
    return keeps


def cut_video(
    mp4_path: str,
    cuts_seconds: list[tuple[float, float]],
    output_path: str,
    work_dir: str,
) -> None:
    """Remove cut regions and output joined mp4.

    Uses hardware-accelerated h264_videotoolbox for re-encoding each kept
    segment (frame-accurate), then concats them losslessly with the concat
    demuxer. Tolerates zero cuts by just re-muxing the input.
    """
    duration = get_duration(mp4_path)
    keeps = compute_keep_intervals(duration, cuts_seconds)

    if not keeps:
        raise ValueError("Cut regions cover the entire video")

    os.makedirs(work_dir, exist_ok=True)
    log.info(
        "cut_video: input=%.1fs, %d cut region(s), %d keep region(s)",
        duration, len(cuts_seconds), len(keeps),
    )

    # No cuts → just copy stream into output
    if len(keeps) == 1 and keeps[0][0] <= 0.001 and keeps[0][1] >= duration - 0.001:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", mp4_path,
                "-c", "copy", "-movflags", "+faststart",
                output_path,
            ],
            check=True, capture_output=True,
        )
        return

    seg_paths: list[str] = []
    try:
        for i, (s, e) in enumerate(keeps):
            seg_path = os.path.join(work_dir, f"seg_{i:04d}.mp4")
            seg_duration = e - s
            t0 = time.monotonic()
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-ss", f"{s:.3f}",
                    "-i", mp4_path,
                    "-t", f"{seg_duration:.3f}",
                    "-c:v", "h264_videotoolbox",
                    "-b:v", "6M",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-movflags", "+faststart",
                    seg_path,
                ],
                check=True, capture_output=True,
            )
            log.info(
                "  keep %d/%d [%.1fs–%.1fs, %.1fs] encoded in %.1fs",
                i + 1, len(keeps), s, e, seg_duration, time.monotonic() - t0,
            )
            seg_paths.append(seg_path)

        list_path = os.path.join(work_dir, "concat.txt")
        with open(list_path, "w", encoding="utf-8") as f:
            for p in seg_paths:
                f.write(f"file '{os.path.abspath(p)}'\n")

        t0 = time.monotonic()
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "concat", "-safe", "0",
                "-i", list_path,
                "-c", "copy",
                "-movflags", "+faststart",
                output_path,
            ],
            check=True, capture_output=True,
        )
        log.info("  concat %d segments in %.2fs", len(seg_paths), time.monotonic() - t0)
    finally:
        for p in seg_paths:
            try:
                os.remove(p)
            except OSError:
                pass
        list_path = os.path.join(work_dir, "concat.txt")
        if os.path.exists(list_path):
            try:
                os.remove(list_path)
            except OSError:
                pass
