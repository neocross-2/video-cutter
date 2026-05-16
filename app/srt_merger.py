"""モード3a: 結合判定。

入力 SRT に対して、連続する複数ブロックを意味単位に結合する候補を
[MERGE-START / MERGE-MID / MERGE-END] マーカーで提案する。

- 実際の結合実行は Vrew エージェントに委譲(英語指示書を別途出力)
- ブロック番号と時刻は一切変更しない
- 結合候補は連続したブロック番号(間が飛ぶ結合は無効)
- AIは固定ルールではなく config.yaml::merge_examples から学習する
"""
from __future__ import annotations

import json
import logging
import re
import time

import anthropic

from .srt_formatter import parse_srt_raw

log = logging.getLogger("video-cutter.srt_merger")


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return match.group(0)
    return text


def _format_examples(examples: list | None) -> str:
    """config.yaml の merge_examples (list of dict) を読みやすい文字列に変換。"""
    if not examples:
        return "(まだ実例なし — 基本方針のみで判定してください)"
    parts: list[str] = []
    for i, ex in enumerate(examples, 1):
        if not isinstance(ex, dict):
            continue
        parts.append(f"### 実例 {i}: {ex.get('description', '(説明なし)')}")
        if "before" in ex and ex["before"]:
            parts.append(f"Before:\n{str(ex['before']).rstrip()}")
        if "after" in ex and ex["after"]:
            parts.append(f"After:\n{str(ex['after']).rstrip()}")
        if "reason" in ex and ex["reason"]:
            parts.append(f"理由: {ex['reason']}")
        parts.append("")
    return "\n".join(parts).strip()


def detect_merges(srt_content: str, config: dict) -> dict:
    """SRTを分析して結合候補グループを判定。

    Returns:
        {
            "srt_with_merges": str,       # [MERGE-*] マーカー入りSRT
            "block_count": int,
            "merge_count": int,           # 結合グループ数
            "merges": [
                {"indices": [start, ..., end], "reason": str},
                ...
            ],
        }
    """
    blocks = parse_srt_raw(srt_content)
    if not blocks:
        raise ValueError("SRT に有効なブロックが見つかりません")
    log.info("srt_merger: parsed %d blocks", len(blocks))

    blocks_for_prompt = [
        {"index": b["index"], "text": b["text"].strip()} for b in blocks
    ]
    examples_str = _format_examples(config.get("merge_examples", []))
    prompt = config["merge_prompt"].format(
        blocks=json.dumps(blocks_for_prompt, ensure_ascii=False),
        merge_examples=examples_str,
    )

    model_name = config.get("claude_model", "claude-sonnet-4-5")
    client = anthropic.Anthropic()
    log.info(
        "Claude API call: model=%s, prompt_chars=%d, input_blocks=%d",
        model_name, len(prompt), len(blocks_for_prompt),
    )
    t0 = time.monotonic()
    message = client.messages.create(
        model=model_name,
        max_tokens=8000,
        messages=[{"role": "user", "content": prompt}],
    )
    log.info(
        "Claude API returned in %.1fs, input=%d tok, output=%d tok, stop=%s",
        time.monotonic() - t0,
        message.usage.input_tokens, message.usage.output_tokens,
        message.stop_reason,
    )

    if message.stop_reason == "max_tokens":
        raise ValueError(
            "Claude応答が max_tokens で切り捨てられました。"
            "ブロック数が多すぎる可能性があります。"
        )

    raw = "".join(
        b.text for b in message.content if getattr(b, "type", None) == "text"
    )
    json_text = _strip_code_fence(raw)
    try:
        data = json.loads(json_text)
    except json.JSONDecodeError as e:
        log.error("JSON parse failed. Raw response head: %s", raw[:300])
        raise ValueError(f"Claude応答のJSONパースに失敗: {e}") from e

    raw_merges = data.get("merges", []) or []
    valid_indices = {b["index"] for b in blocks}
    used_indices: set[int] = set()
    merges: list[dict] = []
    for m in raw_merges:
        if not isinstance(m, dict):
            continue
        indices = m.get("indices")
        if not isinstance(indices, list) or len(indices) < 2:
            log.warning("skip merge with bad indices: %r", m)
            continue
        # 全要素が有効なintで存在するブロック番号か確認
        if not all(isinstance(i, int) and i in valid_indices for i in indices):
            log.warning("skip merge with invalid index: %r", m)
            continue
        idxs = sorted(set(indices))
        if len(idxs) < 2:
            log.warning("skip merge after dedup, too few indices: %r", m)
            continue
        # 連続性チェック (間が飛ぶ結合は不可)
        if any(idxs[i + 1] - idxs[i] != 1 for i in range(len(idxs) - 1)):
            log.warning("skip non-consecutive merge: %r", idxs)
            continue
        # 既に他のグループで使われたブロックを含むなら無効
        if any(i in used_indices for i in idxs):
            log.warning("skip overlapping merge: %r (already used)", idxs)
            continue
        used_indices.update(idxs)
        reason = (m.get("reason") or "").strip() or "理由未指定"
        merges.append({"indices": idxs, "reason": reason})

    merges.sort(key=lambda x: x["indices"][0])
    log.info("srt_merger: %d merge groups", len(merges))

    srt_with_merges = add_merge_markers(blocks, merges)

    return {
        "srt_with_merges": srt_with_merges,
        "block_count": len(blocks),
        "merge_count": len(merges),
        "merges": merges,
    }


