"""モード2: SRT整形。

ブロック構造と時刻文字列は完全保持したまま、
Claude にテキストだけを整形させ、[CUT]マーカーを付与した
SRTを生成する。動画には一切触らない。
"""
from __future__ import annotations

import json
import logging
import re
import time

import anthropic

log = logging.getLogger("video-cutter.srt_formatter")

# 半角 ( ) も全角 ( ) も拾う。補完マーカーカウント用。
_PAREN_RE = re.compile(r"（[^（）]*）|\([^()]*\)")


def _paren_spans(text: str) -> list[str]:
    """テキスト内の ( ) / ( ) を順序保持で抽出。"""
    return _PAREN_RE.findall(text)


def _count_added_parens(original: str, formatted: str) -> int:
    """整形後に新しく出現した ( ) の個数を数える。

    v3 ではAI補完は必ず ( ) で括るので、この差分が実質の補完数。
    同一文字列の括弧は原文と相殺させる(multiset差分)。
    """
    from collections import Counter
    orig = Counter(_paren_spans(original))
    new = Counter(_paren_spans(formatted))
    diff = new - orig  # Counterは - で負の値を捨てる
    return sum(diff.values())


def parse_srt_raw(content: str) -> list[dict]:
    """SRTを生のまま(時刻は文字列のまま)ブロックに分解する。

    時刻を float に変換すると 1ms ズレる可能性があるため、
    整形モードでは time_line を文字列として保持する。

    Returns: [{"index": int, "time_line": str, "text": str}, ...]
    """
    # 改行を \n に正規化しつつ、先頭BOMを除去
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    if content.startswith("\ufeff"):
        content = content[1:]

    blocks: list[dict] = []
    for raw in content.strip().split("\n\n"):
        lines = raw.strip().split("\n")
        if len(lines) < 3:
            continue
        try:
            idx = int(lines[0].strip())
        except ValueError:
            continue
        time_line = lines[1].strip()
        if " --> " not in time_line:
            continue
        text = "\n".join(lines[2:])
        blocks.append({"index": idx, "time_line": time_line, "text": text})
    return blocks


