"""Final Answer Extractor - keeps only the Orchestrator's final reply (Langflow 1.13.x).

Why it exists:
  In Langflow 1.13.x, when Agents run as tools of another Agent, the text produced by the inner
  agents (the Analysis JSON, the Response reply) is appended to the outer Agent's message, because
  the outer agent processes the nested LangChain stream events without filtering by depth.
  The user would see the internal JSON and a duplicated reply, and that polluted message would be
  stored as conversation memory.

How it fixes it:
  Chat Input -> Orchestrator -> [Final Answer Extractor] -> Chat Output
  * The Orchestrator starts its final reply with the marker "FINAL_ANSWER:".
  * This component returns only the text after the LAST marker.
  * Because the Orchestrator is no longer connected directly to Chat Output, Langflow does not store
    its raw message; only the clean Chat Output message is stored and returned by the API.
  * Traces still show every agent and tool call in full.

Fallback (marker missing): strip leading JSON objects, and if the reply label "Answer:" appears more
than once keep the last occurrence. The method used is shown in the component status.

This file is self-contained on purpose: paste it into a Langflow "Custom Component".
"""

from __future__ import annotations

import json
import re

from lfx.custom.custom_component.component import Component
from lfx.io import MessageTextInput, Output
from lfx.schema.message import Message

MARKER = "FINAL_ANSWER:"
ANSWER_LABEL = re.compile(r"(\*\*)?Answer:(\*\*)?")
EMPTY_REPLY = "Sorry, I could not produce an answer right now. Please try again in a moment."


def _strip_leading_json(text: str) -> str:
    """Remove JSON objects/arrays at the start of the text (inner-agent reports)."""
    decoder = json.JSONDecoder()
    rest = text.lstrip()
    while rest[:1] in ("{", "["):
        try:
            _, end = decoder.raw_decode(rest)
        except json.JSONDecodeError:
            break
        rest = rest[end:].lstrip()
    return rest


def extract_final_answer(text: str) -> tuple[str, str]:
    """Return (clean_reply, method)."""
    text = text or ""
    idx = text.rfind(MARKER)
    if idx != -1:
        reply = text[idx + len(MARKER):].strip()
        if reply:
            return reply, "marker"

    rest = _strip_leading_json(text)
    method = "fallback_json_stripped" if rest != text.strip() else "passthrough"
    labels = list(ANSWER_LABEL.finditer(rest))
    if len(labels) > 1:
        rest = rest[labels[-1].start():]
        method = "fallback_last_answer"
    rest = rest.strip()
    if not rest:
        return EMPTY_REPLY, "empty"
    return rest, method


class FinalAnswerExtractorComponent(Component):
    display_name = "Final Answer Extractor"
    description = "Keeps only the Orchestrator's final reply (text after FINAL_ANSWER:), dropping inner-agent output."
    icon = "filter"
    name = "FinalAnswerExtractor"

    inputs = [
        MessageTextInput(
            name="agent_output",
            display_name="Orchestrator Output",
            info="Connect the Orchestrator Agent's Response output.",
            input_types=["Message"],
            required=True,
        ),
    ]

    outputs = [
        Output(display_name="Final Answer", name="final_answer", method="build_final_answer"),
    ]

    def build_final_answer(self) -> Message:
        raw = self.agent_output
        text = raw.text if isinstance(raw, Message) else str(raw or "")
        reply, method = extract_final_answer(text)
        self.status = f"method: {method}"
        return Message(text=reply)
