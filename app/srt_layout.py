"""モード3: 字幕レイアウト調整。

入力 SRT に対して以下を実行:
- レベル1: 改行(出力時に直接適用、テキスト内に \\n を入れる)
- レベル2: 結合提案 [MERGE-START / MERGE-MID / MERGE-END] マーカー
- レベル3: クリップ分割提案 [SPLIT] マーカーをテキスト内に埋め込み

ブロック番号と時刻は一切変更しない。
結合・分割の実行は Vrew エージェントに委譲(英語指示書を別途出力)。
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

log = logging.getLogger("video-cutter.srt_layout")

_VALID_MERGE_ROLES = ("MERGE-START", "MERGE-MID", "MERGE-END")


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return match.group(0)
    return text


def process_layout(srt_content: str, config: dict) -> dict:
    """SRTのレイアウト調整を実行。

    Returns:
        {
            "srt_with_layout": str,
            "block_count": int,
            "merge_count": int,             # 結合グループ数 (= MERGE-START の数)
            "merges": [{"start_index": N, "mid_indices": [...], "end_index": M}, ...],
            "split_count": int,             # [SPLIT] を含むブロック数
            "splits": [{"index": N, "split_count": K}, ...],   # 各ブロックの [SPLIT] 出現数
        }
    """
    blocks = parse_srt_raw(srt_content)
    if not blocks:
        raise ValueError("SRT に有効なブロックが見つかりません")
    log.info("srt_layout: parsed %d blocks", len(blocks))

    # Claude には index と text だけ渡す。時刻はPython側で再構築。
    blocks_for_prompt = [
        {"index": b["index"], "text": b["text"].strip()} for b in blocks
    ]
    prompt = config["layout_prompt"].format(
        blocks=json.dumps(blocks_for_prompt, ensure_ascii=False),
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
        max_tokens=16000,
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

    layout_entries = data.get("layout", [])
    if not isinstance(layout_entries, list):
        raise ValueError("Claude応答の 'layout' が配列ではありません")

    layout_by_idx: dict[int, dict] = {}
    for entry in layout_entries:
        if not isinstance(entry, dict):
            continue
        idx = entry.get("index")
        if not isinstance(idx, int):
            continue
        text_val = entry.get("text", "")
        if not isinstance(text_val, str):
            text_val = str(text_val)
        merge_role = entry.get("merge_role")
        if merge_role not in (None, *_VALID_MERGE_ROLES):
            log.warning(
                "block %d: unknown merge_role %r, treating as null", idx, merge_role,
            )
            merge_role = None
        layout_by_idx[idx] = {"text": text_val, "merge_role": merge_role}

    missing = [b["index"] for b in blocks if b["index"] not in layout_by_idx]
    if missing:
        raise ValueError(
            f"応答に {len(missing)} ブロック分の結果が欠落 (例: {missing[:5]})。"
            " 再実行するか入力SRTを小さく分割してください。"
        )

    # SRT を再構築。マージグループ・SPLIT 統計も同時に収集。
    out_lines: list[str] = []
    merge_groups: list[dict] = []
    split_blocks: list[dict] = []
    current_merge_start: int | None = None
    current_merge_mids: list[int] = []

    for orig in blocks:
        entry = layout_by_idx[orig["index"]]
        text_out = entry["text"]
        if not text_out.strip():
            log.warning(
                "block %d: layout text is empty, keeping original",
                orig["index"],
            )
            text_out = orig["text"]
        merge_role = entry["merge_role"]

        # SPLIT 統計
        if "[SPLIT]" in text_out:
            split_blocks.append({
                "index": orig["index"],
                "split_count": text_out.count("[SPLIT]"),
            })

        # MERGE グループ追跡
        if merge_role == "MERGE-START":
            if current_merge_start is not None:
                log.warning(
                    "block %d: new MERGE-START while previous group (#%d) still open",
                    orig["index"], current_merge_start,
                )
            current_merge_start = orig["index"]
            current_merge_mids = []
        elif merge_role == "MERGE-MID":
            if current_merge_start is None:
                log.warning(
                    "block %d: MERGE-MID without START, ignoring marker",
                    orig["index"],
                )
                merge_role = None
            else:
                current_merge_mids.append(orig["index"])
        elif merge_role == "MERGE-END":
            if current_merge_start is None:
                log.warning(
                    "block %d: MERGE-END without START, ignoring marker",
                    orig["index"],
                )
                merge_role = None
            else:
                merge_groups.append({
                    "start_index": current_merge_start,
                    "mid_indices": list(current_merge_mids),
                    "end_index": orig["index"],
                })
                current_merge_start = None
                current_merge_mids = []

        # SRT に書き出し
        out_lines.append(str(orig["index"]))
        out_lines.append(orig["time_line"])
        out_lines.append(text_out)
        if merge_role:
            out_lines.append(f"[{merge_role}]")
        out_lines.append("")

    if current_merge_start is not None:
        log.warning(
            "merge group started at #%d never closed with MERGE-END",
            current_merge_start,
        )

    srt_with_layout = "\n".join(out_lines)
    log.info(
        "srt_layout: done. %d blocks, %d merge groups, %d split blocks",
        len(blocks), len(merge_groups), len(split_blocks),
    )

    return {
        "srt_with_layout": srt_with_layout,
        "block_count": len(blocks),
        "merge_count": len(merge_groups),
        "merges": merge_groups,
        "split_count": len(split_blocks),
        "splits": split_blocks,
    }


# ============================================================
# Vrewエージェント用 英語指示書 (結合 / 分割で別々のファイル)
# ============================================================

_MERGE_INSTRUCTIONS_TEMPLATE = """=== Vrew Agent Merge Instructions ===

