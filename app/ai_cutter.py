"""Claude API wrapper for deletion-candidate extraction."""
from __future__ import annotations

import json
import logging
import re
import time

import anthropic

log = logging.getLogger("video-cutter.ai_cutter")


def suggest_cuts(
    srt_content: str,
    cut_prompt_template: str,
    model: str = "claude-sonnet-4-5",
) -> list[dict]:
    """Ask Claude to return a list of cut regions in JSON form.

    Returns a list of dicts with at minimum `start_time` and `end_time`
    (SRT format 'HH:MM:SS,mmm'). `start_block`/`end_block`/`reason`
    are included when the model provides them but are not required.
    """
    client = anthropic.Anthropic()
    prompt = cut_prompt_template.format(srt=srt_content)
    log.info(
        "Claude API call: model=%s, prompt_chars=%d",
        model, len(prompt),
    )
    t0 = time.monotonic()
    message = client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )
    log.info(
        "Claude API returned in %.1fs, input=%d tok, output=%d tok",
        time.monotonic() - t0,
        message.usage.input_tokens, message.usage.output_tokens,
    )

    text = "".join(
        block.text for block in message.content if getattr(block, "type", None) == "text"
    ).strip()

    # Strip code fences if present.
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        # Fall back to first top-level JSON object.
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            text = match.group(0)

    data = json.loads(text)
    cuts = data.get("cuts", []) or []
    validated: list[dict] = []
    for c in cuts:
        if "start_time" in c and "end_time" in c:
            validated.append(c)
    return validated
