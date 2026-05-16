"""FastAPI entry point: upload, status polling, open-folder, static UI."""
from __future__ import annotations

import asyncio
import logging
import subprocess
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import pipeline, srt_cutter, srt_formatter, srt_layout, srt_merger, srt_splitter

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("video-cutter.main")

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace"
INPUT_DIR = WORKSPACE / "input"
OUTPUT_DIR = WORKSPACE / "output"
AUDIO_DIR = WORKSPACE / "audio"
CONFIG_PATH = ROOT / "config.yaml"
STATIC_DIR = ROOT / "static"

for d in (INPUT_DIR, OUTPUT_DIR, AUDIO_DIR):
    d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="video-cutter")

jobs: dict[str, dict[str, Any]] = {}


async def _stream_to_file(upload: UploadFile, dest: Path) -> None:
    with open(dest, "wb") as f:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)


@app.post("/upload")
async def upload(
    video: UploadFile = File(...),
    srt: UploadFile = File(...),
) -> dict:
    """新方針: mp4 + Vrew出力SRT の2ファイルを受け取る。"""
    if not video.filename or not video.filename.lower().endswith(".mp4"):
        raise HTTPException(status_code=400, detail="mp4ファイルが必要です")
    if not srt.filename or not srt.filename.lower().endswith(".srt"):
        raise HTTPException(status_code=400, detail="srtファイルが必要です")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = Path(video.filename).stem.replace(" ", "_").replace("/", "_")
    mp4_path = INPUT_DIR / f"{ts}_{safe_stem}.mp4"
    srt_path = INPUT_DIR / f"{ts}_{safe_stem}.srt"

    await _stream_to_file(video, mp4_path)
    await _stream_to_file(srt, srt_path)
    log.info("uploaded: %s + %s", mp4_path.name, srt_path.name)

    job_id = uuid.uuid4().hex
    jobs[job_id] = {
        "status": "queued",
        "step": "queued",
        "result": None,
        "error": None,
    }

    asyncio.create_task(_run_pipeline(job_id, str(mp4_path), str(srt_path)))
    return {"job_id": job_id}


async def _run_pipeline(job_id: str, mp4_path: str, srt_path: str) -> None:
    try:
        config = pipeline.load_config(str(CONFIG_PATH))
    except Exception as e:
        log.exception("config load failed")
        jobs[job_id].update(status="failed", error=f"config load failed: {e}")
        return

    def on_progress(step: str) -> None:
        jobs[job_id]["status"] = "running" if step != "completed" else "completed"
        jobs[job_id]["step"] = step

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None,
            lambda: pipeline.process_video(
                mp4_path, srt_path, str(WORKSPACE), config, on_progress=on_progress
            ),
        )
        jobs[job_id].update(status="completed", step="completed", result=result)
    except Exception as e:
        log.exception("pipeline failed for job %s", job_id)
        traceback.print_exc()
        jobs[job_id].update(status="failed", error=str(e))


# ============================================================
# モード2: SRT整形 (動画カットはしない)
# ============================================================

@app.post("/format-srt")
async def format_srt_upload(srt: UploadFile = File(...)) -> dict:
    """モード2: SRT 1ファイルを受け取り、整形済みSRTを生成する。"""
    if not srt.filename or not srt.filename.lower().endswith(".srt"):
        raise HTTPException(status_code=400, detail="srtファイルが必要です")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = Path(srt.filename).stem.replace(" ", "_").replace("/", "_")
    stem_full = f"{ts}_{safe_stem}"
    srt_path = INPUT_DIR / f"{stem_full}.srt"

    await _stream_to_file(srt, srt_path)
    log.info("uploaded (format mode): %s", srt_path.name)

    job_id = uuid.uuid4().hex
    jobs[job_id] = {
        "status": "queued",
        "step": "queued",
        "result": None,
        "error": None,
    }

    asyncio.create_task(_run_format(job_id, str(srt_path), stem_full))
    return {"job_id": job_id}