Please process all MERGE markers in clip captions.

## Processing rules:

1. Find groups of clips marked with merge markers:
   - [MERGE-START] indicates the first clip of a merge group
   - [MERGE-MID] indicates middle clip(s) of a merge group
   - [MERGE-END] indicates the last clip of a merge group

2. For each merge group, combine the clips into ONE clip:
   - Use the start time of the [MERGE-START] clip
   - Use the end time of the [MERGE-END] clip
   - Combine all caption texts with appropriate spacing or line breaks
   - Remove ALL merge markers (MERGE-START, MERGE-MID, MERGE-END)
     from the final caption

3. Process merges in REVERSE chronological order
   (latest groups first) to prevent clip number shifts.

## Important:
Do NOT process [SPLIT] markers in this step.
[SPLIT] markers should remain unchanged for the next step.

## Verification Loop (CRITICAL)

After completing all merges:
1. Check all clip captions for remaining merge markers
2. If any [MERGE-START], [MERGE-MID], or [MERGE-END] are found,
   repeat the merging process
3. Continue until no merge markers remain

Pay special attention to:
- 3+ clip merge groups (with MERGE-MID)
- Consecutive merge groups
- Short clips that might be skipped

Expected merge groups: {merge_count}

Do not consider the task complete until ALL merge markers
have been processed and removed.
"""


def generate_merge_instructions(merge_count: int) -> str:
    """結合用の英語指示書を生成する。"""
    return _MERGE_INSTRUCTIONS_TEMPLATE.format(merge_count=merge_count)


_SPLIT_INSTRUCTIONS_TEMPLATE = """=== Vrew Agent Split Instructions ===

Please process all SPLIT markers in clip caption texts.

## Processing rules:

1. Find clips with [SPLIT] markers within their caption text.

2. For each such clip, split it into multiple clips at each
   [SPLIT] position:
   - The original clip's time range is divided proportionally
     based on character count (excluding the marker itself
     and any line-break characters)
   - Each new clip inherits its corresponding caption portion
   - Remove all [SPLIT] markers from the resulting captions

3. Process splits in REVERSE chronological order
   (latest clips first) to prevent clip number shifts.

## Example:

Original clip:
- Time: 00:00:06,010 - 00:00:13,140 (7.13 seconds)
- Caption: "今日は[SPLIT]給与だけでは人生の選択肢が増えない理由と[SPLIT]事業投資で"
- Total characters (excluding markers): 28

After split, 3 clips:
- Clip 1: "今日は" (3 chars)
  - Time: 00:00:06,010 - 00:00:06,775 (~0.76s)
- Clip 2: "給与だけでは人生の選択肢が増えない理由と" (20 chars)
  - Time: 00:00:06,775 - 00:00:11,879 (~5.10s)
- Clip 3: "事業投資で" (5 chars)
  - Time: 00:00:11,879 - 00:00:13,140 (~1.27s)

## Important:
This step assumes all [MERGE] markers have already been processed.
Run the merge step FIRST, then run this split step.

## Verification Loop (CRITICAL)

After completing all splits:
1. Check all clip captions for remaining [SPLIT] markers
2. If any are found, repeat the splitting process
3. Continue until no [SPLIT] markers remain

Pay special attention to:
- Clips with multiple [SPLIT] markers (split into 3+ parts)
- Very short resulting clips (under 1 second)

Expected clips with [SPLIT]: {split_count}

Do not consider the task complete until ALL [SPLIT] markers
have been processed and removed.
"""


def generate_split_instructions(split_count: int) -> str:
    """分割用の英語指示書を生成する。"""
    return _SPLIT_INSTRUCTIONS_TEMPLATE.format(split_count=split_count)
