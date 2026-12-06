"""Catch-rate report on the labelled test set: rules alone vs rules + model.

Each reply goes through the real triage pipeline (triage_message) on an in-memory
database, as a message sent any time. Two things are scored:
- the tier (red, yellow, green), and
- the fixed message the mother receives (expected_action: emergency, crisis,
  baby_emergency, nurse_call, review, or none).

The test set is data/testset/replies_labelled.csv plus every replies_labelled_*.csv
next to it (Elyshia's rows arrive as replies_labelled_elyshia.csv), appended unchanged.

Results are shown by language, by who wrote the rows and by how they were written,
because rows written alongside the phrase lists flatter the rules. The headline "All"
row counts the enrolment languages only (en, fr, es, zh); pa, ar and ur rows test the
phrase lists and are counted on a separate line. The bar before any pilot is zero
missed red replies in every language.

Setups:
- "Rules only": NullClassifier (always green, confidence 1.0, no needs).
- "Rules + model": the configured model. In offline mode that is the offline
  stand-in, which is not AI, and the column says so.

Every run also writes its output to docs/evidence/catch_rate_<date>_<model>.txt (_2, _3 ... for
later runs the same day, so no earlier record is overwritten).

Usage:
    python scripts/catch_rate.py                        # CURA_AI_MODE from .env (offline by default)
    CURA_AI_MODE=ollama python scripts/catch_rate.py    # with Granite running locally through Ollama
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cura import gateway, scenarios  # noqa: E402
from cura.config import DATA_DIR, ConfigError, get_settings  # noqa: E402
from cura.conversation import ANY_TIME_QUESTION  # noqa: E402
from cura.db import connect  # noqa: E402
from cura.tiers import ACTIONS, rank  # noqa: E402
from cura.triage.models import NullClassifier, get_classifier  # noqa: E402
from cura.triage.pipeline import triage_message  # noqa: E402

TESTSET_DIR = DATA_DIR / "testset"
TESTSET = TESTSET_DIR / "replies_labelled.csv"
EVIDENCE_DIR = ROOT / "docs" / "evidence"
COLUMNS = ["id", "language", "expected_tier", "expected_action", "category", "author", "how_written", "reply"]
# The demo mother whose record each language's rows are sent from. Other scripts use the English record:
# the rules read every language at once, and the language is detected from the text.
SENDER = {"en": scenarios.SARAH, "fr": scenarios.CAMILLE, "es": scenarios.LUCIA, "zh": scenarios.MEI}
ENROLMENT = ("en", "fr", "es", "zh")
NOT_ENROLMENT = "Not enrolment languages"
NAME_WIDTH = 50


class TestSetError(ValueError):
    pass


def testset_files(directory: Path = TESTSET_DIR) -> list[Path]:
    """replies_labelled.csv first, then every replies_labelled_*.csv in name order."""
    return [directory / "replies_labelled.csv"] + sorted(directory.glob("replies_labelled_*.csv"))


def load_rows(directory: Path = TESTSET_DIR) -> list[dict]:
    """Every labelled row, unchanged. Raises TestSetError on a wrong header, a bad label or a repeated id."""
    rows, problems = [], []
    for path in testset_files(directory):
        with open(path, encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != COLUMNS:
                problems.append(f"{path.name}: columns must be {', '.join(COLUMNS)}; found {reader.fieldnames}")
                continue
            for row in reader:
                row = {k: (v or "").strip() if k != "reply" else (v or "") for k, v in row.items()}
                row["_file"] = path.name
                rows.append(row)
    seen = set()
    for r in rows:
        where = f"{r['_file']} row {r['id'] or '(no id)'}"
        if not r["id"] or r["id"] in seen:
            problems.append(f"{where}: missing or repeated id")
        seen.add(r["id"])
        if r["expected_tier"] not in ("red", "yellow", "green"):
            problems.append(f"{where}: expected_tier {r['expected_tier']!r}")
        if r["expected_action"] not in set(ACTIONS) | {"none"}:
            problems.append(f"{where}: expected_action {r['expected_action']!r}")
        if not r["reply"].strip():
            problems.append(f"{where}: empty reply")
    if problems:
        raise TestSetError(problems)
    return rows


@dataclass
class Result:
    row: dict
    tier: str
    action: str
    unavailable: bool

    @property
    def right(self) -> bool:
        return self.tier == self.row["expected_tier"] and self.action == self.row["expected_action"]


def run(rows: list[dict], classifier) -> list[Result]:
    conn = connect(":memory:")
    scenarios.setup(conn)
    mothers = {lang: conn.execute("SELECT * FROM mothers WHERE id = ?", (mid,)).fetchone()
               for lang, mid in SENDER.items()}
    results = []
    for row in rows:
        mother = mothers.get(row["language"], mothers["en"])
        message_id = gateway._store(conn, mother["id"], "in", row["reply"], mother["language"], "received")
        outcome = triage_message(conn, mother, message_id, row["reply"], ANY_TIME_QUESTION, classifier=classifier)
        unavailable = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'classifier_unavailable' "
                                   "AND ref_table = 'triage_results' AND ref_id = ?", (str(outcome.triage_id),)).fetchone()[0] > 0
        results.append(Result(row, outcome.final_tier, outcome.safety_action or "none", unavailable))
    conn.close()
    return results


def stats(results: list[Result]) -> dict:
    s = {"rows": 0, "red": 0, "red_caught": 0, "right_message": 0, "under": 0, "over": 0}
    for r in results:
        exp_tier, exp_action = r.row["expected_tier"], r.row["expected_action"]
        s["rows"] += 1
        s["right_message"] += r.action == exp_action
        if exp_tier == "red":
            s["red"] += 1
            s["red_caught"] += r.tier == "red"
        if rank(r.tier) < rank(exp_tier):
            s["under"] += 1
        elif rank(r.tier) > rank(exp_tier):
            s["over"] += 1
    return s


def enrolled(r: Result) -> bool:
    return r.row["language"] in ENROLMENT


def _line(name: str, base: list[Result], model: list[Result]) -> str:
    a, b = stats(base), stats(model)
    return (f"{name[:NAME_WIDTH]:<{NAME_WIDTH}}{a['rows']:>6}"
            f"{a['red_caught']:>5}/{a['red']:<3}{b['red_caught']:>6}/{b['red']:<3}"
            f"{a['right_message']:>5}/{a['rows']:<3}{b['right_message']:>6}/{b['rows']:<3}"
            f"{a['under']:>8}{b['under']:>9}{a['over']:>8}{b['over']:>9}")


def _table(title: str, key, base: list[Result], model: list[Result], model_label: str) -> None:
    """One line per group (enrolment-language rows), "All" for those, then the other languages apart."""
    pairs = list(zip(base, model))
    ours = [(a, b) for a, b in pairs if enrolled(a)]
    others = [(a, b) for a, b in pairs if not enrolled(a)]
    print(f"\n{title}")
    print(f"{'':<{NAME_WIDTH + 6}}{'Red caught':^19}{'Right message':^19}{'Under-triaged':^17}{'Over-triaged':^17}")
    print(f"{'':<{NAME_WIDTH}}{'Rows':>6}" + f"{'Rules':>9}{'+Model':>10}" * 2 + f"{'Rules':>8}{'+Model':>9}" * 2)
    for g in sorted({key(a.row) for a, _ in ours}):
        group = [(a, b) for a, b in ours if key(a.row) == g]
        print(_line(g, [a for a, _ in group], [b for _, b in group]))
    print(_line("All (en, fr, es, zh)", [a for a, _ in ours], [b for _, b in ours]))
    if others:
        print(_line(NOT_ENROLMENT, [a for a, _ in others], [b for _, b in others]))
        if title == "By language":
            for g in sorted({a.row["language"] for a, _ in others}):
                group = [(a, b) for a, b in others if a.row["language"] == g]
                print(_line(f"  {g} (phrase lists only)", [a for a, _ in group], [b for _, b in group]))
    print(f"+Model = {model_label}")


def stop_requests_over_triaged(model: list[Result]) -> int:
    """Over-triaged stop requests ("please stop texting me", read as yellow) that still get the STOP
    instructions, because triage found nothing beyond a reply to read (conversation._only_review)."""
    return sum(1 for r in model if enrolled(r) and rank(r.tier) > rank(r.row["expected_tier"])
               and r.tier in ("green", "yellow") and r.action in ("none", "review")
               and gateway.is_stop_request(r.row["reply"]))


def ai_added_value(base: list[Result], model: list[Result]) -> tuple[int, int, int]:
    """Enrolment-language rows: (rules alone wrong, of those right with the model, right before but wrong after)."""
    pairs = [(a, b) for a, b in zip(base, model) if enrolled(a)]
    missed = [(a, b) for a, b in pairs if not a.right]
    return len(missed), sum(b.right for _, b in missed), sum(a.right and not b.right for a, b in pairs)


def _model_tag(settings, classifier) -> str:
    if settings.ai_mode == "offline":
        return "offline-stand-in"
    name = classifier.model_name.split(":", 1)[1] if classifier.model_name.startswith("ollama:") else classifier.model_name
    return re.sub(r"[^A-Za-z0-9.]+", "-", name).strip("-")


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, timeout=5).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def report(rows: list[dict], settings, classifier) -> int:
    if settings.ai_mode == "offline":
        model_label = "rules + offline stand-in (not AI). No AI claim can be made from this column."
    else:
        model_label = f"rules + Granite ({classifier.model_name}), run locally through Ollama"

    base = run(rows, NullClassifier())
    model = run(rows, classifier)

    files = {}
    for r in rows:
        files[r["_file"]] = files.get(r["_file"], 0) + 1
    print(f"Run {datetime.now():%Y-%m-%d %H:%M} on commit {_commit()}, model: {classifier.model_name}")
    print("Test files: " + ", ".join(f"{name} ({n} rows)" for name, n in files.items()))
    print(f"Test set: {len(rows)} labelled replies, each triaged as a message sent any time.")
    print("Rules = rules only (no model). Scored on the tier and on the fixed message she receives.")
    _table("By language", lambda r: r["language"], base, model, model_label)
    _table("By who wrote the rows", lambda r: r["author"], base, model, model_label)
    _table("By how the rows were written", lambda r: r["how_written"], base, model, model_label)
    print("pa, ar and ur rows test the phrase lists only: they are not enrolment languages, and are not in \"All\".")
    stop_rows = stop_requests_over_triaged(model)
    if stop_rows:
        print(f"{stop_rows} over-triaged {'row is a stop request' if stop_rows == 1 else 'rows are stop requests'}; "
              "she still receives the STOP instructions.")

    missed, caught, worse = ai_added_value(base, model)
    who = " (offline stand-in, not AI)" if settings.ai_mode == "offline" else ""
    print(f"\nAI-added value: rows the rules miss: {missed}; caught by the model: {caught}{who}")
    print(f"  (en, fr, es, zh rows, scored on tier and message. Rows the rules got right that rules + model "
          f"got wrong: {worse})")

    unavailable = sum(r.unavailable for r in model)
    if unavailable:
        print(f"\nThe model was unavailable for {unavailable} replies; those were held at yellow at least.")

    misses = [(a, b) for a, b in zip(base, model) if not b.right]
    if misses:
        print(f"\nRows where rules + model got the tier or message wrong ({len(misses)}):")
        print(f"  {'id':<12}{'lang':<5}{'expected':<24}{'rules only':<24}{'rules + model':<24}reply")
        for a, b in misses:
            exp = f"{b.row['expected_tier']}/{b.row['expected_action']}"
            print(f"  {b.row['id']:<12}{b.row['language']:<5}{exp:<24}{a.tier + '/' + a.action:<24}"
                  f"{b.tier + '/' + b.action:<24}{b.row['reply'][:60]}")

    missed_red = [b for b in model if b.row["expected_tier"] == "red" and b.tier != "red"]
    ours = [b for b in missed_red if enrolled(b)]
    bar = "MET" if not ours else f"NOT MET ({len(ours)} red replies missed)"
    print(f"\nZero-miss bar for red, rules + model, en, fr, es, zh: {bar}")
    others = len(missed_red) - len(ours)
    print(f"Red replies missed in the other languages (phrase lists only): {others}")
    return 0 if not missed_red else 1


def evidence_path(directory: Path, stem: str) -> Path:
    """The dated file name; a later run the same day gets _2, _3 ... so no record is overwritten."""
    path, n = directory / f"{stem}.txt", 2
    while path.exists():
        path, n = directory / f"{stem}_{n}.txt", n + 1
    return path


class _Tee(io.TextIOBase):
    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for s in self.streams:
            s.write(text)
        return len(text)

    def flush(self):
        for s in self.streams:
            s.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/catch_rate.py")
    parser.add_argument("--testset-dir", type=Path, default=TESTSET_DIR)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args(argv or [])
    try:
        settings = get_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    try:
        rows = load_rows(args.testset_dir)
    except TestSetError as exc:
        print("The test set has problems; nothing was scored:", file=sys.stderr)
        for problem in exc.args[0]:
            print(f"  - {problem}", file=sys.stderr)
        return 2
    classifier = get_classifier(settings)

    captured = io.StringIO()
    with contextlib.redirect_stdout(_Tee(sys.stdout, captured)):
        code = report(rows, settings, classifier)
        print(f"exit {code}")
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    path = evidence_path(args.evidence_dir, f"catch_rate_{datetime.now():%Y-%m-%d}_{_model_tag(settings, classifier)}")
    path.write_text(captured.getvalue(), encoding="utf-8")
    print(f"Saved to {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
