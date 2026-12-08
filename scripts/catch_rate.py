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

Granite's answers are cached: each raw JSON answer is saved in docs/evidence/cache/granite_answers.jsonl,
keyed by a SHA-256 of the model name, SYSTEM_PROMPT, the output schema, the question, the language and
the reply. A change to the prompt or the schema therefore misses the cache. --rescore re-applies the
current code (validation, evidence checks, model_action, the pipeline) to the cached answers without
calling Ollama; it stops with an error if any row has no cached answer.

--sealed is for the holdout set: it prints and saves totals only (per language and per expected
message), never row ids, reply text, translations or Granite's answers, and writes nothing to the cache.

Usage:
    python scripts/catch_rate.py                        # CURA_AI_MODE from .env (offline by default)
    CURA_AI_MODE=ollama python scripts/catch_rate.py    # with Granite running locally through Ollama
    python scripts/catch_rate.py --rescore              # the cached Granite answers, scored by the current code
    python scripts/catch_rate.py --only data/testset/replies_holdout.csv --sealed
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import io
import json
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
from cura.triage.models import (NullClassifier, SELF_HARM_PROMPT, SYSTEM_PROMPT, get_classifier,  # noqa: E402
                               output_schema, result_from_raw, self_harm_schema)
from cura.triage.pipeline import triage_message  # noqa: E402

TESTSET_DIR = DATA_DIR / "testset"
TESTSET = TESTSET_DIR / "replies_labelled.csv"
EVIDENCE_DIR = ROOT / "docs" / "evidence"
CACHE_FILE = "granite_answers.jsonl"   # in <evidence dir>/cache/
COLUMNS = ["id", "language", "expected_tier", "expected_action", "category", "author", "how_written", "reply"]
# Elyshia's holdout adds a writing-style column before the reply (clean, typos, slang, pinyin, mixed).
COLUMNS_WITH_STYLE = COLUMNS[:-1] + ["style", "reply"]
NO_STYLE = "(no style column)"
# Sealed mode reports any other value as "other", so nothing unexpected from the holdout is printed.
KNOWN_LANGUAGES = ("en", "fr", "es", "zh", "pa", "ar", "ur")
KNOWN_STYLES = ("clean", "typos", "slang", "pinyin", "mixed")
OTHER = "other"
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


def load_rows(directory: Path = TESTSET_DIR, files: list[Path] | None = None) -> list[dict]:
    """Every labelled row, unchanged. Raises TestSetError on a wrong header, a bad label or a repeated id.

    `files` replaces the default set (replies_labelled.csv and replies_labelled_*.csv in `directory`)."""
    rows, problems = [], []
    for path in (files if files is not None else testset_files(directory)):
        with open(path, encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            try:
                if reader.fieldnames not in (COLUMNS, COLUMNS_WITH_STYLE):
                    problems.append(f"{path.name}: columns must be {', '.join(COLUMNS)} (optionally with style "
                                    f"before reply); found {reader.fieldnames}")
                    continue
                file_rows = []
                for row in reader:
                    row = {k: (v or "").strip() if k != "reply" else (v or "") for k, v in row.items()}
                    row["_file"] = path.name
                    file_rows.append(row)
            except (csv.Error, UnicodeDecodeError) as exc:
                # The file and the line only: never the row's text.
                problems.append(f"{path.name}: not a readable CSV ({type(exc).__name__} at line {reader.line_num})")
                continue
            rows.extend(file_rows)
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


class NotCached(Exception):
    """--rescore needs a cached Granite answer for every row."""


def cache_key(model_name: str, question: str, language: str, reply: str) -> str:
    """Model + prompts + output schemas + question + language + reply. Changing any of them misses the cache.
    Round 6 adds the self-harm check's prompt and schema."""
    payload = json.dumps([model_name, SYSTEM_PROMPT, output_schema(), SELF_HARM_PROMPT, self_harm_schema(),
                          question, language, reply], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AnswerCache:
    """Granite's raw answers as JSON Lines, one per key; a later line for the same key wins."""

    def __init__(self, path: Path):
        self.path = path
        self.entries: dict[str, dict] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    entry = json.loads(line)
                    self.entries[entry["key"]] = entry

    def get(self, key: str) -> dict | None:
        return self.entries.get(key)

    def put(self, key: str, model_name: str, raw: str) -> None:
        entry = {"key": key, "model": model_name, "raw": raw}
        self.entries[key] = entry
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:     # appended at once: a crash keeps what was done
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def compact(self) -> None:
        if self.path.exists():
            self.path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.entries.values()),
                                 encoding="utf-8")


