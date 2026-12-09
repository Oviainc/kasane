"""Matching engine: payable records in, duplicate and credit
findings out.

Finding types:
  exact_duplicate — same normalised vendor, same normalised
      invoice number, same amount to the cent. The classic
      re-sent PDF / re-entered bill.
  near_duplicate — the same bill in a shape exact matching cannot
      see, under one of two documented links:
        (A) same vendor + same normalised number, amount within
            AMOUNT_TOLERANCE, dates within NUMBER_DATE_WINDOW_DAYS
            (re-entered with a tax-rounding wobble), or
        (B) same vendor + same non-blank PO number, different
            numbers, amount within AMOUNT_TOLERANCE, dates within
            PO_DATE_WINDOW_DAYS (re-issued under a new number).
  unapplied_credit — a supplier credit memo the input does not
      mark applied. The credit is money the buyer already owns.

Classification inside a duplicate group (the dollar heart of the
register): the legitimate record is the first PAID copy when any
copy was paid, otherwise the earliest copy. Every other copy is
an extra, and an extra is classified by its own state:
  paid extra   -> duplicate recovered: the money already left
                  twice; the register counts it as recoverable.
  unpaid extra -> duplicate stopped: still open; if it were paid,
                  the bill would be paid twice. Counted at stake.

Dollar dedupe rule: a record is an extra in at most one finding —
exact groups are claimed first, near matching runs only on the
records exact matching left over, and rule (A) runs before rule
(B). A record can therefore never be counted twice, however many
patterns it matches. Amounts are always the record's own amount
from the input; nothing is estimated. A record whose amount the
input leaves blank is still flagged, with dollars None, and is
excluded from every dollar total.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .model import Payable

AMOUNT_TOLERANCE = 0.05  # dollars; absorbs tax-rounding re-entries
NUMBER_DATE_WINDOW_DAYS = 366  # rule (A): same number, a year apart max
PO_DATE_WINDOW_DAYS = 45  # rule (B): same PO, re-issued within weeks


@dataclass
class Finding:
    kind: str  # exact_duplicate / near_duplicate / unapplied_credit
    vendor: str  # display name, from the group's first record
    keeper: Payable | None  # the legitimate record (None for credits)
    records: list[Payable]  # every record behind the finding
    stopped: list[Payable] = field(default_factory=list)
    recovered: list[Payable] = field(default_factory=list)
    credits: list[Payable] = field(default_factory=list)
    detail: str = ""

    def dollars(self, bucket: str) -> float:
        rows = getattr(self, bucket)
        return round(sum(r.amount for r in rows if r.amount is not None), 2)

    @property
    def stopped_dollars(self) -> float:
        return self.dollars("stopped")

    @property
    def recovered_dollars(self) -> float:
        return self.dollars("recovered")

    @property
    def credit_dollars(self) -> float:
        return self.dollars("credits")

    @property
    def dollars_at_stake(self) -> float:
        return round(self.stopped_dollars + self.recovered_dollars
                     + self.credit_dollars, 2)

    def unknown_amount_records(self) -> int:
        rows = self.stopped + self.recovered + self.credits
        return sum(1 for r in rows if r.amount is None)


@dataclass
class BuyerReport:
    buyer: str
    records: list[Payable]
    findings: list[Finding] = field(default_factory=list)

    def invoices(self) -> list[Payable]:
        return [r for r in self.records if not r.is_credit]

    def credit_memos(self) -> list[Payable]:
        return [r for r in self.records if r.is_credit]

    def findings_of(self, kind: str) -> list[Finding]:
        return [f for f in self.findings if f.kind == kind]

    def _bucket(self, name: str) -> tuple[int, float]:
        count, total = 0, 0.0
        for finding in self.findings:
            rows = getattr(finding, name)
            count += len(rows)
            total += sum(r.amount for r in rows if r.amount is not None)
        return count, round(total, 2)

    def stopped(self) -> tuple[int, float]:
        return self._bucket("stopped")

    def recovered(self) -> tuple[int, float]:
        return self._bucket("recovered")

    def credits_unapplied(self) -> tuple[int, float]:
        return self._bucket("credits")

    def credits_applied(self) -> tuple[int, float]:
        rows = [r for r in self.credit_memos() if r.credit_applied]
        return len(rows), round(
            sum(r.amount for r in rows if r.amount is not None), 2)

    def dollars_at_stake(self) -> float:
        return round(self.stopped()[1] + self.recovered()[1]
                     + self.credits_unapplied()[1], 2)

    def unknown_amount_flagged(self) -> int:
        return sum(f.unknown_amount_records() for f in self.findings)


def _sorted(records: list[Payable]) -> list[Payable]:
    return sorted(records, key=lambda r: (r.doc_date or date.min,
                                          r.source_row))


def _classify_group(kind: str, records: list[Payable],
                    detail: str) -> Finding:
    """Split one duplicate group into keeper / stopped / recovered
    under the rule in the module docstring."""
    group = _sorted(records)
    paid = [r for r in group if r.is_paid]
    keeper = paid[0] if paid else group[0]
    stopped, recovered = [], []
    for record in group:
        if record is keeper:
            continue
        (recovered if record.is_paid else stopped).append(record)
    return Finding(kind=kind, vendor=keeper.vendor, keeper=keeper,
                   records=group, stopped=stopped, recovered=recovered,
                   detail=detail)


def _exact_groups(invoices: list[Payable]) -> list[list[Payable]]:
    groups: dict[tuple[str, str, float | None], list[Payable]] = {}
    for record in invoices:
        key = (record.vendor_key, record.number_key, record.amount)
        groups.setdefault(key, []).append(record)
    return [g for g in groups.values() if len(g) >= 2]


def _within(first: Payable, other: Payable, window: int) -> bool:
    if first.doc_date is None or other.doc_date is None:
        return False
    return abs((other.doc_date - first.doc_date).days) <= window


def _amount_close(first: Payable, other: Payable) -> bool:
    if first.amount is None or other.amount is None:
        return False
    return abs(other.amount - first.amount) <= AMOUNT_TOLERANCE


def _cluster(records: list[Payable], window: int) -> list[list[Payable]]:
    """Greedy clusters over date-sorted records: a record joins the
    open cluster when its amount is within tolerance of the
    cluster's first record and its date is inside the window."""
    clusters, open_cluster = [], []
    for record in _sorted(records):
        if open_cluster and _amount_close(open_cluster[0], record) \
                and _within(open_cluster[0], record, window):
            open_cluster.append(record)
        else:
            if len(open_cluster) >= 2:
                clusters.append(open_cluster)
            open_cluster = [record]
    if len(open_cluster) >= 2:
        clusters.append(open_cluster)
    return clusters


