"""faster-whisper transcription wrapper, tuned for Apple Silicon CPU."""
from __future__ import annotations

import logging
import time

from faster_whisper import WhisperModel

log = logging.getLogger("video-cutter.transcribe")

# Tuning notes for M3 16GB:
# - device="cpu": CTranslate2 has no Apple MPS backend, so CPU is the only option.
# - compute_type="int8": fastest on Apple Silicon CPU (best throughput for large-v3).
# - beam_size=1 + best_of=1: the single biggest speedup. Default beam=5 is 3-5x slower.
# - condition_on_previous_text=False: avoids long-form hallucination loops; also faster.
# - vad_filter=True: skips silence, substantial speedup for recorded talk with pauses.
# - cpu_threads=0: let CTranslate2 auto-pick thread count.
_MODEL_SIZE = "large-v3"
_DEVICE = "cpu"
_COMPUTE_TYPE = "int8"

_model: WhisperModel | None = None


def _get_model() -> WhisperModel:
    global _model
    if _model is None:
        log.info(
            "loading Whisper model: %s (device=%s, compute_type=%s)",
            _MODEL_SIZE, _DEVICE, _COMPUTE_TYPE,
        )
        t0 = time.monotonic()
        _model = WhisperModel(
            _MODEL_SIZE,
            device=_DEVICE,
            compute_type=_COMPUTE_TYPE,
            cpu_threads=0,
        )
        log.info("Whisper model ready in %.1fs", time.monotonic() - t0)
    return _model


def transcribe(audio_path: str, initial_prompt: str) -> list:
    model = _get_model()
    log.info("transcribe start: %s", audio_path)
    t0 = time.monotonic()

    segments_gen, info = model.transcribe(
        audio_path,
        language="ja",
        initial_prompt=initial_prompt,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        beam_size=1,
        best_of=1,
        condition_on_previous_text=False,
    )
    log.info(
        "audio: duration=%.1fs, detected_language=%s (prob=%.2f)",
        info.duration, info.language, info.language_probability,
    )

    segments: list = []
    last_log = 0.0
    for i, seg in enumerate(segments_gen, 1):
        segments.append(seg)
        now = time.monotonic()
        # Log first segment immediately, then throttle to ~every 0.5s.
        if i == 1 or (now - last_log) >= 0.5:
            elapsed = now - t0
            progress_pct = (seg.end / info.duration * 100) if info.duration > 0 else 0
            speed = (seg.end / elapsed) if elapsed > 0 else 0
            log.info(
                "seg %3d [%6.1fs→%6.1fs] %5.1f%% (%.2fx rt) %s",
                i, seg.start, seg.end, progress_pct, speed,
                (seg.text or "").strip()[:50],
            )
            last_log = now

    elapsed = time.monotonic() - t0
    rt_ratio = info.duration / elapsed if elapsed > 0 else 0
    log.info(
        "transcribe done: %d segments in %.1fs (%.2fx realtime)",
        len(segments), elapsed, rt_ratio,
    )
    return segments
