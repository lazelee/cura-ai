"""Command-line demo of the pipeline (the web dashboard comes next).

    python -m cura.demo check            # prove Granite is reachable through Ollama before any demo
    python -m cura.demo run              # fresh database, import 40 mothers, play the four stories, show the queue
    python -m cura.demo queue            # the nurse's ranked queue
    python -m cura.demo inbox M011       # one mother's conversation
    python -m cura.demo reply M011 "..." # text in as a mother
    python -m cura.demo advance 24       # fast-forward the clock (hours) and run the scheduler
    python -m cura.demo summary M011     # pre-call summary
    python -m cura.demo audit M011       # audit trail
    python -m cura.demo unmatched        # texts from numbers not in the registry (never in the queue)
    python -m cura.demo text-from +14165550188 "..."   # text in from an unknown number
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from . import clock, gateway, queue, schedule, scenarios, summary, templates
from .config import ConfigError, Settings, get_settings
from .db import connect, init_db
from .triage.models import translation_label

TIER_MARK = {"red": "RED   ", "yellow": "YELLOW", "green": "GREEN "}
OFFLINE_BANNER = "OFFLINE MODE: no AI is running; do not record this."
CHECK_SENTENCE = "I have had a fever since last night and I feel shaky."  # synthetic


def check(settings: Settings) -> int:
    """Prove the local Granite setup works. Returns 0 only if every step passes."""
    from . import ollama
    from .triage.models import ClassifierOutput, SYSTEM_PROMPT, validate_output

    print(f"AI mode: {settings.ai_mode}")
    if settings.ai_mode != "ollama":
        print("No AI is configured (CURA_AI_MODE=offline uses the labelled stand-in, not Granite).")
        print("To check Granite: set CURA_AI_MODE=ollama and OLLAMA_MODEL in .env, then run this again.")
        return 1
    print(f"OLLAMA_URL: {settings.ollama_url}")
    print(f"OLLAMA_MODEL: {settings.ollama_model}")
    try:
        available = ollama.list_models(settings)
    except Exception as exc:
        print(f"FAIL: Ollama is not reachable at {settings.ollama_url} ({type(exc).__name__}). Is Ollama running?")
        return 1
    if not ollama.has_model(settings.ollama_model, available):
        print(f"FAIL: model {settings.ollama_model} is not pulled. Run: ollama pull {settings.ollama_model}")
        return 1
    print(f"Model pulled: yes ({len(available)} model(s) on this machine)")
    user = json.dumps({"question_answered": "(message sent any time)", "registered_language": "en",
                       "reply": CHECK_SENTENCE}, ensure_ascii=False)
    started = time.monotonic()
    try:
        raw = ollama.chat(settings.ollama_model, SYSTEM_PROMPT, user,
                          format=ClassifierOutput.model_json_schema(), settings=settings)
    except Exception as exc:
        print(f"FAIL: test chat call failed ({type(exc).__name__}: {exc})")
        return 1
    elapsed = time.monotonic() - started
    print(f"Test chat call on a synthetic sentence: {elapsed:.1f} s round trip")
    try:
        out = validate_output(raw, CHECK_SENTENCE)
    except Exception as exc:
        print(f"FAIL: output did not pass schema validation ({type(exc).__name__})")
        return 1
    print(f"Schema validation: passed (tier {out.tier}, needs {out.needs}, confidence {out.confidence:.2f})")
    print("CHECK PASSED")
    return 0


def _print_queue(conn) -> None:
    items = queue.ranked(conn)
    print(f"\nNurse queue ({len(items)} open), now {clock.to_local(clock.now(conn)):%a %b %d %H:%M}")
    print("-" * 78)
    for i in items:
        print(f"{TIER_MARK[i['tier']]}  {i['mother_id']}  {i['first_name']:<10} {i['language']}  {i['reason']}")
        if i["latest_reply"]:
            print(f"          her words: {i['latest_reply'][:70]}")
        for text in i.get("also_wrote", []):
            print(f"          also wrote: {text}")
        if i["translation_en"]:
            print(f"          {translation_label(i.get('model_name'))}: {i['translation_en'][:70]}")
        if i.get("model_name"):
            print(f"          model: {i['model_name']}")
        chosen = [e for e in i["evidence"] if e.startswith("Safety message chosen by")]
        for e in chosen + [e for e in i["evidence"] if e not in chosen][:4 - len(chosen)]:
            print(f"          why: {e}")
    print()


def _print_unmatched(conn) -> None:
    """Texts from numbers that are not enrolled. They never open a queue item."""
    rows = conn.execute("SELECT * FROM unmatched_messages ORDER BY id").fetchall()
    print(f"Texts from unknown numbers ({len(rows)}). Not in the nurse queue.")
    for r in rows:
        when = clock.to_local(clock.parse(r["received_at"])).strftime("%b %d %H:%M")
        print(f"{when}  {r['phone']}  rules: {r['rule_tier']}"
              + (f", {r['safety_action']}" if r["safety_action"] else "") + f"\n    they wrote: {r['body']}")
        language = gateway.unknown_reply_language(r["body"])
        for key in json.loads(r["replies"] or "[]"):
            print(f"    we replied: {templates.render(key, language)}")
        if not r["replies"]:
            print("    no reply (already replied recently, or STOP)")


def _print_inbox(conn, mother_id: str) -> None:
    rows = conn.execute("SELECT m.direction, m.body, m.created_at, m.template_key, t.final_tier, t.safety_action, "
                        "t.model_name FROM messages m LEFT JOIN triage_results t ON t.message_id = m.id "
                        "WHERE m.mother_id = ? ORDER BY m.id", (mother_id,)).fetchall()
    for r in rows:
        who = "  her  >" if r["direction"] == "in" else "  us   <"
        when = clock.to_local(clock.parse(r["created_at"])).strftime("%b %d %H:%M")
        print(f"{when} {who} " + r["body"].replace("\n", "\n" + " " * 22))
        if r["model_name"]:
            print(" " * 22 + f"[triage: {r['final_tier']}, message: {r['safety_action'] or 'none'}, "
                             f"model: {r['model_name']}]")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m cura.demo")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("run")
    sub.add_parser("queue")
    sub.add_parser("tick")
    p = sub.add_parser("inbox"); p.add_argument("mother_id")
    p = sub.add_parser("reply"); p.add_argument("mother_id"); p.add_argument("text")
    p = sub.add_parser("advance"); p.add_argument("hours", type=float)
    p = sub.add_parser("summary"); p.add_argument("mother_id")
    p = sub.add_parser("audit"); p.add_argument("mother_id")
    sub.add_parser("unmatched")
    p = sub.add_parser("text-from"); p.add_argument("phone"); p.add_argument("text")
    args = parser.parse_args(argv)

    try:
        settings = get_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    if args.cmd == "check":
        return check(settings)
    if args.cmd == "run":
        if settings.ai_mode == "offline":
            print(OFFLINE_BANNER)
        elif check(settings) != 0:
            print("Stopping: the live check failed, so the demo would not show Granite.", file=sys.stderr)
            return 1
        if settings.db_path.exists():
            settings.db_path.unlink()
    conn = connect()
    init_db(conn)

    if args.cmd == "run":
        print(f"AI mode: {settings.ai_mode} ({settings.model_name}). Templates: {templates.status()}")
        from .triage import phq
        missing = phq.load_wording().placeholders()
        if missing:
            print(f"WARNING: the mood screen still has placeholder wording for: {', '.join(missing)}. "
                  "Build it from the official wording: python scripts/build_phq_wording.py phq_official_wording.json")
        print(scenarios.setup(conn))
        scenarios.play_all(conn)
        for mid in (scenarios.LUCIA, scenarios.CAMILLE, scenarios.MEI, scenarios.SARAH):
            print(f"\n=== Conversation with {mid} ===")
            _print_inbox(conn, mid)
        _print_queue(conn)
        top = queue.ranked(conn)[:1]
        if top:
            # The template note: every fact comes from the database. A model-written note is not
            # shown in the demo until its numbers are checked against the facts.
            note = summary.precall_summary(conn, top[0]["mother_id"], actor="N-01", use_model=False)
            print(f"Pre-call summary for {top[0]['first_name']} (template from the database, not AI-written)")
            print("-" * 78)
            print(note["note"])
    elif args.cmd == "queue":
        _print_queue(conn)
    elif args.cmd == "tick":
        print(schedule.tick(conn))
    elif args.cmd == "inbox":
        _print_inbox(conn, args.mother_id)
    elif args.cmd == "reply":
        gateway.receive(conn, scenarios.phone_of(conn, args.mother_id), args.text)
        _print_inbox(conn, args.mother_id)
    elif args.cmd == "advance":
        results = schedule.advance_and_tick(conn, args.hours)
        started = sum(r["started"] for r in results)
        print(f"Clock now {clock.to_local(clock.now(conn)):%a %b %d %H:%M}; check-ins started: {started}")
    elif args.cmd == "summary":
        note = summary.precall_summary(conn, args.mother_id, actor="N-01")
        print(note["note"])
        print(f"\n(Written by: {'template from the database' if note['source'] == 'template' else note['source']})")
    elif args.cmd == "unmatched":
        _print_unmatched(conn)
    elif args.cmd == "text-from":
        gateway.receive(conn, args.phone, args.text)
        _print_unmatched(conn)
    elif args.cmd == "audit":
        for e in conn.execute("SELECT * FROM audit_log WHERE mother_id = ? ORDER BY id", (args.mother_id,)):
            print(e["ts"], e["actor"], e["action"], e["details"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
