from __future__ import annotations

import math
import re

from runtime import diagnostics
from runtime.actions import VERBS, Action
from runtime.effects import Effect
from runtime.progress import messages
from runtime.progress.receipts import SENTENCE_END
from runtime.session_types import Report
from runtime.wordwait.enums import Ending, Mode

from .manifest import document
from .routing import MODELS

KEYS = frozenset({"left", "right", "up", "down", "space", "return", "enter", "tab", "escape", "backspace",
                  "home", "end", "pageup", "pagedown"})
INPUTS = frozenset({"key", "key_down", "key_up", "click", "other"})
REASONS = diagnostics.REASONS | {"not_allowed", "outside", "superseded", "budget", "loop", "cancelled",
                                 "no_effect", "other"}
COMMON = {"event", "turn", "time", "monotonic_ns"}
OBSERVATIONS = {**dict.fromkeys(messages.CHANGES | {messages.COUNTER_CHANGED}, "changed"),
                messages.NO_EFFECT: "unchanged", messages.CHANGED_ELSEWHERE: "elsewhere",
                messages.REJECTED: "rejected", messages.UNKNOWN: "unknown"}
FACTS = {text.partition(SENTENCE_END)[0].rstrip("."): value for text, value in OBSERVATIONS.items()}
LINE = {"verb", "target", "target2", "start", "end", "points", "key", "times", "wait_seconds", "awaits_words"}
FIELDS = {
    "turn": {"picture_ms", "origin", "image", "crop", "bounds", "missing"},
    "view": {"view_sha256", "trail", "closer", "marked"},
    "input": {"kind", "key", "point"},
    "planned": LINE,
    "condition": {"mode", "ending", "comparison", "duration_ms"},
    "discarded": LINE | {"reason"},
    "action": LINE | {"step", "status", "duration_ms", "bounds", "model", "effect"},
    "readback": {"step", "observation"},
}
ENUMERATIONS = {
    "verb": VERBS, "kind": INPUTS, "key": KEYS | {"top", "bottom"}, "reason": REASONS,
    "status": diagnostics.STATUSES, "agent_status": diagnostics.STATUSES, "model": MODELS.values(),
    "effect": tuple(Effect), "missing": {"geometry", "no_picture", "write"},
    "observation": frozenset(FACTS.values()),
    "mode": tuple(Mode), "ending": tuple(Ending),
}
COUNTS = {"turns", "actions", "saved", "missing", "events", "dropped"}
FLAGS = {"failed", "changed", "interrupted"}
REPORT = {"agent_status", "first_action_ms", "agent_ms", "stale_dropped", "no_effect_steps", "judge_calls",
          "judge_ms", "judge_fallbacks", "judge_objections", "planner_calls", "unanswered"}


def readbacks(report: Report, steps: int) -> list[dict[str, object]]:
    """Keep final screen-change categories, excluding unsent lines and all page text."""
    dispatched = [row for row in report.actions if "verb" in row]
    if len(dispatched) != steps:
        return []

    return [{"event": "readback", "step": index, "observation": FACTS.get(row["effect"].partition(";")[0], "unknown")}
            for index, row in enumerate(dispatched, 1) if row.get("effect")]


def action_fields(action: Action) -> dict[str, object]:
    """Keep action geometry and timing without page text or typed payloads."""
    key = action.text if action.verb in ("key", "scroll") and action.text in ENUMERATIONS["key"] else None
    return {
        "verb": action.verb, "key": key, "times": action.times, "target": action.target, "target2": action.target2,
        "start": action.start, "end": action.end, "points": action.points,
        "wait_seconds": action.seconds, "awaits_words": action.awaits_words,
    }


def report_fields(report: Report | None) -> dict[str, object]:
    """Summarize local execution independently of the benchmark's verdict."""
    if report is None:
        return {}

    return {
        "agent_status": diagnostics.outcome_status(report), "first_action_ms": report.ms_to_first_action,
        "agent_ms": report.ms_total, "stale_dropped": report.stale_dropped, "no_effect_steps": report.no_effect_steps,
        "judge_calls": report.judge_calls, "judge_ms": report.judge_ms, "judge_fallbacks": report.judge_fallbacks,
        "judge_objections": report.judge_objections, "planner_calls": len(report.brain_calls),
        "unanswered": report.is_unanswered,
    }