def add_merge_markers(blocks: list[dict], merges: list[dict]) -> str:
    """元SRTのブロック構造を完全保持したまま、結合グループの各ブロックに
    [MERGE-START] / [MERGE-MID] / [MERGE-END] のいずれかのマーカー行を追加する。
    """
    marker_by_idx: dict[int, str] = {}
    for m in merges:
        idxs = m["indices"]
        marker_by_idx[idxs[0]] = "MERGE-START"
        marker_by_idx[idxs[-1]] = "MERGE-END"
        for i in idxs[1:-1]:
            marker_by_idx[i] = "MERGE-MID"

    out_lines: list[str] = []
    for blk in blocks:
        out_lines.append(str(blk["index"]))
        out_lines.append(blk["time_line"])
        out_lines.append(blk["text"])
        if blk["index"] in marker_by_idx:
            out_lines.append(f"[{marker_by_idx[blk['index']]}]")
        out_lines.append("")
    return "\n".join(out_lines)


_MERGE_INSTRUCTIONS_TEMPLATE = """=== Vrew Agent Merge Instructions ===

This task has TWO SEQUENTIAL steps. Please complete both.

================================================================
# STEP 1: Merge clips with markers
================================================================

Find groups of clips marked with merge markers:
- [MERGE-START] indicates the first clip of a merge group
- [MERGE-MID] indicates middle clip(s) of a merge group
- [MERGE-END] indicates the last clip of a merge group

For each merge group, combine the clips into ONE clip:
- Use the start time of the [MERGE-START] clip
- Use the end time of the [MERGE-END] clip
- Combine all caption texts (preserving line breaks if any)

Process merges in REVERSE chronological order
(latest groups first) to prevent clip number shifts.

After Step 1: All merges should be executed.
The merged captions may still contain marker text - that's OK,
because Step 2 will clean them up.

================================================================
# STEP 2: Remove all merge markers from captions
================================================================

After Step 1 is complete, find and remove the following text strings
from ALL captions in the project:

- [MERGE-START]
- [MERGE-MID]
- [MERGE-END]

Just remove these specific marker strings.
Do not change any other text content.
Do not split or merge any clips in this step.

After Step 2: No marker text should remain in any caption.

================================================================
# Verification
================================================================

After completing both steps:
1. Search all captions for any remaining marker text
2. If any [MERGE-START], [MERGE-MID], or [MERGE-END] are found,
   repeat Step 2 to clean them up
3. Continue until no marker text remains

Expected number of merge groups: {merge_count}

Do not consider the task complete until:
- All merge groups have been combined
- No marker text remains in any caption
"""


def generate_merge_instructions(merge_count: int) -> str:
    """結合用 2 段階 英語指示書を生成。"""
    return _MERGE_INSTRUCTIONS_TEMPLATE.format(merge_count=merge_count)
