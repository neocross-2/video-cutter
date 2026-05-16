"""モード3b: 改行・分割判定。

入力 SRT に対して:
- 改行 (\\n) を出力時に直接適用
- クリップ分割候補 [SPLIT] をテキスト内に埋め込み

位置は AI が character index (0-indexed) で指定する。
position N は「先頭から N 文字目の **後** に挿入」を意味する。

- 改行は出力 SRT に直接 \\n が入る
- 分割は [SPLIT] マーカーを入れるのみ(実行は Vrew エージェント)
- ブロック番号と時刻は変更しない
- AIは固定ルールではなく config.yaml::split_examples から学習する
"""
from __future__ import annotations

import json
import logging
import re
import time

import anthropic

from .srt_formatter import parse_srt_raw

log = logging.getLogger("video-cutter.srt_splitter")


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


def apply_layout_to_text(
    text: str,
    newlines_at: list[int],
    splits_at: list[int],
) -> tuple[str, int, int]:
    """位置指定の改行と [SPLIT] マーカーを元テキストに適用する。

    位置は 0-indexed character offset。position N は text[:N] と text[N:] の境界。
    例:
        text = "abcde", newlines_at=[2] → "ab\\ncde"
        text = "abcde", splits_at=[2]   → "ab[SPLIT]cde"

    無効な位置(0 / 文字数 / 範囲外 / 重複)は捨てる。
    同じ位置に newline と split が両方ある場合は SPLIT を優先する。

    Returns: (new_text, applied_newline_count, applied_split_count)
    """
    n = len(text)
    # 0 や n は無意味 (端での挿入は意味がない)
    nls = sorted({p for p in newlines_at if isinstance(p, int) and 0 < p < n})
    sps = sorted({p for p in splits_at if isinstance(p, int) and 0 < p < n})

    # 同じ位置の重複は SPLIT を優先 (newline を捨てる)
    sp_set = set(sps)
    nls = [p for p in nls if p not in sp_set]

    # (位置, マーカー) を集めて、位置の **降順** で挿入することで index ズレを防ぐ
    markers: list[tuple[int, str]] = (
        [(p, "\n") for p in nls] + [(p, "[SPLIT]") for p in sps]
    )
    markers.sort(key=lambda x: x[0], reverse=True)

    new_text = text
    for pos, marker in markers:
        new_text = new_text[:pos] + marker + new_text[pos:]

    return new_text, len(nls), len(sps)


def detect_splits(srt_content: str, config: dict) -> dict:
    """SRTを分析して改行・分割候補を判定。

    Returns:
        {
            "srt_with_layout": str,    # 改行 + [SPLIT] 適用済みSRT
            "block_count": int,
            "split_count": int,         # [SPLIT] が入ったブロック数
            "splits": [{"index": N, "split_count": K}, ...],
            "newline_count": int,       # 適用された改行の総数
            "newlines": [{"index": N, "newline_count": K}, ...],
        }
    """
    blocks = parse_srt_raw(srt_content)
    if not blocks:
        raise ValueError("SRT に有効なブロックが見つかりません")
    log.info("srt_splitter: parsed %d blocks", len(blocks))

    blocks_for_prompt = [
        {"index": b["index"], "text": b["text"]} for b in blocks
    ]
    examples_str = _format_examples(config.get("split_examples", []))
    prompt = config["split_prompt"].format(
        blocks=json.dumps(blocks_for_prompt, ensure_ascii=False),
        split_examples=examples_str,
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

    raw_layouts = data.get("layouts", []) or []
    valid_indices = {b["index"] for b in blocks}
    layout_by_idx: dict[int, dict] = {}
    for entry in raw_layouts:
        if not isinstance(entry, dict):
            continue
        idx = entry.get("index")
        if not isinstance(idx, int) or idx not in valid_indices:
            log.warning("skip layout with invalid index: %r", entry)
            continue
        nl = entry.get("newlines_at") or []
        sp = entry.get("splits_at") or []
        if not isinstance(nl, list):
            nl = []
        if not isinstance(sp, list):
            sp = []
        nl = [p for p in nl if isinstance(p, int) and p > 0]
        sp = [p for p in sp if isinstance(p, int) and p > 0]
        if not nl and not sp:
            continue
        layout_by_idx[idx] = {"newlines_at": nl, "splits_at": sp}

    out_lines: list[str] = []
    split_blocks: list[dict] = []
    newline_blocks: list[dict] = []
    total_splits = 0
    total_newlines = 0

    for blk in blocks:
        text = blk["text"]
        layout = layout_by_idx.get(blk["index"])
        if layout:
            new_text, applied_nl, applied_sp = apply_layout_to_text(
                text, layout["newlines_at"], layout["splits_at"]
            )
            if applied_sp > 0:
                split_blocks.append(
                    {"index": blk["index"], "split_count": applied_sp}
                )
                total_splits += applied_sp
            if applied_nl > 0:
                newline_blocks.append(
                    {"index": blk["index"], "newline_count": applied_nl}
                )
                total_newlines += applied_nl
        else:
            new_text = text

        out_lines.append(str(blk["index"]))
        out_lines.append(blk["time_line"])
        out_lines.append(new_text)
        out_lines.append("")

    srt_with_layout = "\n".join(out_lines)
    log.info(
        "srt_splitter: done. %d blocks, %d newlines applied, %d split markers in %d blocks",
        len(blocks), total_newlines, total_splits, len(split_blocks),
    )

    return {
        "srt_with_layout": srt_with_layout,
        "block_count": len(blocks),
        "split_count": len(split_blocks),
        "splits": split_blocks,
        "newline_count": total_newlines,
        "newlines": newline_blocks,
    }


_SPLIT_INSTRUCTIONS_TEMPLATE = """=== Vrew Agent Split Instructions ===

This task has TWO SEQUENTIAL steps. Please complete both.

================================================================
# STEP 1: Split clips at [SPLIT] markers
================================================================

Find clips with [SPLIT] markers within their caption text.

For each such clip, split it into multiple clips at each
[SPLIT] position:
- The original clip's time range is divided proportionally
  based on character count
- Each new clip inherits its corresponding caption portion

Process splits in REVERSE chronological order
(latest clips first) to prevent clip number shifts.

After Step 1: All splits should be executed.
The resulting captions may still contain [SPLIT] text - that's OK,
because Step 2 will clean them up.

================================================================
# STEP 2: Remove all [SPLIT] markers from captions
================================================================

After Step 1 is complete, find and remove the text string [SPLIT]
from ALL captions in the project.

Just remove [SPLIT].
Do not change any other text content.
Do not split or merge any clips in this step.

================================================================
# Verification
================================================================

After completing both steps:
1. Search all captions for any remaining [SPLIT] text
2. If any are found, repeat Step 2 to clean them up
3. Continue until no [SPLIT] text remains

Expected number of clips with splits: {split_count}

Do not consider the task complete until:
- All splits have been executed
- No [SPLIT] text remains in any caption
"""


def generate_split_instructions(split_count: int) -> str:
    """分割用 2 段階 英語指示書を生成。"""
    return _SPLIT_INSTRUCTIONS_TEMPLATE.format(split_count=split_count)
