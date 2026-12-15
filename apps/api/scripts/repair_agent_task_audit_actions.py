"""One-shot repair: fix misspelled agent task audit action names.

Background: `transition_task` used to derive audit actions via naive
`action + "d"`, producing `agent.task_dismissd` / `agent.task_blockd`.
`complete` / `reopen` also used bare verb forms. Canonical names are now:

  agent.task_approved | dismissed | blocked | completed | reopened

Run from apps/api (dry-run by default):

  python scripts/repair_agent_task_audit_actions.py
  python scripts/repair_agent_task_audit_actions.py --apply
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine, reset_db_state

# old → new (only known misspellings / pre-fix verb forms)
ACTION_RENAMES: dict[str, str] = {
    "agent.task_dismissd": "agent.task_dismissed",
    "agent.task_blockd": "agent.task_blocked",
    "agent.task_complete": "agent.task_completed",
    "agent.task_reopen": "agent.task_reopened",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist renames (default is dry-run).",
    )
    args = parser.parse_args(argv)

    get_settings.cache_clear()
    reset_db_state()
    engine = get_engine()

    with engine.begin() as conn:
        print("scan: audit_events agent.task_* misspellings")
        totals: dict[str, int] = {}
        for old, new in ACTION_RENAMES.items():
            n = conn.execute(
                text("SELECT COUNT(*) FROM audit_events WHERE action = :old"),
                {"old": old},
            ).scalar_one()
            totals[old] = int(n)
            print(f"  {old} → {new}: {n}")

        pending = sum(totals.values())
        if pending == 0:
            print("nothing to repair")
            return 0

        if not args.apply:
            print(f"dry-run: would update {pending} row(s); re-run with --apply")
            return 0

        updated = 0
        for old, new in ACTION_RENAMES.items():
            if totals[old] == 0:
                continue
            # Guard: do not collide with rows that already use the canonical name
            # for the same logical event — rename is 1:1 on action string only.
            result = conn.execute(
                text(
                    "UPDATE audit_events SET action = :new WHERE action = :old"
                ),
                {"old": old, "new": new},
            )
            updated += result.rowcount or 0
            print(f"  updated {old}: {result.rowcount}")

        print(f"done: updated {updated} row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
