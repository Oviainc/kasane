"""Outputs: the dated duplicate-and-credit register (Markdown +
JSON) and the recovery pack draft (Markdown, EN with an FR
section) for one buyer.

Every number in these files comes from the input CSV or from the
matching logic in analyze.py. A value the input does not contain
is rendered as "unknown" — never filled in. The dollar figures
are the buyer's own payables data (findings), never a price.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from .analyze import BuyerReport, Finding
from .model import Payable

KIND_LABELS = {
    "exact_duplicate": "Exact duplicate",
    "near_duplicate": "Near duplicate",
    "unapplied_credit": "Unapplied credit memo",
}
KIND_ORDER = ["exact_duplicate", "near_duplicate", "unapplied_credit"]


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "buyer"


def _money(value: float | None) -> str:
    return f"${value:,.2f}" if value is not None else "unknown"


def _record_dict(record: Payable) -> dict:
    return {
        "source_row": record.source_row,
        "vendor": record.vendor,
        "doc_type": record.doc_type,
        "invoice_number": record.invoice_number,
        "po_number": record.po_number,
        "doc_date": record.doc_date.isoformat() if record.doc_date else None,
        "amount": record.amount,
        "tax": record.tax,
        "status": record.status,
        "reclassified_credit": record.reclassified_credit,
    }


def _record_line(record: Payable, role: str) -> str:
    when = record.doc_date.isoformat() if record.doc_date else "no date"
    return (f"{role}: row {record.source_row} — "
            f"{record.invoice_number or 'no number'} — {when} — "
            f"{_money(record.amount)} — {record.status or 'no status'}"
            + (f" — PO {record.po_number}" if record.po_number else ""))


def register_dict(report: BuyerReport, run_date: date) -> dict:
    stopped_count, stopped_dollars = report.stopped()
    recovered_count, recovered_dollars = report.recovered()
    unapplied_count, unapplied_dollars = report.credits_unapplied()
    applied_count, applied_dollars = report.credits_applied()
    return {
        "buyer": report.buyer,
        "register_date": run_date.isoformat(),
        "records_read": len(report.records),
        "invoices_read": len(report.invoices()),
        "credit_memos_read": len(report.credit_memos()),
        "duplicates_stopped": {"records": stopped_count,
                                "dollars": stopped_dollars},
        "duplicates_recovered": {"records": recovered_count,
                                 "dollars": recovered_dollars},
        "credits_unapplied": {"records": unapplied_count,
                              "dollars": unapplied_dollars},
        "credits_applied": {"records": applied_count,
                            "dollars": applied_dollars},
        "dollars_at_stake": report.dollars_at_stake(),
        "flagged_records_unknown_amount": report.unknown_amount_flagged(),
        "findings": [
            {"kind": f.kind, "vendor": f.vendor, "detail": f.detail,
             "keeper": _record_dict(f.keeper) if f.keeper else None,
             "records": [_record_dict(r) for r in f.records],
             "stopped": [_record_dict(r) for r in f.stopped],
             "recovered": [_record_dict(r) for r in f.recovered],
             "credits": [_record_dict(r) for r in f.credits],
             "dollars_at_stake": f.dollars_at_stake}
            for f in report.findings
        ],
    }


def register_markdown(report: BuyerReport, run_date: date) -> str:
    data = register_dict(report, run_date)
    lines = [
        f"# Duplicate and credit register — {report.buyer}",
        f"Dated: {run_date.isoformat()} · Records read: "
        f"{data['records_read']} ({data['invoices_read']} invoices, "
        f"{data['credit_memos_read']} credit memos)",
        "",
        "## Summary",
        f"- Duplicates stopped (open copies that would pay a bill "
        f"twice): **{data['duplicates_stopped']['records']} record(s), "
        f"{_money(data['duplicates_stopped']['dollars'])}**",
        f"- Duplicates to recover (bills already paid twice): "
        f"**{data['duplicates_recovered']['records']} record(s), "
        f"{_money(data['duplicates_recovered']['dollars'])}**",
        f"- Credit memos never applied (money the buyer already "
        f"owns): **{data['credits_unapplied']['records']} record(s), "
        f"{_money(data['credits_unapplied']['dollars'])}**",
        f"- Credit memos applied, per the input: "
        f"{data['credits_applied']['records']} record(s), "
        f"{_money(data['credits_applied']['dollars'])}",
        f"- Total at stake: **{_money(data['dollars_at_stake'])}**",
    ]
    if data["flagged_records_unknown_amount"]:
        lines.append(
            f"- {data['flagged_records_unknown_amount']} flagged "
            f"record(s) have no amount in the input and are excluded "
            f"from the totals.")
    lines += ["", "## Findings"]
    if not report.findings:
        lines.append("- No findings: no duplicates and no unapplied "
                     "credits in this run.")
    for kind in KIND_ORDER:
        findings = report.findings_of(kind)
        if not findings:
            continue
        lines.append(f"### {KIND_LABELS[kind]}")
        for finding in findings:
            lines.append(f"- **{finding.vendor}** — {finding.detail} — "
                         f"{_money(finding.dollars_at_stake)} at stake")
            if finding.keeper is not None:
                lines.append(f"  - {_record_line(finding.keeper, 'keeper')}")
            for record in finding.stopped:
                lines.append(f"  - {_record_line(record, 'STOP (open)')}")
            for record in finding.recovered:
                lines.append(
                    f"  - {_record_line(record, 'RECOVER (paid twice)')}")
            for record in finding.credits:
                lines.append(
                    f"  - {_record_line(record, 'CREDIT UNAPPLIED')}")
    lines += ["",
              "Register rule: a record is an extra copy in at most "
              "one finding, so no dollar is counted twice. Amounts "
              "are the buyer's own payables figures as given in the "
              "input; nothing here is estimated."]
    return "\n".join(lines) + "\n"


def _vendor_actions(report: BuyerReport) -> list[tuple[str, list[Finding]]]:
    by_vendor: dict[str, list[Finding]] = {}
    for finding in report.findings:
        by_vendor.setdefault(finding.vendor, []).append(finding)
    return sorted(by_vendor.items())


def recovery_pack_markdown(report: BuyerReport, run_date: date) -> str:
    at_stake = report.dollars_at_stake()
    lines = [
        f"# Recovery pack (draft) — {report.buyer}",
        f"Dated: {run_date.isoformat()} · Internal draft for one-tap "
        f"approval · Total at stake: {_money(at_stake)}",
        "",
        "One action per vendor with findings. Tick the box to "
        "approve; payment, vendor and purchasing decisions stay "
        "with the buyer. Wording is vendor-neutral: adapt the "
        "salutation and signature to the house style before use.",
        "",
    ]
    vendors = _vendor_actions(report)
    if not vendors:
        lines.append("- No actions: no vendor was flagged in this run.")
    for vendor, findings in vendors:
        verbs = []
        if any(f.stopped for f in findings):
            verbs.append("HOLD the open duplicate copy or copies — "
                         "do not pay")
        if any(f.recovered for f in findings):
            verbs.append("REQUEST A REFUND OR CREDIT for the copy "
                         "already paid twice")
        if any(f.credits for f in findings):
            verbs.append("APPLY the unapplied credit memo or claim "
                         "it against the next payment")
        total = round(sum(f.dollars_at_stake for f in findings), 2)
        lines.append(f"- [ ] **{vendor}** — {'; '.join(verbs)} — "
                     f"{_money(total)} at stake")
        for finding in findings:
            for record in finding.stopped:
                lines.append(
                    f"  - STOP: {_record_line(record, 'open copy')}")
            for record in finding.recovered:
                lines.append(
                    f"  - RECOVER: {_record_line(record, 'paid copy')}")
            for record in finding.credits:
                lines.append(
                    f"  - APPLY: {_record_line(record, 'credit memo')}")
    lines += [
        "",
        "Suggested wording (EN): \"Our records show the item(s) "
        "listed above were processed in duplicate / a credit memo "
        "remains unapplied. Please confirm the correction — a "
        "refund, a credit applied to our next payment, or the "
        "duplicate copy withdrawn — so both ledgers agree.\"",
        "",
        "---",
        "",
        "## Section en français — brouillon interne",
        "",
        f"Registre des doublons et crédits pour {report.buyer}, en "
        f"date du {run_date.isoformat()}. Chaque fournisseur "
        f"ci-dessus fait l'objet d'une action proposée : retenir le "
        f"paiement d'une copie encore ouverte, demander le "
        f"remboursement ou le crédit d'une facture payée deux fois, "
        f"ou appliquer un avoir jamais utilisé. Total en jeu : "
        f"{_money(at_stake)}. Formulation suggérée (FR) : « Nos "
        f"registres montrent que les pièces ci-dessus ont été "
        f"traitées en double ou qu'un avoir demeure non appliqué. "
        f"Merci de confirmer la correction — remboursement, crédit "
        f"appliqué à notre prochain paiement, ou retrait de la "
        f"copie en double — afin que les deux registres "
        f"concordent. » Les décisions de paiement et d'achat "
        f"restent à l'acheteur; ce document est un brouillon "
        f"interne, rien n'a été envoyé.",
    ]
    return "\n".join(lines) + "\n"


def write_outputs(report: BuyerReport, out_dir: Path,
                  run_date: date) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(report.buyer)
    stamp = run_date.isoformat()
    paths = []
    md = out_dir / f"register-{slug}-{stamp}.md"
    md.write_text(register_markdown(report, run_date), encoding="utf-8")
    paths.append(md)
    js = out_dir / f"register-{slug}-{stamp}.json"
    js.write_text(json.dumps(register_dict(report, run_date), indent=2,
                             ensure_ascii=False), encoding="utf-8")
    paths.append(js)
    pack = out_dir / f"recovery-pack-{slug}-{stamp}.md"
    pack.write_text(recovery_pack_markdown(report, run_date),
                    encoding="utf-8")
    paths.append(pack)
    return paths