async def _run_format(job_id: str, srt_path: str, stem_full: str) -> None:
    try:
        config = pipeline.load_config(str(CONFIG_PATH))
    except Exception as e:
        log.exception("config load failed")
        jobs[job_id].update(status="failed", error=f"config load failed: {e}")
        return

    def on_progress(step: str) -> None:
        jobs[job_id]["status"] = "running" if step != "completed" else "completed"
        jobs[job_id]["step"] = step

    def do_format() -> dict:
        on_progress("reading_srt")
        log.info("format mode start: %s", srt_path)
        # utf-8-sig で BOM を吸収
        with open(srt_path, encoding="utf-8-sig") as f:
            srt_content = f.read()

        output_dir = OUTPUT_DIR / f"{stem_full}_formatted"
        output_dir.mkdir(parents=True, exist_ok=True)

        original_out = output_dir / "original.srt"
        with open(original_out, "w", encoding="utf-8") as f:
            f.write(srt_content)

        on_progress("formatting")
        result = srt_formatter.format_srt(srt_content, config)

        # 整形+[CUT]マーカー付きSRT
        formatted_out = output_dir / "formatted_with_cuts.srt"
        with open(formatted_out, "w", encoding="utf-8") as f:
            f.write(result["formatted_srt"])

        # Vrewエージェント用の英語指示書
        instructions = srt_formatter.generate_cut_instructions(result["cut_count"])
        instr_out = output_dir / "cut_instructions_en.txt"
        with open(instr_out, "w", encoding="utf-8") as f:
            f.write(instructions)

        log.info(
            "format mode done: %d blocks, %d CUT, %d ( ) completions → %s + %s",
            result["block_count"],
            result["cut_count"],
            result.get("completion_count", 0),
            formatted_out.name,
            instr_out.name,
        )
        on_progress("completed")
        return {
            "mode": "format",
            "output_dir": str(output_dir),
            "formatted_srt": str(formatted_out),
            "cut_instructions": str(instr_out),
            "original_srt": str(original_out),
            "block_count": result["block_count"],
            "cut_count": result["cut_count"],
            "cuts": result["cuts"],
            "completion_count": result.get("completion_count", 0),
            "completions": result.get("completions", []),
        }

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, do_format)
        jobs[job_id].update(status="completed", step="completed", result=result)
    except Exception as e:
        log.exception("format failed for job %s", job_id)
        traceback.print_exc()
        jobs[job_id].update(status="failed", error=str(e))


# ============================================================
# モード3: カット判定 (動画には触らず、[CUT]マーカー付きSRT + 英語指示書を出力)
# ============================================================

@app.post("/detect-cuts")
async def detect_cuts_upload(srt: UploadFile = File(...)) -> dict:
    """モード3: SRT 1ファイルを受け取り、カット候補を判定する。"""
    if not srt.filename or not srt.filename.lower().endswith(".srt"):
        raise HTTPException(status_code=400, detail="srtファイルが必要です")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = Path(srt.filename).stem.replace(" ", "_").replace("/", "_")
    stem_full = f"{ts}_{safe_stem}"
    srt_path = INPUT_DIR / f"{stem_full}.srt"

    await _stream_to_file(srt, srt_path)
    log.info("uploaded (cut-detect mode): %s", srt_path.name)

    job_id = uuid.uuid4().hex
    jobs[job_id] = {
        "status": "queued",
        "step": "queued",
        "result": None,
        "error": None,
    }

    asyncio.create_task(_run_cut_detect(job_id, str(srt_path), stem_full))
    return {"job_id": job_id}


