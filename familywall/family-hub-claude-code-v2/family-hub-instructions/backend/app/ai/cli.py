"""Operator commands (run inside the backend container). No AI provider is contacted.

    docker compose exec backend python -m app.ai.cli status
    docker compose exec backend python -m app.ai.cli kill-switch on|off
    docker compose exec backend python -m app.ai.cli entitle <username> [--revoke] [--daily-limit N]
"""

import argparse
import json
import sys

from sqlalchemy import select

from app.ai.gateway import set_kill_switch, usage_summary
from app.core.db import get_sessionmaker
from app.models import AIEntitlement, User


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.ai.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    ks = sub.add_parser("kill-switch")
    ks.add_argument("state", choices=["on", "off"])
    en = sub.add_parser("entitle")
    en.add_argument("username")
    en.add_argument("--revoke", action="store_true")
    en.add_argument("--daily-limit", type=int)
    args = p.parse_args(argv)

    with get_sessionmaker()() as db, db.begin():
        if args.cmd == "status":
            print(json.dumps(usage_summary(db), ensure_ascii=False, indent=2, default=str))
        elif args.cmd == "kill-switch":
            set_kill_switch(db, args.state == "on")
            print(f"ai_kill_switch = {args.state}")
        elif args.cmd == "entitle":
            user = db.scalar(select(User).where(User.username == args.username.lower()))
            if user is None:
                print("no such user", file=sys.stderr)
                return 1
            ent = db.get(AIEntitlement, user.id) or AIEntitlement(user_id=user.id)
            ent.enabled = not args.revoke
            ent.daily_limit = args.daily_limit
            db.add(ent)
            print(f"{user.username}: AI {'revoked' if args.revoke else 'granted'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
