"""CLI: a payables CSV in, one register + recovery pack per buyer out.

    python -m ap_sentinel payables.csv --out ./out
    python -m ap_sentinel payables.csv --out ./out --today 2026-11-30

--today fixes the date stamped on the register (default: the real
current date). Local only — nothing is sent anywhere.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .analyze import analyze_buyer
from .model import load_payables
from .report import write_outputs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ap_sentinel")
    ap.add_argument("payables_csv",
                    help="CSV of payables (see README for format)")
    ap.add_argument("--out", default="ap-sentinel-out",
                    help="output directory for registers and packs")
    ap.add_argument("--today", default=None,
                    help="register date YYYY-MM-DD (default: today)")
    args = ap.parse_args(argv)

    if args.today:
        try:
            today = date.fromisoformat(args.today)
        except ValueError:
            print(f"invalid --today date: {args.today}", file=sys.stderr)
            return 2
    else:
        today = date.today()

    try:
        records = load_payables(Path(args.payables_csv))
    except (OSError, ValueError) as exc:
        print(f"cannot read payables: {exc}", file=sys.stderr)
        return 2
    if not records:
        print("no payables in input", file=sys.stderr)
        return 2

    by_buyer: dict[str, list] = {}
    for record in records:
        by_buyer.setdefault(record.buyer, []).append(record)

    out_dir = Path(args.out)
    for buyer, buyer_records in sorted(by_buyer.items()):
        report = analyze_buyer(buyer, buyer_records)
        write_outputs(report, out_dir, today)
        stopped_count, _ = report.stopped()
        recovered_count, _ = report.recovered()
        credit_count, _ = report.credits_unapplied()
        print(f"{buyer}: {len(buyer_records)} record(s) read, "
              f"{stopped_count} duplicate(s) stopped, "
              f"{recovered_count} paid twice, "
              f"{credit_count} credit(s) unapplied, "
              f"${report.dollars_at_stake():,.2f} at stake "
              f"-> {out_dir}")
    return 0