async def _run_cut_detect(job_id: str, srt_path: str, stem_full: str) -> None:
    try:
        config = pipeline.load_config(str(CONFIG_PATH))
    except Exception as e:
        log.exception("config load failed")
        jobs[job_id].update(status="failed", error=f"config load failed: {e}")
        return

    def on_progress(step: str) -> None:
        jobs[job_id]["status"] = "running" if step != "completed" else "completed"
        jobs[job_id]["step"] = step

    def do_detect() -> dict:
        on_progress("reading_srt")
        log.info("cut-detect mode start: %s", srt_path)
        with open(srt_path, encoding="utf-8-sig") as f:
            srt_content = f.read()

        output_dir = OUTPUT_DIR / f"{stem_full}_cuts"
        output_dir.mkdir(parents=True, exist_ok=True)

        original_out = output_dir / "original.srt"
        with open(original_out, "w", encoding="utf-8") as f:
            f.write(srt_content)

        on_progress("detecting_cuts")
        result = srt_cutter.process_cut_detection(srt_content, config)

        srt_out = output_dir / "srt_with_cuts.srt"
        with open(srt_out, "w", encoding="utf-8") as f:
            f.write(result["srt_with_cuts"])

        instr_out = output_dir / "vrew_instructions.txt"
        with open(instr_out, "w", encoding="utf-8") as f:
            f.write(result["vrew_instructions"])

        log.info(
            "cut-detect done: %d blocks, %d cut candidates → %s",
            result["block_count"], result["cut_count"], output_dir,
        )
        on_progress("completed")
        reduction_pct = (
            round(100.0 * result["cut_count"] / result["block_count"], 1)
            if result["block_count"] > 0 else 0.0
        )
        return {
            "mode": "cut-detect",
            "output_dir": str(output_dir),
            "srt_with_cuts": str(srt_out),
            "vrew_instructions": str(instr_out),
            "original_srt": str(original_out),
            "block_count": result["block_count"],
            "cut_count": result["cut_count"],
            "cuts": result["cuts"],
            "reduction_pct": reduction_pct,
        }

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, do_detect)
        jobs[job_id].update(status="completed", step="completed", result=result)
    except Exception as e:
        log.exception("cut-detect failed for job %s", job_id)
        traceback.print_exc()
        jobs[job_id].update(status="failed", error=str(e))


# ============================================================
# モード3 (新): 字幕レイアウト調整
# (改行直接適用 + [MERGE-START/MID/END] と [SPLIT] のマーカー提案)
# ============================================================

@app.post("/layout-srt")
async def layout_srt_upload(srt: UploadFile = File(...)) -> dict:
    """モード3 (新): SRT 1ファイルを受け取り、字幕レイアウト調整を実行する。"""
    if not srt.filename or not srt.filename.lower().endswith(".srt"):
        raise HTTPException(status_code=400, detail="srtファイルが必要です")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = Path(srt.filename).stem.replace(" ", "_").replace("/", "_")
    stem_full = f"{ts}_{safe_stem}"
    srt_path = INPUT_DIR / f"{stem_full}.srt"

    await _stream_to_file(srt, srt_path)
    log.info("uploaded (layout mode): %s", srt_path.name)

    job_id = uuid.uuid4().hex
    jobs[job_id] = {
        "status": "queued",
        "step": "queued",
        "result": None,
        "error": None,
    }

    asyncio.create_task(_run_layout(job_id, str(srt_path), stem_full))
    return {"job_id": job_id}


async def _run_layout(job_id: str, srt_path: str, stem_full: str) -> None:
    try:
        config = pipeline.load_config(str(CONFIG_PATH))
    except Exception as e:
        log.exception("config load failed")
        jobs[job_id].update(status="failed", error=f"config load failed: {e}")
        return

    def on_progress(step: str) -> None:
        jobs[job_id]["status"] = "running" if step != "completed" else "completed"
        jobs[job_id]["step"] = step

    def do_layout() -> dict:
        on_progress("reading_srt")
        log.info("layout mode start: %s", srt_path)
        with open(srt_path, encoding="utf-8-sig") as f:
            srt_content = f.read()

        output_dir = OUTPUT_DIR / f"{stem_full}_layout"
        output_dir.mkdir(parents=True, exist_ok=True)

        original_out = output_dir / "original.srt"
        with open(original_out, "w", encoding="utf-8") as f:
            f.write(srt_content)

        on_progress("layouting")
        result = srt_layout.process_layout(srt_content, config)

        srt_out = output_dir / "srt_with_layout.srt"
        with open(srt_out, "w", encoding="utf-8") as f:
            f.write(result["srt_with_layout"])

        merge_inst = srt_layout.generate_merge_instructions(result["merge_count"])
        merge_out = output_dir / "merge_instructions_en.txt"
        with open(merge_out, "w", encoding="utf-8") as f:
            f.write(merge_inst)

        split_inst = srt_layout.generate_split_instructions(result["split_count"])
        split_out = output_dir / "split_instructions_en.txt"
        with open(split_out, "w", encoding="utf-8") as f:
            f.write(split_inst)

        log.info(
            "layout mode done: %d blocks, %d merge groups, %d split blocks → %s",
            result["block_count"],
            result["merge_count"],
            result["split_count"],
            output_dir,
        )
        on_progress("completed")
        return {
            "mode": "layout",
            "output_dir": str(output_dir),
            "srt_with_layout": str(srt_out),
            "merge_instructions": str(merge_out),
            "split_instructions": str(split_out),
            "original_srt": str(original_out),
            "block_count": result["block_count"],
            "merge_count": result["merge_count"],
            "merges": result["merges"],
            "split_count": result["split_count"],
            "splits": result["splits"],
        }

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, do_layout)
        jobs[job_id].update(status="completed", step="completed", result=result)
    except Exception as e:
        log.exception("layout failed for job %s", job_id)
        traceback.print_exc()
        jobs[job_id].update(status="failed", error=str(e))