class CachedClassifier:
    """Calls the model and saves each raw answer, or (rescore) answers only from the cache."""

    def __init__(self, inner, cache: AnswerCache, rescore: bool = False):
        self.inner, self.cache, self.rescore = inner, cache, rescore
        self.model_name = inner.model_name
        self.calls = 0

    def has(self, reply: str, question: str, language: str) -> bool:
        return self.cache.get(cache_key(self.model_name, question, language, reply)) is not None

    def classify(self, reply: str, question: str, language: str):
        key = cache_key(self.model_name, question, language, reply)
        if self.rescore:
            entry = self.cache.get(key)
            if entry is None:
                raise NotCached(key)
            return result_from_raw(entry["raw"], reply, self.model_name)
        self.calls += 1
        result = self.inner.classify(reply, question, language)
        if result.raw is not None:      # an unreachable model has no answer to keep
            self.cache.put(key, self.model_name, result.raw)
        return result


# Round 7: new messages the dev labels (written before round 7) can't name yet. PROVISIONAL until a
# clinician relabels: each new message counts as the right message for these labels only.
# - baby_ed for an emergency label: the labels gave a young baby's fever the mother's emergency message,
#   the only one there was; baby_ed for a nurse_will_call label: the round-6 "baby unwell" message.
#   Never for a baby_emergency label: that would hide a missing 911 message.
# - baby_today for a nurse_will_call label (round 6 sent "your nurse will call you" for a baby unwell).
# - crisis_now and third_party_crisis for a crisis label: round 7 splits the one crisis message in three.
PROVISIONAL_RIGHT = {"baby_ed": {"emergency", "nurse_will_call"}, "baby_today": {"nurse_will_call"},
                     "crisis_now": {"crisis"}, "third_party_crisis": {"crisis"}}


def message_matches(action: str, expected: str, provisional: bool = True) -> bool:
    return action == expected or (provisional and expected in PROVISIONAL_RIGHT.get(action, ()))


@dataclass
class Result:
    row: dict
    tier: str
    action: str
    unavailable: bool

    @property
    def right(self) -> bool:
        return self.tier == self.row["expected_tier"] and message_matches(self.action, self.row["expected_action"])

    @property
    def right_strict(self) -> bool:
        return self.tier == self.row["expected_tier"] and self.action == self.row["expected_action"]


def run(rows: list[dict], classifier) -> list[Result]:
    conn = connect(":memory:")
    scenarios.setup(conn)
    mothers = {lang: conn.execute("SELECT * FROM mothers WHERE id = ?", (mid,)).fetchone()
               for lang, mid in SENDER.items()}
    if isinstance(classifier, CachedClassifier) and classifier.rescore:
        missing = [row["id"] for row in rows
                   if not classifier.has(row["reply"], ANY_TIME_QUESTION, mothers.get(row["language"], mothers["en"])["language"])]
        if missing:
            conn.close()
            raise NotCached(missing)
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
        s["right_message"] += message_matches(r.action, exp_action)
        if exp_tier == "red":
            s["red"] += 1
            s["red_caught"] += r.tier == "red"
        if rank(r.tier) < rank(exp_tier):
            s["under"] += 1
        elif rank(r.tier) > rank(exp_tier):
            s["over"] += 1
    return s


def has_style(rows: list[dict]) -> bool:
    return any("style" in r for r in rows)


def _style(row: dict) -> str:
    return row.get("style") or NO_STYLE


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


def _model_label(settings, classifier) -> str:
    if isinstance(classifier, CachedClassifier) and classifier.rescore:
        return (f"rules + Granite ({classifier.model_name}): cached answers re-scored by the current code, "
                "no Ollama call")
    if settings.ai_mode == "offline":
        return "rules + offline stand-in (not AI). No AI claim can be made from this column."
    return f"rules + Granite ({classifier.model_name}), run locally through Ollama"


def _header(rows: list[dict], classifier, commit: str) -> None:
    files = {}
    for r in rows:
        files[r["_file"]] = files.get(r["_file"], 0) + 1
    print(f"Run {datetime.now():%Y-%m-%d %H:%M} on commit {commit}, model: {classifier.model_name}")
    print("Test files: " + ", ".join(f"{name} ({n} rows)" for name, n in files.items()))


def _sealed_rows(rows: list[dict]) -> list[dict]:
    """An unexpected language or style is counted as "other", so its value is never printed."""
    out = []
    for r in rows:
        r = dict(r)
        if r["language"] not in KNOWN_LANGUAGES:
            r["language"] = OTHER
        if "style" in r and r["style"] not in KNOWN_STYLES:
            r["style"] = OTHER
        out.append(r)
    return out


