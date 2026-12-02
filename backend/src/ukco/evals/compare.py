"""Compare two eval runs (the PR's base vs the PR) as one Markdown PR comment.

Reads the files `ukco eval run` writes under `evals/results/<set>/`: `summary.json` and
`companies.local.json`. Per-company scores never leave the runner: the comment shows
counts only (real companies, and a score is not a verdict).
"""

import json
from pathlib import Path
from typing import Any

MARKER = "<!-- ukco-eval-comment -->"

# Sets a PR may see. Held-out test-* sets are measured once, never on every PR.
SETS = {"dev-v1": "development", "v0": "CI gate"}


def _load(results_dir: Path, name: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]] | None:
    summary = results_dir / name / "summary.json"
    companies = results_dir / name / "companies.local.json"
    if not summary.exists() or not companies.exists():
        return None
    rows = json.loads(companies.read_text())
    return json.loads(summary.read_text()), {r["company_number"]: r for r in rows}


def _auc(summary: dict[str, Any], key: str) -> float | None:
    return summary.get(key, {}).get("auc")


def _delta(before: float | None, after: float | None, digits: int = 3) -> str:
    if before is None or after is None:
        return "-"
    d = round(after - before, digits)
    return "±0" if d == 0 else f"{d:+.{digits}f}"


def _num(value: float | None) -> str:
    return "-" if value is None else f"{value}"


def _score_changes(
    base: dict[str, dict[str, Any]], head: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    shared = sorted(base.keys() & head.keys())
    up = sum(head[c]["score"] > base[c]["score"] for c in shared)
    down = sum(head[c]["score"] < base[c]["score"] for c in shared)
    gained: dict[str, int] = {}
    lost: dict[str, int] = {}
    for c in shared:
        before, after = set(base[c]["flags"]), set(head[c]["flags"])
        for flag in after - before:
            gained[flag] = gained.get(flag, 0) + 1
        for flag in before - after:
            lost[flag] = lost.get(flag, 0) + 1
    return {"companies": len(shared), "up": up, "down": down, "gained": gained, "lost": lost}


def _flag_rows(base: dict[str, Any], head: dict[str, Any]) -> list[str]:
    rows = []
    for flag in sorted(base["per_flag"].keys() | head["per_flag"].keys()):
        b = base["per_flag"].get(flag, {"flagged": 0, "recall": None, "false_alarm_rate": None})
        h = head["per_flag"].get(flag, {"flagged": 0, "recall": None, "false_alarm_rate": None})
        if b == h:
            continue

        def pct(v: float | None) -> str:
            return "-" if v is None else f"{v:.0%}"

        rows.append(
            f"| {flag} | {b['flagged']} → {h['flagged']} | {pct(b['recall'])} → "
            f"{pct(h['recall'])} | {pct(b['false_alarm_rate'])} → {pct(h['false_alarm_rate'])} |"
        )
    return rows


def compare(base_dir: Path, head_dir: Path, *, base_label: str = "base") -> str:
    """Markdown comparing each eval set's results in `head_dir` against `base_dir`."""
    lines = [
        MARKER,
        f"### Eval: this PR vs `{base_label}`",
        "",
        "Frozen snapshots, scored offline as of the eval date; adverse = struck off or "
        "insolvent within 18 months. Held-out sets are not run on PRs.",
        "",
        "| Set | Role | Companies | AUC before | AUC after | Δ | Δ without deadline flags |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    details: list[str] = []
    for name, role in SETS.items():
        head = _load(head_dir, name)
        if head is None:
            continue
        base = _load(base_dir, name)
        h_sum, h_rows = head
        b_sum, b_rows = base if base else ({}, {})
        before, after = _auc(b_sum, "score_auc"), _auc(h_sum, "score_auc")
        no_deadlines = _delta(
            _auc(b_sum, "score_auc_without_deadline_flags"),
            _auc(h_sum, "score_auc_without_deadline_flags"),
        )
        lines.append(
            f"| {name} | {role} | {h_sum['companies']} | {_num(before)} | **{_num(after)}** | "
            f"{_delta(before, after)} | {no_deadlines} |"
        )
        if base is None:
            details += ["", f"**{name}**: no results on `{base_label}` (new set)."]
            continue
        changes = _score_changes(b_rows, h_rows)
        moved = changes["up"] + changes["down"]
        details += [
            "",
            f"**{name}**: {moved} of {changes['companies']} scores changed "
            f"({changes['up']} up, {changes['down']} down). Mean score adverse "
            f"{b_sum['mean_score']['adverse']} → {h_sum['mean_score']['adverse']}, "
            f"not adverse {b_sum['mean_score']['not_adverse']} → "
            f"{h_sum['mean_score']['not_adverse']}.",
        ]
        flag_moves = [f"`{f}` +{n}" for f, n in sorted(changes["gained"].items())] + [
            f"`{f}` -{n}" for f, n in sorted(changes["lost"].items())
        ]
        if flag_moves:
            details.append("Flags raised/cleared: " + ", ".join(flag_moves) + ".")
        rows = _flag_rows(b_sum, h_sum)
        if rows:
            details += [
                "",
                "| Flag | Flagged | Caught (of adverse) | False alarms (of the rest) |",
                "|---|---:|---:|---:|",
                *rows,
            ]
    if not details:
        details = ["", "_No eval results found._"]
    return "\n".join(lines + details) + "\n"