# ============================================================
# モード3a (新): 結合判定
# ============================================================

@app.post("/merge-srt")
async def merge_srt_upload(srt: UploadFile = File(...)) -> dict:
    """モード3a: SRT 1ファイルを受け取り、結合候補を判定する。"""
    if not srt.filename or not srt.filename.lower().endswith(".srt"):
        raise HTTPException(status_code=400, detail="srtファイルが必要です")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = Path(srt.filename).stem.replace(" ", "_").replace("/", "_")
    stem_full = f"{ts}_{safe_stem}"
    srt_path = INPUT_DIR / f"{stem_full}.srt"

    await _stream_to_file(srt, srt_path)
    log.info("uploaded (merge mode): %s", srt_path.name)

    job_id = uuid.uuid4().hex
    jobs[job_id] = {
        "status": "queued",
        "step": "queued",
        "result": None,
        "error": None,
    }

    asyncio.create_task(_run_merge(job_id, str(srt_path), stem_full))
    return {"job_id": job_id}


async def _run_merge(job_id: str, srt_path: str, stem_full: str) -> None:
    try:
        config = pipeline.load_config(str(CONFIG_PATH))
    except Exception as e:
        log.exception("config load failed")
        jobs[job_id].update(status="failed", error=f"config load failed: {e}")
        return

    def on_progress(step: str) -> None:
        jobs[job_id]["status"] = "running" if step != "completed" else "completed"
        jobs[job_id]["step"] = step

    def do_merge() -> dict:
        on_progress("reading_srt")
        log.info("merge mode start: %s", srt_path)
        with open(srt_path, encoding="utf-8-sig") as f:
            srt_content = f.read()

        output_dir = OUTPUT_DIR / f"{stem_full}_merges"
        output_dir.mkdir(parents=True, exist_ok=True)

        original_out = output_dir / "original.srt"
        with open(original_out, "w", encoding="utf-8") as f:
            f.write(srt_content)

        on_progress("detecting_merges")
        result = srt_merger.detect_merges(srt_content, config)

        srt_out = output_dir / "srt_with_merges.srt"
        with open(srt_out, "w", encoding="utf-8") as f:
            f.write(result["srt_with_merges"])

        instructions = srt_merger.generate_merge_instructions(result["merge_count"])
        instr_out = output_dir / "merge_instructions_en.txt"
        with open(instr_out, "w", encoding="utf-8") as f:
            f.write(instructions)

        log.info(
            "merge mode done: %d blocks, %d merge groups → %s",
            result["block_count"], result["merge_count"], output_dir,
        )
        on_progress("completed")
        return {
            "mode": "merge",
            "output_dir": str(output_dir),
            "srt_with_merges": str(srt_out),
            "merge_instructions": str(instr_out),
            "original_srt": str(original_out),
            "block_count": result["block_count"],
            "merge_count": result["merge_count"],
            "merges": result["merges"],
        }

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, do_merge)
        jobs[job_id].update(status="completed", step="completed", result=result)
    except Exception as e:
        log.exception("merge failed for job %s", job_id)
        traceback.print_exc()
        jobs[job_id].update(status="failed", error=str(e))


# ============================================================
# モード3b (新): 改行・分割判定
# ============================================================