def _near_groups(invoices: list[Payable],
                 consumed: set[int]) -> list[tuple[str, list[Payable]]]:
    """Rule (A) then rule (B) over the records exact matching left
    unconsumed; each returned group consumes its records."""
    found: list[tuple[str, list[Payable]]] = []

    def available(records: list[Payable]) -> list[Payable]:
        return [r for r in records if id(r) not in consumed]

    by_number: dict[tuple[str, str], list[Payable]] = {}
    for record in available(invoices):
        by_number.setdefault((record.vendor_key, record.number_key),
                             []).append(record)
    for group in by_number.values():
        for cluster in _cluster(group, NUMBER_DATE_WINDOW_DAYS):
            found.append(("same number, amount within "
                          f"${AMOUNT_TOLERANCE:.2f}", cluster))
            consumed.update(id(r) for r in cluster)

    by_po: dict[tuple[str, str], list[Payable]] = {}
    for record in available(invoices):
        if record.po_number:
            by_po.setdefault((record.vendor_key, record.po_number),
                             []).append(record)
    for group in by_po.values():
        # Rule (B) links different numbers; a same-number pair here
        # belongs to exact matching or rule (A), never to (B).
        numbers = {r.number_key for r in group}
        if len(numbers) < 2:
            continue
        for cluster in _cluster(group, PO_DATE_WINDOW_DAYS):
            if len({r.number_key for r in cluster}) >= 2:
                found.append(("same PO, re-issued under a new number",
                              cluster))
                consumed.update(id(r) for r in cluster)
    return found


def analyze_buyer(buyer: str, records: list[Payable]) -> BuyerReport:
    report = BuyerReport(buyer=buyer, records=list(records))
    invoices = report.invoices()

    consumed: set[int] = set()
    for group in _exact_groups(invoices):
        consumed.update(id(r) for r in group)
        report.findings.append(_classify_group(
            "exact_duplicate", group,
            "same vendor, number and amount after normalisation"))

    for detail, group in _near_groups(invoices, consumed):
        report.findings.append(_classify_group(
            "near_duplicate", group, detail))

    for memo in report.credit_memos():
        if not memo.credit_applied:
            report.findings.append(Finding(
                kind="unapplied_credit", vendor=memo.vendor, keeper=None,
                records=[memo], credits=[memo],
                detail=("credit memo not marked applied in the input"
                        + ("; filed as a negative invoice and "
                           "reclassified" if memo.reclassified_credit
                           else ""))))
    return report
