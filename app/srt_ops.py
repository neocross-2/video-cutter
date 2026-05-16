"""SRT parsing, generation, and time adjustment after cuts."""
from __future__ import annotations


def format_srt_time(seconds: float) -> str:
    """Seconds (float) → 'HH:MM:SS,mmm'."""
    if seconds < 0:
        seconds = 0.0
    ms_total = int(round(seconds * 1000))
    hours, ms_total = divmod(ms_total, 3_600_000)
    minutes, ms_total = divmod(ms_total, 60_000)
    secs, ms = divmod(ms_total, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def parse_srt_time(s: str) -> float:
    """'HH:MM:SS,mmm' or 'HH:MM:SS.mmm' → seconds."""
    s = s.strip().replace(".", ",")
    hms, ms = s.split(",")
    h, m, sec = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000


def segments_to_srt(segments) -> str:
    """Convert faster-whisper Segment list to SRT text."""
    lines: list[str] = []
    idx = 1
    for seg in segments:
        text = (seg.text or "").strip()
        if not text:
            continue
        lines.append(str(idx))
        lines.append(f"{format_srt_time(seg.start)} --> {format_srt_time(seg.end)}")
        lines.append(text)
        lines.append("")
        idx += 1
    return "\n".join(lines)


def parse_srt(content: str) -> list[dict]:
    """Parse SRT text into blocks with numeric start/end seconds."""
    blocks: list[dict] = []
    for raw in content.strip().split("\n\n"):
        lines = [ln for ln in raw.strip().split("\n") if ln != ""]
        if len(lines) < 3:
            continue
        try:
            idx = int(lines[0])
        except ValueError:
            continue
        if " --> " not in lines[1]:
            continue
        start_str, end_str = lines[1].split(" --> ")
        blocks.append({
            "index": idx,
            "start": parse_srt_time(start_str),
            "end": parse_srt_time(end_str),
            "text": "\n".join(lines[2:]),
        })
    return blocks


def _merge_cuts(
    cuts: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    merged: list[list[float]] = []
    for s, e in sorted(cuts):
        if e <= s:
            continue
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def _cut_duration_before(t: float, merged_cuts: list[tuple[float, float]]) -> float:
    total = 0.0
    for cs, ce in merged_cuts:
        if ce <= t:
            total += ce - cs
        elif cs < t < ce:
            total += t - cs
            break
        else:
            break
    return total


def _block_inside_cut(
    start: float, end: float, merged_cuts: list[tuple[float, float]]
) -> bool:
    """True if the block overlaps any cut by >=50% of its duration."""
    duration = max(end - start, 0.001)
    for cs, ce in merged_cuts:
        overlap = max(0.0, min(end, ce) - max(start, cs))
        if overlap >= duration * 0.5:
            return True
    return False


def adjust_srt(
    blocks: list[dict], cuts_seconds: list[tuple[float, float]]
) -> str:
    """Remove blocks inside cuts, shift remaining blocks by preceding cut duration."""
    merged = _merge_cuts(cuts_seconds)

    kept: list[dict] = []
    for blk in blocks:
        if _block_inside_cut(blk["start"], blk["end"], merged):
            continue
        new_start = blk["start"] - _cut_duration_before(blk["start"], merged)
        new_end = blk["end"] - _cut_duration_before(blk["end"], merged)
        if new_end <= new_start:
            continue
        kept.append({"start": new_start, "end": new_end, "text": blk["text"]})

    out: list[str] = []
    for i, blk in enumerate(kept, 1):
        out.append(str(i))
        out.append(f"{format_srt_time(blk['start'])} --> {format_srt_time(blk['end'])}")
        out.append(blk["text"])
        out.append("")
    return "\n".join(out)