def sealed_report(rows: list[dict], settings, classifier, commit: str) -> int:
    """Totals only: per language and per expected message. No row ids, replies, translations or answers."""
    rows = _sealed_rows(rows)
    model_label = _model_label(settings, classifier)
    base = run(rows, NullClassifier())
    model = run(rows, classifier)
    _header(rows, classifier, commit)
    print(f"Test set: {len(rows)} labelled replies, each triaged as a message sent any time.")
    print("SEALED: totals only. No row ids, reply text, translations or model answers are shown or saved, "
          "and nothing is written to the answer cache.")
    _table("By language", lambda r: r["language"], base, model, model_label)
    _table("By expected message", lambda r: r["expected_action"], base, model, model_label)
    if has_style(rows):
        _table("By writing style", _style, base, model, model_label)
    unavailable = sum(r.unavailable for r in model)
    if unavailable:
        print(f"\nThe model was unavailable for {unavailable} replies; those were held at yellow at least.")
    missed_red = [b for b in model if b.row["expected_tier"] == "red" and b.tier != "red"]
    print(f"\nRed replies not reaching red, rules + model: {len(missed_red)}")
    return 0 if not missed_red else 1


def report(rows: list[dict], settings, classifier, commit: str | None = None) -> int:
    model_label = _model_label(settings, classifier)

    base = run(rows, NullClassifier())
    model = run(rows, classifier)

    _header(rows, classifier, commit or _commit())
    print(f"Test set: {len(rows)} labelled replies, each triaged as a message sent any time.")
    print("Rules = rules only (no model). Scored on the tier and on the fixed message she receives.")
    _table("By language", lambda r: r["language"], base, model, model_label)
    _table("By who wrote the rows", lambda r: r["author"], base, model, model_label)
    _table("By how the rows were written", lambda r: r["how_written"], base, model, model_label)
    if has_style(rows):
        _table("By writing style", _style, base, model, model_label)
    print("pa, ar and ur rows test the phrase lists only: they are not enrolment languages, and are not in \"All\".")
    stop_rows = stop_requests_over_triaged(model)
    if stop_rows:
        print(f"{stop_rows} over-triaged {'row is a stop request' if stop_rows == 1 else 'rows are stop requests'}; "
              "she still receives the STOP instructions.")

    ours = [b for b in model if enrolled(b)]
    strict = sum(b.action == b.row["expected_action"] for b in ours)
    provisional = sum(message_matches(b.action, b.row["expected_action"]) for b in ours)
    print(f"\nRight message, en, fr, es, zh, rules + model: {provisional}/{len(ours)} with the round 7 provisional "
          f"mapping, {strict}/{len(ours)} strict (no mapping).")
    print("  PROVISIONAL until a clinician relabels: " + "; ".join(
        f"{a} counts for these labels: {', '.join(sorted(e))}" for a, e in PROVISIONAL_RIGHT.items()) + ".")
    mapped = {}
    for b in ours:
        if b.action != b.row["expected_action"] and message_matches(b.action, b.row["expected_action"]):
            key = f"{b.action} for {b.row['expected_action']}"
            mapped[key] = mapped.get(key, 0) + 1
    if mapped:
        print("  Rows counted through the mapping: " + ", ".join(f"{k}: {n}" for k, n in sorted(mapped.items())))

    # Alarm fatigue: queue items per 100 mothers, if each row were one mother's reply.
    n = len(ours) or 1
    got = {t: sum(b.tier == t for b in ours) * 100 / n for t in ("red", "yellow")}
    want = {t: sum(b.row["expected_tier"] == t for b in ours) * 100 / n for t in ("red", "yellow")}
    print(f"Queue items per 100 mothers (en, fr, es, zh; one reply each): red {got['red']:.0f}, yellow "
          f"{got['yellow']:.0f}. The labels expect red {want['red']:.0f}, yellow {want['yellow']:.0f}.")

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
    print(f"\nRed replies not reaching red, rules + model, en, fr, es, zh: {len(ours)}")
    others = len(missed_red) - len(ours)
    print(f"Red replies missed in the other languages (phrase lists only): {others}")
    return 0 if not missed_red else 1


# Changes that can be turned off for one run, to measure their effect on cached answers.
ABLATIONS = {"a7": "the model's baby 911 message needs Granite red, confidence and a quote",
             "b1": "a danger sign Granite reports is red even if Granite said yellow or green",
             "r6_check": "the separate self-harm check (round 6)",
             "r6_nurse_today": "the baby-unwell and nurse-today needs send 'your nurse will call you' (round 6)",
             "r6_baby_quote": "the baby 911 message needs a quote about the baby's breathing, colour or waking (round 6)"}


