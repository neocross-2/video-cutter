"""End-to-end processing pipeline.

新方針 (2026-04): 文字起こしは Vrew に任せる。
このパイプラインは mp4 + SRT を受け取り、
Claude API で削除候補を抽出 → ffmpeg でカット → cut.mp4 + cut.srt を出力する。
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Callable

import yaml

from . import ai_cutter, srt_ops, video_ops
# from . import transcribe as tr  # 旧: Whisper自前文字起こし。Vrew方針に切替えたため無効化。

log = logging.getLogger("video-cutter.pipeline")

ProgressFn = Callable[[str], None]


def load_config(config_path: str) -> dict:
    with open(config_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _elapsed(t0: float) -> float:
    return time.monotonic() - t0


def process_video(
    mp4_path: str,
    srt_path: str,
    workspace_dir: str,
    config: dict,
    on_progress: ProgressFn | None = None,
) -> dict:
    def progress(step: str) -> None:
        if on_progress is not None:
            on_progress(step)

    stem = Path(mp4_path).stem
    output_dir = os.path.join(workspace_dir, "output", stem)
    audio_dir = os.path.join(workspace_dir, "audio")  # cut_video の中間ファイル置き場
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(audio_dir, exist_ok=True)

    total_t0 = time.monotonic()
    log.info("=" * 60)
    log.info("pipeline start: %s", mp4_path)
    log.info("  srt: %s", srt_path)
    log.info("  output_dir: %s", output_dir)

    # ========================================================================
    # 旧: Whisper 自前文字起こし (Vrew利用方針に変更したため無効化)
    # 将来戻す可能性があれば、下記を復活させて main.py の upload も1ファイル受付に戻す。
    # ------------------------------------------------------------------------
    # # 1. Extract audio
    # progress("extracting_audio")
    # log.info("[1/6] extract_audio: start")
    # t0 = time.monotonic()
    # wav_path = video_ops.extract_audio(mp4_path, audio_dir)
    # log.info("[1/6] extract_audio: done in %.1fs → %s", _elapsed(t0), wav_path)
    #
    # # 2. Whisper transcription + original SRT
    # progress("transcribing")
    # log.info("[2/6] transcribe: start")
    # t0 = time.monotonic()
    # segments = tr.transcribe(wav_path, config.get("initial_prompt", ""))
    # original_srt = srt_ops.segments_to_srt(segments)
    # original_srt_path = os.path.join(output_dir, "original.srt")
    # with open(original_srt_path, "w", encoding="utf-8") as f:
    #     f.write(original_srt)
    # log.info(
    #     "[2/6] transcribe: done in %.1fs, wrote %s (%d segments)",
    #     _elapsed(t0), original_srt_path, len(segments),
    # )
    # ========================================================================

    # 1. 受け取ったSRTをそのまま使う (Vrewからの入力を想定)
    progress("ingesting_srt")
    log.info("[1/4] ingest_srt: start")
    t0 = time.monotonic()
    # utf-8-sig で BOM を吸収 (Vrew出力にBOMが付くことがある)
    with open(srt_path, encoding="utf-8-sig") as f:
        original_srt = f.read()
    original_srt_path = os.path.join(output_dir, "original.srt")
    with open(original_srt_path, "w", encoding="utf-8") as f:
        f.write(original_srt)
    blocks_count = len(srt_ops.parse_srt(original_srt))
    log.info(
        "[1/4] ingest_srt: done in %.2fs, %d blocks → %s",
        _elapsed(t0), blocks_count, original_srt_path,
    )

    # 2. Claude API で削除候補抽出
    progress("ai_analyzing")
    log.info(
        "[2/4] ai_cutter: start (model=%s)",
        config.get("claude_model", "claude-sonnet-4-5"),
    )
    t0 = time.monotonic()
    cuts_raw = ai_cutter.suggest_cuts(
        original_srt,
        config["cut_prompt"],
        model=config.get("claude_model", "claude-sonnet-4-5"),
    )
    cuts_seconds: list[tuple[float, float]] = [
        (srt_ops.parse_srt_time(c["start_time"]),
         srt_ops.parse_srt_time(c["end_time"]))
        for c in cuts_raw
    ]
    total_cut = sum(e - s for s, e in cuts_seconds)
    log.info(
        "[2/4] ai_cutter: done in %.1fs, %d cuts (total %.1fs)",
        _elapsed(t0), len(cuts_raw), total_cut,
    )
    for i, c in enumerate(cuts_raw, 1):
        log.info(
            "  cut %d: %s → %s  %s",
            i, c.get("start_time"), c.get("end_time"), c.get("reason", ""),
        )

    # 3. 動画カット
    progress("cutting_video")
    log.info("[3/4] cut_video: start")
    t0 = time.monotonic()
    cut_mp4_path = os.path.join(output_dir, "cut.mp4")
    video_ops.cut_video(mp4_path, cuts_seconds, cut_mp4_path, audio_dir)
    log.info("[3/4] cut_video: done in %.1fs → %s", _elapsed(t0), cut_mp4_path)

    # 4. SRT時刻調整
    progress("adjusting_srt")
    log.info("[4/4] adjust_srt: start")
    t0 = time.monotonic()
    blocks = srt_ops.parse_srt(original_srt)
    cut_srt_text = srt_ops.adjust_srt(blocks, cuts_seconds)
    cut_srt_path = os.path.join(output_dir, "cut.srt")
    with open(cut_srt_path, "w", encoding="utf-8") as f:
        f.write(cut_srt_text)
    log.info("[4/4] adjust_srt: done in %.2fs → %s", _elapsed(t0), cut_srt_path)

    original_duration = video_ops.get_duration(mp4_path)
    cut_duration = video_ops.get_duration(cut_mp4_path)
    reduction_pct = (
        round((1.0 - cut_duration / original_duration) * 100, 1)
        if original_duration > 0 else 0.0
    )

    progress("completed")
    log.info(
        "pipeline done in %.1fs (%.1fs → %.1fs, -%.1f%%)",
        _elapsed(total_t0), original_duration, cut_duration, reduction_pct,
    )
    log.info("=" * 60)

    return {
        "output_dir": output_dir,
        "cut_mp4": cut_mp4_path,
        "cut_srt": cut_srt_path,
        "original_srt": original_srt_path,
        "cut_count": len(cuts_raw),
        "original_duration": original_duration,
        "cut_duration": cut_duration,
        "reduction_pct": reduction_pct,
    }
