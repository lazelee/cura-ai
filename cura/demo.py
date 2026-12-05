"""Command-line demo of the pipeline (the web dashboard comes next).

    python -m cura.demo run              # fresh database, import 40 mothers, play the four stories, show the queue
    python -m cura.demo queue            # the nurse's ranked queue
    python -m cura.demo inbox M011       # one mother's conversation
    python -m cura.demo reply M011 "..." # text in as a mother
    python -m cura.demo advance 24       # fast-forward the clock (hours) and run the scheduler
    python -m cura.demo summary M011     # pre-call summary
    python -m cura.demo audit M011       # audit trail
"""

from __future__ import annotations

import argparse
import json
import sys

from . import clock, gateway, queue, schedule, scenarios, summary, templates
from .config import get_settings
from .db import connect, init_db

TIER_MARK = {"red": "RED   ", "yellow": "YELLOW", "green": "GREEN "}


def _print_queue(conn) -> None:
    items = queue.ranked(conn)
    print(f"\nNurse queue ({len(items)} open), now {clock.to_local(clock.now(conn)):%a %b %d %H:%M}")
    print("-" * 78)
    for i in items:
        print(f"{TIER_MARK[i['tier']]}  {i['mother_id']}  {i['first_name']:<10} {i['language']}  {i['reason']}")
        if i["latest_reply"]:
            print(f"          her words: {i['latest_reply'][:70]}")
        if i["translation_en"]:
            print(f"          English:   {i['translation_en'][:70]}")
        for e in i["evidence"][:3]:
            print(f"          why: {e}")
    print()


def _print_inbox(conn, mother_id: str) -> None:
    rows = conn.execute("SELECT direction, body, created_at, template_key FROM messages WHERE mother_id = ? "
                        "ORDER BY id", (mother_id,)).fetchall()
    for r in rows:
        who = "  her  >" if r["direction"] == "in" else "  us   <"
        when = clock.to_local(clock.parse(r["created_at"])).strftime("%b %d %H:%M")
        print(f"{when} {who} " + r["body"].replace("\n", "\n" + " " * 22))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m cura.demo")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    sub.add_parser("queue")
    sub.add_parser("tick")
    p = sub.add_parser("inbox"); p.add_argument("mother_id")
    p = sub.add_parser("reply"); p.add_argument("mother_id"); p.add_argument("text")
    p = sub.add_parser("advance"); p.add_argument("hours", type=float)
    p = sub.add_parser("summary"); p.add_argument("mother_id")
    p = sub.add_parser("audit"); p.add_argument("mother_id")
    args = parser.parse_args(argv)

    settings = get_settings()
    if args.cmd == "run":
        if settings.db_path.exists():
            settings.db_path.unlink()
    conn = connect()
    init_db(conn)

    if args.cmd == "run":
        print(f"AI mode: {settings.ai_mode}. Templates: {templates.status()}")
        print(scenarios.setup(conn))
        scenarios.play_all(conn)
        for mid in (scenarios.HARPREET, scenarios.MARIAM, scenarios.SARAH):
            print(f"\n=== Conversation with {mid} ===")
            _print_inbox(conn, mid)
        _print_queue(conn)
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
        print(summary.precall_summary(conn, args.mother_id, actor="N-01")["note"])
    elif args.cmd == "audit":
        for e in conn.execute("SELECT * FROM audit_log WHERE mother_id = ? ORDER BY id", (args.mother_id,)):
            print(e["ts"], e["actor"], e["action"], e["details"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