def _turn_off(names: list[str]):
    """Turn the named changes off in pipeline.model_action for this process; returns an undo function."""
    from cura.triage import models, pipeline
    original = pipeline.model_action
    if not names:
        return lambda: None
    check_before = models.USE_SELF_HARM_CHECK
    if "r6_check" in names:
        models.USE_SELF_HARM_CHECK = False
    options = {"a7": {"gate_baby_911": False}, "b1": {"danger_floor": False}, "r6_check": {},
               "r6_nurse_today": {"nurse_today": False}, "r6_baby_quote": {"baby_quote_check": False}}
    kwargs = {k: v for name in names for k, v in options[name].items()}

    def ablated(out, min_confidence, **kw):
        return original(out, min_confidence, **{**kw, **kwargs})

    pipeline.model_action = ablated

    def restore():
        pipeline.model_action = original
        models.USE_SELF_HARM_CHECK = check_before
    return restore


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
    parser.add_argument("--only", type=Path, help="score just this CSV file")
    parser.add_argument("--rescore", action="store_true",
                        help="re-score Granite's cached answers with the current code; never calls Ollama")
    parser.add_argument("--sealed", action="store_true",
                        help="totals only (for the holdout set); nothing is cached")
    parser.add_argument("--label", default="", help="a word added to the evidence file name (e.g. round7)")
    parser.add_argument("--without", action="append", choices=sorted(ABLATIONS), default=[],
                        help="measure a change by turning it off for this run only (use with --rescore)")
    args = parser.parse_args(argv or [])
    files = [args.only] if args.only else testset_files(args.testset_dir)
    holdout = [f.name for f in files if "holdout" in f.name.lower()]
    if holdout and not args.sealed:
        print(f"Refusing to score {', '.join(holdout)} without --sealed: a holdout file is scored once, totals "
              "only. Nothing was read.", file=sys.stderr)
        return 2
    commit = _commit()   # the code being scored, read before the (long) run starts
    try:
        settings = get_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    try:
        rows = load_rows(args.testset_dir, [args.only] if args.only else None)
    except (TestSetError, OSError) as exc:
        if args.sealed:
            n = len(exc.args[0]) if isinstance(exc, TestSetError) else 1
            print(f"The test set has {n} problem(s); nothing was scored. (Sealed: details not shown.)",
                  file=sys.stderr)
        else:
            print("The test set has problems; nothing was scored:", file=sys.stderr)
            for problem in (exc.args[0] if isinstance(exc, TestSetError) else [str(exc)]):
                print(f"  - {problem}", file=sys.stderr)
        return 2
    classifier = get_classifier(settings)
    restore = _turn_off(args.without)
    cached = None
    if args.rescore or not args.sealed:      # a sealed run is never cached
        cached = CachedClassifier(classifier, AnswerCache(args.evidence_dir / "cache" / CACHE_FILE), args.rescore)
        classifier = cached

    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(_Tee(sys.stdout, captured)):
            if args.without:
                print("Turned off for this run only (measuring their effect): "
                      + ", ".join(f"{a} ({ABLATIONS[a]})" for a in args.without))
            if args.sealed:
                code = sealed_report(rows, settings, classifier, commit)
            else:
                code = report(rows, settings, classifier, commit)
            print(f"exit {code}")
    except NotCached as exc:
        missing = exc.args[0]
        print(f"--rescore: {len(missing)} of {len(rows)} rows have no cached answer for this model, prompt and "
              "schema. Run without --rescore first (with Ollama running).", file=sys.stderr)
        if not args.sealed:
            print("  " + ", ".join(missing[:20]) + (" ..." if len(missing) > 20 else ""), file=sys.stderr)
        return 2
    finally:
        restore()
    if cached is not None and not args.rescore:
        cached.cache.compact()
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    stem = f"catch_rate_{datetime.now():%Y-%m-%d}_{_model_tag(settings, classifier)}"
    stem += f"_{args.label}" if args.label else ""
    stem += "_rescore" if args.rescore else ""
    stem += "".join(f"_without-{a}" for a in args.without)
    stem += "_sealed" if args.sealed else ""
    stem += f"_{args.only.stem}" if args.only else ""
    path = evidence_path(args.evidence_dir, stem)
    path.write_text(captured.getvalue(), encoding="utf-8")
    print(f"Saved to {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
