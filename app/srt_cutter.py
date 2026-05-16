"""モード3: カット判定。

SRTを丸ごとClaudeに渡してカット候補ブロックを判定し、
- 元のSRTに [CUT] 理由 行を追加した srt_with_cuts.srt
- Vrewエージェント用の英語指示書 vrew_instructions.txt
を生成する。

ブロック番号・時刻は一切変更しない。
動画には触らない(モード1の仕事)。
"""
from __future__ import annotations

import json
import logging
import re
import time

import anthropic

# parse_srt_raw は時刻を文字列のまま保持する。
# モード2と同じパーサを再利用して動作の一貫性を保つ。
from .srt_formatter import parse_srt_raw

log = logging.getLogger("video-cutter.srt_cutter")


VREW_INSTRUCTIONS_TEMPLATE = """=== Vrew Agent Cut Instructions ===

Please delete all clips that have [CUT] marker in their captions.

## Important rules:

1. Process clips in REVERSE chronological order (latest time first).
   This prevents timestamp shifts from breaking subsequent operations.

2. For each clip with [CUT] marker in its caption:
   - Delete the entire clip (both video and audio)
   - The caption will be deleted along with it

3. After all deletions are complete:
   - Remove any remaining [CUT] marker text from captions
     (in case any clips were not deleted)
   - Renumber clips sequentially starting from 1

## Note:
The [CUT] markers are followed by reasons in Japanese
(e.g., "[CUT] 収録テイクの独白").
These reasons explain why each clip should be cut,
and should all be removed from final captions.

## Expected outcome:
- Total clips before:           {block_count}
- Total clips marked for cut:   {cut_count}
- Total clips after deletion:   {remaining}
- Video duration will be reduced accordingly.

## Cut list (for reference):
{cut_list}
"""


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return match.group(0)
    return text


def detect_cuts(srt_content: str, config: dict) -> dict:
    """SRTを分析してカット候補を判定。

    Returns:
        {
            "cuts": [{"index": int, "reason": str}, ...],
            "block_count": int,
            "input_tokens": int,
            "output_tokens": int,
        }
    """
    blocks = parse_srt_raw(srt_content)
    log.info("srt_cutter: parsed %d blocks", len(blocks))

    # Claude には index と text しか渡さない(時刻はPython側で再構築)
    blocks_for_prompt = [
        {"index": b["index"], "text": b["text"].strip()} for b in blocks
    ]
    prompt = config["cut_judgment_prompt"].format(
        blocks=json.dumps(blocks_for_prompt, ensure_ascii=False),
    )

    client = anthropic.Anthropic()
    log.info(
        "Claude API call: model=%s, prompt_chars=%d, input_blocks=%d",
        config.get("claude_model", "claude-sonnet-4-5"),
        len(prompt), len(blocks_for_prompt),
    )
    t0 = time.monotonic()
    message = client.messages.create(
        model=config.get("claude_model", "claude-sonnet-4-5"),
        max_tokens=8000,
        messages=[{"role": "user", "content": prompt}],
    )
    elapsed = time.monotonic() - t0
    log.info(
        "Claude API returned in %.1fs, input=%d tok, output=%d tok, stop=%s",
        elapsed,
        message.usage.input_tokens, message.usage.output_tokens,
        message.stop_reason,
    )

    if message.stop_reason == "max_tokens":
        raise ValueError(
            "Claude応答が max_tokens で切り捨てられました。"
            "config.yaml の入力SRTを分割するか、max_tokens を増やしてください。"
        )

    raw_text = "".join(
        b.text for b in message.content if getattr(b, "type", None) == "text"
    )
    json_text = _strip_code_fence(raw_text)
    try:
        data = json.loads(json_text)
    except json.JSONDecodeError as e:
        log.error("JSON parse failed. Raw response head: %s", raw_text[:300])
        raise ValueError(f"Claude応答がJSONとして解釈できません: {e}") from e

    raw_cuts = data.get("cuts", []) or []
    valid_indices = {b["index"] for b in blocks}
    cuts: list[dict] = []
    seen: set[int] = set()
    for c in raw_cuts:
        if not isinstance(c, dict):
            continue
        idx = c.get("index")
        if not isinstance(idx, int) or idx not in valid_indices:
            log.warning("skip cut with invalid index: %r", c)
            continue
        if idx in seen:  # 重複応答を弾く
            continue
        seen.add(idx)
        reason = (c.get("reason") or "").strip() or "理由未指定"
        cuts.append({"index": idx, "reason": reason})

    cuts.sort(key=lambda c: c["index"])
    log.info(
        "srt_cutter: %d cut candidates (%.1f%% of %d blocks)",
        len(cuts),
        100.0 * len(cuts) / len(blocks) if blocks else 0,
        len(blocks),
    )

    return {
        "cuts": cuts,
        "block_count": len(blocks),
        "input_tokens": message.usage.input_tokens,
        "output_tokens": message.usage.output_tokens,
    }


def add_cut_markers(srt_content: str, cuts: list[dict]) -> str:
    """元SRTのブロック構造を完全保持したまま、対象ブロックの末尾に
    `[CUT] 理由` 行を追加した版を返す。
    """
    blocks = parse_srt_raw(srt_content)
    cut_dict = {c["index"]: c["reason"] for c in cuts}

    out_lines: list[str] = []
    for blk in blocks:
        out_lines.append(str(blk["index"]))
        out_lines.append(blk["time_line"])
        out_lines.append(blk["text"])
        if blk["index"] in cut_dict:
            out_lines.append(f"[CUT] {cut_dict[blk['index']]}")
        out_lines.append("")  # ブロック区切りの空行
    return "\n".join(out_lines)


def generate_vrew_instructions(cuts: list[dict], block_count: int) -> str:
    """Vrewエージェント用の英語指示書を生成。"""
    cut_count = len(cuts)
    remaining = block_count - cut_count
    if cuts:
        cut_list_str = "\n".join(
            f"  - clip #{c['index']}: {c['reason']}" for c in cuts
        )
    else:
        cut_list_str = "  (none)"
    return VREW_INSTRUCTIONS_TEMPLATE.format(
        block_count=block_count,
        cut_count=cut_count,
        remaining=remaining,
        cut_list=cut_list_str,
    )


def process_cut_detection(srt_content: str, config: dict) -> dict:
    """モード3のメイン処理: AI判定 → SRT生成 → 指示書生成 をまとめる。

    Returns:
        {
            "srt_with_cuts": str,
            "vrew_instructions": str,
            "block_count": int,
            "cut_count": int,
            "cuts": list[dict],
        }
    """
    detection = detect_cuts(srt_content, config)
    cuts = detection["cuts"]
    block_count = detection["block_count"]

    srt_with_cuts = add_cut_markers(srt_content, cuts)
    instructions = generate_vrew_instructions(cuts, block_count)

    return {
        "srt_with_cuts": srt_with_cuts,
        "vrew_instructions": instructions,
        "block_count": block_count,
        "cut_count": len(cuts),
        "cuts": cuts,
    }