def format_srt(srt_content: str, config: dict) -> dict:
    """SRTを整形し、整形+[CUT]マーカー付きSRTと統計情報を返す。

    Claude 応答の各ブロックは:
        {"index": int, "text": str, "cut_reason": str|null}
    旧バージョン互換で `integrated` も受け付ける。
    `merge_with` は廃止 — 受け取っても無視する。

    Returns:
        {
            "formatted_srt": str,
            "block_count": int,
            "cut_count": int,
            "cuts": [{"index": int, "reason": str}, ...],
            "completion_count": int,      # AI補完 ( ) の追加数
            "completions": [{"index": int, "added": [str, ...]}, ...],
        }
    """
    original_blocks = parse_srt_raw(srt_content)
    if not original_blocks:
        raise ValueError("SRTに有効なブロックが見つかりません")

    log.info("srt_formatter: parsed %d blocks", len(original_blocks))

    # Claude に渡すのは index と text だけ。時刻はこちらで保持する。
    input_blocks = [
        {"index": b["index"], "text": b["text"]} for b in original_blocks
    ]

    model_name = config.get("claude_model", "claude-sonnet-4-5")
    prompt = config["format_prompt"].format(
        blocks=json.dumps(input_blocks, ensure_ascii=False),
        corrections=json.dumps(
            config.get("corrections", {}) or {}, ensure_ascii=False
        ),
    )

    client = anthropic.Anthropic()
    log.info(
        "Claude API call: model=%s, prompt_chars=%d, input_blocks=%d",
        model_name, len(prompt), len(input_blocks),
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
        message.usage.input_tokens,
        message.usage.output_tokens,
        message.stop_reason,
    )

    if message.stop_reason == "max_tokens":
        raise ValueError(
            "Claude応答が max_tokens で切り捨てられました。"
            "ブロック数が多すぎる可能性があります (max_tokens を増やすか、分割が必要)。"
        )

    text = "".join(
        blk.text for blk in message.content if getattr(blk, "type", None) == "text"
    ).strip()

    # コードフェンス or 先頭のJSONオブジェクトを抽出
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            text = match.group(0)

    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Claude応答のJSONパースに失敗: {e}") from e

    formatted_entries = data.get("formatted", [])
    if not isinstance(formatted_entries, list):
        raise ValueError("Claude応答の 'formatted' が配列ではありません")

    formatted_by_idx: dict[int, dict] = {}
    for entry in formatted_entries:
        if not isinstance(entry, dict):
            continue
        idx = entry.get("index")
        if not isinstance(idx, int):
            continue
        # primary field: "text". 旧版互換で "integrated" も受け付ける。
        text_val = entry.get("text")
        if text_val is None:
            text_val = entry.get("integrated", "")
        # merge_with は廃止: 受け取っても無視する
        formatted_by_idx[idx] = {
            "text": str(text_val),
            "cut_reason": entry.get("cut_reason"),
        }

    missing = [b["index"] for b in original_blocks if b["index"] not in formatted_by_idx]
    if missing:
        raise ValueError(
            f"Claude応答に {len(missing)} ブロック分の結果が欠落 (例: {missing[:5]})。"
            " 再実行するか、入力SRTを小さく分割してください。"
        )

    # SRTを再構築: 元のブロック番号・時刻文字列をそのまま使う。
    # [MERGE→N] マーカーは廃止。整形済みテキスト + [CUT]理由 のみ出力する。
    from collections import Counter
    lines: list[str] = []
    cut_list: list[dict] = []
    completion_list: list[dict] = []
    total_completions = 0
    for orig in original_blocks:
        entry = formatted_by_idx[orig["index"]]
        text_out = entry["text"].strip()
        if not text_out:
            # 念のため、空テキストになった場合は原文を残す
            log.warning("block %d: formatted text is empty, keeping original", orig["index"])
            text_out = orig["text"].strip()

        # AI補完(新規に現れた ( ))の検出
        orig_parens = _paren_spans(orig["text"])
        new_parens = _paren_spans(text_out)
        added_counter = Counter(new_parens) - Counter(orig_parens)
        added_list: list[str] = []
        for p, count in added_counter.items():
            added_list.extend([p] * count)
        if added_list:
            total_completions += len(added_list)
            completion_list.append({"index": orig["index"], "added": added_list})

        body_lines = [text_out]

        # [CUT] マーカー
        reason = entry.get("cut_reason")
        if isinstance(reason, str) and reason.strip():
            reason_clean = reason.strip()
            body_lines.append(f"[CUT] {reason_clean}")
            cut_list.append({"index": orig["index"], "reason": reason_clean})

        lines.append(str(orig["index"]))
        lines.append(orig["time_line"])
        lines.append("\n".join(body_lines))
        lines.append("")

    formatted_srt = "\n".join(lines)

    log.info(
        "srt_formatter: done. %d blocks, %d CUT, %d ( ) completions",
        len(original_blocks), len(cut_list), total_completions,
    )

    return {
        "formatted_srt": formatted_srt,
        "block_count": len(original_blocks),
        "cut_count": len(cut_list),
        "cuts": cut_list,
        "completion_count": total_completions,
        "completions": completion_list,
    }


# ============================================================
# Vrewエージェント用 英語指示書 (モード2でも出力)
# ============================================================

_CUT_INSTRUCTIONS_TEMPLATE = """=== Vrew Agent Cut Instructions ===

Please delete all clips that have [CUT] marker in their captions.

## Important rules:

1. Process clips in REVERSE chronological order (latest time first).
   This prevents timestamp shifts from breaking subsequent operations.

2. For each clip with [CUT] marker in its caption:
   - Delete the entire clip (both video and audio)
   - The caption will be deleted along with it

3. After all deletions are complete:
   - Remove any remaining [CUT] marker text from captions
   - Renumber clips sequentially starting from 1

## Note:
The [CUT] markers are followed by reasons in Japanese
(e.g., "[CUT] 収録テイクの独白").
These reasons explain why each clip should be cut.

## Verification Loop (CRITICAL)

After completing the initial deletion pass:
1. Check all remaining captions in the project for [CUT] markers
2. If ANY clips still have [CUT] markers, repeat the deletion:
   - Process them in reverse chronological order
   - Delete each clip completely
3. Continue this verification loop until NO [CUT] markers
   remain in any caption
4. Pay special attention to:
   - Very short clips (1-3 words) that might have been skipped
   - Sequences of consecutive [CUT] clips that might have
     been partially processed
   - Clips with [CUT] reasons like "言い直し前" or "意味不明な繋ぎ"

Do not consider the task complete until the project contains
zero [CUT] markers in any caption text.

## Expected outcome:
- Total clips marked for deletion: {cut_count}
- Video duration will be reduced accordingly.
"""


def generate_cut_instructions(cut_count: int) -> str:
    """Vrewエージェント用の英語指示書を生成する。

    モード2の整形+カット判定後、削除実行をVrewエージェントに任せるための
    指示書。 cut_count をテンプレートに埋め込んで返す。
    """
    return _CUT_INSTRUCTIONS_TEMPLATE.format(cut_count=cut_count)
