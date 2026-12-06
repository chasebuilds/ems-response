"""Data-quality rules ER001 and up, checked on every incidents row."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str
    title: str


_ALL = (
    Rule("ER001", "error", "Duplicate incident id"),
    Rule("ER002", "error", "Call-taking timestamps out of order"),
    Rule("ER003", "error", "Missing on-scene time"),
    Rule("ER004", "error", "Negative unit interval"),
    Rule("ER005", "warning", "Midnight crossing corrected"),
    Rule("ER006", "error", "Implausible travel time"),
    Rule("ER007", "error", "Unknown unit"),
    Rule("ER008", "error", "Unknown zone"),
    Rule("ER009", "error", "Missing required timestamp"),
    Rule("ER010", "error", "Unreadable value"),
    Rule("ER011", "warning", "Cancelled without a reason"),
)
RULES: dict[str, Rule] = {r.id: r for r in _ALL}

# Warnings keep the row in the analysis. Every error takes the row out, and takes its whole
# incident out of the response-time statistics, because the first unit on scene is unknown.
NON_BLOCKING = frozenset(r.id for r in _ALL if r.severity == "warning")
