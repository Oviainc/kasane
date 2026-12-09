"""Payable records: CSV rows in, typed Payable objects out, plus the
normalisation the matching engine relies on. Pure stdlib.

Expected columns (header row required):

    buyer, vendor, doc_type, invoice_number, po_number, doc_date,
    amount, tax, status

    buyer          the firm whose payables these are (one buyer per
                   file is the normal case; rows are grouped by it)
    vendor         supplier name as it appears on the document —
                   variants are expected and are normalised, never
                   trusted as-is ("UNIBEC INC" / "Unibec inc.")
    doc_type       "invoice" or "credit_memo"
    invoice_number the document number as printed — variants are
                   expected ("INV-004521" / "4521") and normalised
    po_number      purchase-order number; may be blank
    doc_date       YYYY-MM-DD
    amount         document total; credit memos may be recorded
                   positive or negative — the sign is normalised
                   away and the doc_type carries the meaning
    tax            tax portion of the total; may be blank
    status         invoices: "paid" or "unpaid"
                   credit memos: "applied" or "unapplied"

Normalisation rules (deterministic, documented, never guessed):

  vendor — lowercased, accents stripped, punctuation removed,
      legal-form suffixes dropped (inc, ltée, ltd, corp, enr, …),
      whitespace collapsed. "Plastiques St-Laurent" and
      "Plastiques Saint-Laurent" are NOT merged: saint/st are not
      expanded, because expanding abbreviations invents identity.

  invoice number — uppercased, separators removed, leading zeros
      stripped, and a leading alphabetic prefix dropped when what
      remains is all digits ("INV-004521" -> "4521", "MP 2210" ->
      "2210"). A number whose core is alphanumeric keeps its
      letters ("2024-1187-A" -> "20241187A").

  credit note filed as an invoice — a row typed "invoice" with a
      negative amount is a credit note in every AP ledger; it is
      reclassified as a credit memo and the register says so.

No-invention rule, same discipline as the seat sentinel and the
receipt digitizer: a field the CSV leaves blank stays None / empty
on the record. Analysis never fills a gap with an assumed value —
a credit memo is flagged unapplied only when the input does not
mark it applied, never because the engine could not find its match.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REQUIRED_COLUMNS = [
    "buyer", "vendor", "doc_type", "invoice_number", "po_number",
    "doc_date", "amount", "tax", "status",
]

_LEGAL_SUFFIXES = {
    "inc", "ltee", "ltd", "limited", "corp", "corporation", "co",
    "company", "enr", "senc", "llc", "llp", "ulc", "sarl", "sa",
}


def _clean(value: str | None) -> str:
    return (value or "").strip()


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_vendor(name: str) -> str:
    """Canonical vendor key: case, accents, punctuation and legal
    suffixes removed, so the same supplier written three ways on
    three documents still matches itself."""
    text = _strip_accents(_clean(name).lower())
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    tokens = [t for t in text.split() if t]
    while tokens and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def normalize_invoice_number(number: str) -> str:
    """Canonical document-number key: separators and leading zeros
    removed; a leading letter prefix is dropped when the remainder
    is purely numeric (the classic re-entry variant)."""
    text = re.sub(r"[^A-Za-z0-9]+", "", _clean(number)).upper()
    prefix = re.match(r"^[A-Z]+", text)
    rest = text[prefix.end():] if prefix else text
    if rest.isdigit():
        return rest.lstrip("0") or "0"
    return text.lstrip("0") or text


def _money_or_none(value: str | None) -> float | None:
    raw = _clean(value).replace("$", "").replace(",", "")
    if not raw:
        return None
    try:
        return round(float(raw), 2)
    except ValueError:
        return None


def _date_or_none(value: str | None) -> date | None:
    raw = _clean(value)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


@dataclass
class Payable:
    buyer: str
    vendor: str  # as written in the input
    doc_type: str  # "invoice" or "credit_memo", after reclassification
    invoice_number: str  # as written in the input
    source_row: int  # 1-based data row in the source file
    po_number: str = ""
    doc_date: date | None = None
    amount: float | None = None  # always positive on a credit memo
    tax: float | None = None
    status: str = ""  # paid / unpaid / applied / unapplied / ""
    reclassified_credit: bool = False  # negative "invoice" -> credit

    @property
    def vendor_key(self) -> str:
        return normalize_vendor(self.vendor)

    @property
    def number_key(self) -> str:
        return normalize_invoice_number(self.invoice_number)

    @property
    def is_credit(self) -> bool:
        return self.doc_type == "credit_memo"

    @property
    def is_paid(self) -> bool:
        return self.status == "paid"

    @property
    def credit_applied(self) -> bool:
        return self.is_credit and self.status == "applied"


def payable_from_row(row: dict, source_row: int) -> Payable:
    doc_type = _clean(row.get("doc_type")).lower()
    amount = _money_or_none(row.get("amount"))
    reclassified = False
    if doc_type != "credit_memo" and amount is not None and amount < 0:
        # A negative "invoice" is a credit note filed as an invoice.
        doc_type = "credit_memo"
        reclassified = True
    if doc_type == "credit_memo" and amount is not None:
        amount = abs(amount)
    return Payable(
        buyer=_clean(row.get("buyer")),
        vendor=_clean(row.get("vendor")),
        doc_type="credit_memo" if doc_type == "credit_memo" else "invoice",
        invoice_number=_clean(row.get("invoice_number")),
        source_row=source_row,
        po_number=_clean(row.get("po_number")),
        doc_date=_date_or_none(row.get("doc_date")),
        amount=amount,
        tax=_money_or_none(row.get("tax")),
        status=_clean(row.get("status")).lower(),
        reclassified_credit=reclassified,
    )


def load_payables(path: Path) -> list[Payable]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in REQUIRED_COLUMNS
                   if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(
                f"{path.name}: missing required column(s): {', '.join(missing)}")
        return [payable_from_row(row, i + 1)
                for i, row in enumerate(reader) if any(row.values())]