@app.post("/split-srt")
async def split_srt_upload(srt: UploadFile = File(...)) -> dict:
    """モード3b: SRT 1ファイルを受け取り、改行・分割を判定する。"""
    if not srt.filename or not srt.filename.lower().endswith(".srt"):
        raise HTTPException(status_code=400, detail="srtファイルが必要です")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = Path(srt.filename).stem.replace(" ", "_").replace("/", "_")
    stem_full = f"{ts}_{safe_stem}"
    srt_path = INPUT_DIR / f"{stem_full}.srt"

    await _stream_to_file(srt, srt_path)
    log.info("uploaded (split mode): %s", srt_path.name)

    job_id = uuid.uuid4().hex
    jobs[job_id] = {
        "status": "queued",
        "step": "queued",
        "result": None,
        "error": None,
    }

    asyncio.create_task(_run_split(job_id, str(srt_path), stem_full))
    return {"job_id": job_id}


async def _run_split(job_id: str, srt_path: str, stem_full: str) -> None:
    try:
        config = pipeline.load_config(str(CONFIG_PATH))
    except Exception as e:
        log.exception("config load failed")
        jobs[job_id].update(status="failed", error=f"config load failed: {e}")
        return

    def on_progress(step: str) -> None:
        jobs[job_id]["status"] = "running" if step != "completed" else "completed"
        jobs[job_id]["step"] = step

    def do_split() -> dict:
        on_progress("reading_srt")
        log.info("split mode start: %s", srt_path)
        with open(srt_path, encoding="utf-8-sig") as f:
            srt_content = f.read()

        output_dir = OUTPUT_DIR / f"{stem_full}_layout"
        output_dir.mkdir(parents=True, exist_ok=True)

        original_out = output_dir / "original.srt"
        with open(original_out, "w", encoding="utf-8") as f:
            f.write(srt_content)

        on_progress("detecting_splits")
        result = srt_splitter.detect_splits(srt_content, config)

        srt_out = output_dir / "srt_with_layout.srt"
        with open(srt_out, "w", encoding="utf-8") as f:
            f.write(result["srt_with_layout"])

        instructions = srt_splitter.generate_split_instructions(result["split_count"])
        instr_out = output_dir / "split_instructions_en.txt"
        with open(instr_out, "w", encoding="utf-8") as f:
            f.write(instructions)

        log.info(
            "split mode done: %d blocks, %d newlines, %d splits in %d blocks → %s",
            result["block_count"],
            result["newline_count"],
            sum(s["split_count"] for s in result["splits"]),
            result["split_count"],
            output_dir,
        )
        on_progress("completed")
        return {
            "mode": "split",
            "output_dir": str(output_dir),
            "srt_with_layout": str(srt_out),
            "split_instructions": str(instr_out),
            "original_srt": str(original_out),
            "block_count": result["block_count"],
            "split_count": result["split_count"],
            "splits": result["splits"],
            "newline_count": result["newline_count"],
            "newlines": result["newlines"],
        }

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, do_split)
        jobs[job_id].update(status="completed", step="completed", result=result)
    except Exception as e:
        log.exception("split failed for job %s", job_id)
        traceback.print_exc()
        jobs[job_id].update(status="failed", error=str(e))


@app.get("/status/{job_id}")
async def status(job_id: str) -> dict:
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="unknown job")
    return jobs[job_id]


@app.get("/download")
async def download(path: str) -> FileResponse:
    """ワークスペース配下のファイルを attachment ヘッダ付きで返す。

    パストラバーサルを防ぐため、resolve した結果が WORKSPACE 配下にあることを確認する。
    """
    target = Path(path).resolve()
    workspace_root = WORKSPACE.resolve()
    try:
        target.relative_to(workspace_root)
    except ValueError:
        raise HTTPException(status_code=403, detail="path outside workspace")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    return FileResponse(
        target,
        filename=target.name,
        media_type="application/octet-stream",
    )


@app.post("/open_folder")
async def open_folder(path: str | None = None) -> dict:
    target = Path(path).resolve() if path else OUTPUT_DIR.resolve()
    workspace_root = WORKSPACE.resolve()
    # Confine to workspace/ to avoid arbitrary-path opens.
    try:
        target.relative_to(workspace_root)
    except ValueError:
        target = OUTPUT_DIR.resolve()
    if not target.exists():
        target = OUTPUT_DIR.resolve()
    subprocess.run(["open", str(target)], check=False)
    return {"ok": True, "opened": str(target)}


# Static UI mounted last so API routes take priority.
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