def _numeric(value: object) -> bool:
    return (type(value) is int and abs(value) < 2**63) or (type(value) is float and math.isfinite(value))


def _coordinates(value: object, size: int) -> bool:
    return isinstance(value, list) and len(value) == size and all(_numeric(number) for number in value)


def _valid(name: str, value: object) -> bool:
    if value is None:
        return name in {"start", "end", "target", "target2", "bounds", "wait_seconds", "point", "picture_ms",
                        "key", "model", "effect", "first_action_ms", "view_sha256"}
    if name in ENUMERATIONS:
        return isinstance(value, str) and value in ENUMERATIONS[name]
    if name == "view_sha256":
        return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))
    if name in ("start", "end", "point", "crop", "bounds"):
        return _coordinates(value, 4 if name in ("crop", "bounds") else 2)
    if name == "points":
        return isinstance(value, list) and all(_coordinates(point, 2) for point in value)
    if name in ("trail", "closer", "marked", "awaits_words", "unanswered", "comparison"):
        return type(value) is bool
    if name in ("step", "target", "target2", "times", "origin"):
        return type(value) is int and value >= 0

    return _numeric(value)


def summary(raw: bytes) -> dict[str, object]:
    """Reject malformed counts or unrecognized fields before including a local summary."""
    row = document(raw)
    if not isinstance(row, dict) or set(row) not in (COUNTS | FLAGS, COUNTS | FLAGS | REPORT):
        raise ValueError("Unexpected recording summary")

    if any(type(row[key]) is not int or row[key] < 0 for key in COUNTS):
        raise ValueError("Invalid recording counters")
    if any(type(row[key]) is not bool for key in FLAGS):
        raise ValueError("Invalid recording flags")
    if any(not _valid(key, row[key]) for key in REPORT & row.keys()):
        raise ValueError("Invalid agent summary")

    return row


def _checked_event(line: bytes) -> dict[str, object]:
    event = document(line)
    if not isinstance(event, dict) or not isinstance(event.get("event"), str) or event["event"] not in FIELDS:
        raise ValueError("Unexpected trajectory event")
    expected = FIELDS[event["event"]]
    if event["event"] == "turn":
        expected = {"picture_ms", "missing"} if "missing" in event else expected - {"missing"}
    if set(event) != COMMON | expected:
        raise ValueError("Unexpected trajectory fields")
    if any(not _valid(key, event[key]) for key in expected - {"image"}):
        raise ValueError("Invalid trajectory field")
    if not _numeric(event["time"]) or type(event["turn"]) is not int or type(event["monotonic_ns"]) is not int:
        raise ValueError("Invalid trajectory clock or index")

    return event


def validate(raw: bytes, counts: dict[str, object]) -> list[str]:
    """Validate every event and return exactly the ordered screenshot references."""
    images: list[str] = []
    turns = steps = previous = checked = 0
    lines = raw.splitlines()
    for line in lines:
        event = _checked_event(line)
        if event["event"] == "turn":
            turns += 1
            if "image" in event and event["image"] != f"{turns:06d}.jpg":
                raise ValueError("Invalid screenshot reference")
            if "image" in event:
                images.append(str(event["image"]))
        elif event["event"] == "action":
            steps += 1
            if event["step"] != steps:
                raise ValueError("Out-of-order action")
        elif event["event"] == "readback":
            if not checked < event["step"] <= steps:
                raise ValueError("Invalid readback reference")
            checked = event["step"]
        if not turns or event["turn"] != turns or event["monotonic_ns"] < previous:
            raise ValueError("Out-of-order trajectory")
        previous = event["monotonic_ns"]

    expected = (len(lines), len(images), steps, turns, turns - len(images))
    if tuple(counts[key] for key in ("events", "saved", "actions", "turns", "missing")) != expected:
        raise ValueError("Evidence counts differ")

    return images
