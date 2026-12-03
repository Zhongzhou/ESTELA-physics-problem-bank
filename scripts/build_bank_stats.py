#!/usr/bin/env python3
"""Write per-course problem bank statistics into the ESTELA front page (docs/index.html).

For each course folder: how many banks the Exam Builder will offer, how many topics they
cover, and how many problems of each type they hold. A YAML file counts as a bank by the
same rules the frontend uses (frontend/bank-source.js):

  * it sits under <course>/<topic>/..., with no path part below the topic in SKIP_DIRS;
  * it parses, and its `questions` is a list (isBank);
  * its bank_info.status is not 'draft' or 'deprecated'.

A topic counts as covered when it holds at least one such bank. A question's type is the
first known type key it has, else its first key (getQtype).

The numbers go between the BANK-STATS markers in the page, so the page stays static and
the rebuild workflow refreshes them whenever banks change.

Needs PyYAML.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import re
import sys
from pathlib import Path

import yaml

# Keep these in step with frontend/bank-source.js.
SKIP_DIRS = {
    "Old", "old", "Archive", "archive", "Older versions", "Older Versions",
    "Drafts", "drafts", "Temporary", "temporary", "venv", "__pycache__",
    ".git", "Scripts", "scripts", "Figure Creation", "figure_creation",
}
SKIP_COURSES = {
    "venv", "Templates", "Bank Statistics", ".git",
    "frontend", "src-tauri", "src", "node_modules", ".github",
    "target", "dist", "build",
    # not in the frontend list, but never course folders in this repo
    "docs", "scripts", "bank-service",
}
QTYPES = [
    "numerical", "multiple_choice", "true_false", "multiple_answers",
    "essay", "categorization", "ordering", "fill_in_multiple_blanks",
    "formula", "file_upload", "hot_spot",
]
TYPE_LABELS = {
    "numerical": "Numerical",
    "multiple_choice": "Multiple Choice",
    "multiple_answers": "Multiple Answer",
    "true_false": "True / False",
    "essay": "Essay",
    "formula": "Formula",
    "categorization": "Categorization",
    "fill_in_multiple_blanks": "Fill-in-the-Blank",
    "ordering": "Ordering",
    "hot_spot": "Hot Spot",
}

BEGIN = "<!-- BANK-STATS:BEGIN -->"
END = "<!-- BANK-STATS:END -->"


def get_qtype(q) -> str:
    if isinstance(q, dict):
        for k in QTYPES:
            if k in q:
                return k
        if q:
            return str(next(iter(q)))
    return "unknown"


def load_bank(path: Path):
    """The parsed bank, or None when the frontend would not list this file."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        return None
    info = data.get("bank_info")
    status = info.get("status") if isinstance(info, dict) else None
    if status in ("draft", "deprecated"):
        return None
    return data


def course_stats(course_dir: Path) -> dict | None:
    banks = 0
    topics = set()
    types: dict[str, int] = {}
    for path in sorted(course_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".yaml", ".yml"):
            continue
        rel = path.relative_to(course_dir).parts
        if len(rel) < 2 or rel[0].startswith("."):
            continue  # YAML directly in the course folder is not in any topic
        if any(p in SKIP_DIRS for p in rel[1:]):
            continue
        data = load_bank(path)
        if data is None:
            continue
        banks += 1
        topics.add(rel[0])
        for q in data["questions"]:
            if isinstance(q, dict):
                t = get_qtype(q)
                types[t] = types.get(t, 0) + 1
    if not banks:
        return None
    return {"banks": banks, "topics": len(topics), "types": types}


def collect(repo: Path) -> dict[str, dict]:
    out = {}
    for course_dir in sorted(p for p in repo.iterdir() if p.is_dir()):
        name = course_dir.name
        if name in SKIP_COURSES or name.startswith("."):
            continue
        stats = course_stats(course_dir)
        if stats:
            out[name] = stats
    return out


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def render(stats: dict[str, dict], today: str) -> str:
    cards = []
    for course, s in stats.items():
        total = sum(s["types"].values())
        rows = "".join(
            f'<li><span>{html.escape(TYPE_LABELS.get(t, t))}</span><span>{n}</span></li>'
            for t, n in sorted(s["types"].items(), key=lambda kv: (-kv[1], kv[0]))
        )
        cards.append(
            '    <div class="stat-card">\n'
            f'      <div class="stat-course">{html.escape(course)}</div>\n'
            '      <div class="stat-nums">\n'
            f'        <div><b>{s["banks"]}</b><span>{"problem bank" if s["banks"] == 1 else "problem banks"}</span></div>\n'
            f'        <div><b>{s["topics"]}</b><span>{"topic" if s["topics"] == 1 else "topics"}</span></div>\n'
            '      </div>\n'
            '      <details class="stat-types">\n'
            f'        <summary>{plural(total, "problem")} by type</summary>\n'
            f'        <ul>{rows}</ul>\n'
            '      </details>\n'
            '    </div>'
        )
    return (
        f"{BEGIN}\n"
        '<div class="section" id="banks">\n'
        '  <div class="section-title">Problem banks</div>\n'
        '  <div class="section-sub">Banks available in the Exam Builder, by course. '
        'Draft and deprecated banks are not counted.</div>\n'
        '  <div class="stat-grid">\n'
        + "\n".join(cards) + "\n"
        "  </div>\n"
        f'  <p class="version-badge" style="margin-top:1rem">Counted {today}</p>\n'
        "</div>\n"
        f"{END}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--page", type=Path, default=None, help="default: docs/index.html")
    args = parser.parse_args()

    repo = args.repo.resolve()
    page = (args.page or repo / "docs" / "index.html").resolve()

    stats = collect(repo)
    if not stats:
        print("error: no banks found", file=sys.stderr)
        return 1
    for course, s in stats.items():
        print(f"{course}: {s['banks']} banks, {s['topics']} topics, {s['types']}", file=sys.stderr)

    src = page.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)
    if not pattern.search(src):
        print(f"error: {page} has no {BEGIN} ... {END} block", file=sys.stderr)
        return 1
    today = dt.date.today()
    block = render(stats, f"{today:%B} {today.day}, {today.year}")
    page.write_text(pattern.sub(lambda _m: block, src, count=1), encoding="utf-8")
    print(f"Updated {page}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
