import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ap_sentinel.analyze import analyze_buyer
from ap_sentinel.model import (Payable, load_payables,
                               normalize_invoice_number, normalize_vendor)
from ap_sentinel.report import register_dict

TODAY = date(2026, 11, 30)
SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "payables-sample.csv"

_row = [0]


def rec(**overrides) -> Payable:
    _row[0] += 1
    base = dict(buyer="Buyer", vendor="Unibec", doc_type="invoice",
                invoice_number="100", source_row=_row[0], po_number="",
                doc_date=date(2026, 1, 10), amount=100.00, tax=13.00,
                status="unpaid")
    base.update(overrides)
    return Payable(**base)


def kinds(report):
    return sorted(f.kind for f in report.findings)


# --- normalisation ----------------------------------------------------------

def test_vendor_normalisation_collapses_variants():
    assert normalize_vendor("UNIBEC INC") == "unibec"
    assert normalize_vendor("Unibec inc.") == "unibec"
    assert normalize_vendor("MétalPro ltée") == "metalpro"
    assert normalize_vendor("METALPRO") == "metalpro"
    # abbreviations are NOT expanded: no invented identity
    assert normalize_vendor("Plastiques St-Laurent") != \
        normalize_vendor("Plastiques Saint-Laurent")


def test_invoice_number_normalisation_collapses_variants():
    assert normalize_invoice_number("INV-004521") == "4521"
    assert normalize_invoice_number("004521") == "4521"
    assert normalize_invoice_number("4521") == "4521"
    assert normalize_invoice_number("MP 2210") == "2210"
    assert normalize_invoice_number("002210") == "2210"
    # alphanumeric cores keep their letters
    assert normalize_invoice_number("2024-1187-A") == "20241187A"


# --- exact duplicates ---------------------------------------------------------

def test_exact_duplicate_both_unpaid_is_stopped():
    rows = [rec(), rec(source_row=99)]
    report = analyze_buyer("Buyer", rows)
    assert kinds(report) == ["exact_duplicate"]
    assert report.stopped() == (1, 100.00)
    assert report.recovered() == (0, 0.0)


def test_exact_duplicate_via_number_and_vendor_variants():
    rows = [rec(vendor="Unibec inc.", invoice_number="INV-004521",
                amount=250.00),
            rec(vendor="UNIBEC", invoice_number="4521", amount=250.00)]
    report = analyze_buyer("Buyer", rows)
    assert kinds(report) == ["exact_duplicate"]
    assert report.stopped() == (1, 250.00)


def test_same_number_different_amount_is_not_exact():
    rows = [rec(amount=100.00, doc_date=date(2026, 1, 10)),
            rec(amount=140.00, doc_date=date(2026, 6, 10))]
    report = analyze_buyer("Buyer", rows)
    assert report.findings == []  # amount gap is far beyond the tolerance


# --- paid twice -----------------------------------------------------------------

def test_paid_twice_is_recovered_not_stopped():
    rows = [rec(status="paid"), rec(status="paid")]
    report = analyze_buyer("Buyer", rows)
    assert report.recovered() == (1, 100.00)
    assert report.stopped() == (0, 0.0)


def test_one_paid_one_unpaid_stops_the_open_copy():
    rows = [rec(status="paid"), rec(status="unpaid")]
    report = analyze_buyer("Buyer", rows)
    assert report.stopped() == (1, 100.00)
    assert report.recovered() == (0, 0.0)


def test_paid_copy_is_the_keeper_even_when_it_arrives_second():
    # The open first record of a bill that was paid via its re-entry
    # is itself the duplicate to stop; the paid copy is legitimate.
    rows = [rec(status="unpaid", doc_date=date(2026, 1, 10)),
            rec(status="paid", doc_date=date(2026, 1, 20))]
    report = analyze_buyer("Buyer", rows)
    finding = report.findings[0]
    assert finding.keeper.status == "paid"
    assert report.stopped() == (1, 100.00)
    assert report.recovered() == (0, 0.0)


def test_three_copies_two_paid_counts_one_recovery_one_stop():
    rows = [rec(status="paid"), rec(status="paid"), rec(status="unpaid")]
    report = analyze_buyer("Buyer", rows)
    assert report.recovered() == (1, 100.00)
    assert report.stopped() == (1, 100.00)


# --- near duplicates --------------------------------------------------------------

def test_near_duplicate_same_number_amount_wobble():
    rows = [rec(invoice_number="INV-700", amount=500.00,
                doc_date=date(2026, 2, 1)),
            rec(invoice_number="700", amount=500.03,
                doc_date=date(2026, 2, 3))]
    report = analyze_buyer("Buyer", rows)
    assert kinds(report) == ["near_duplicate"]
    assert report.stopped() == (1, 500.03)


def test_near_duplicate_same_po_new_number():
    rows = [rec(invoice_number="PS-3091", po_number="PO-7731",
                amount=864.20, doc_date=date(2026, 6, 2), status="paid"),
            rec(invoice_number="PS-3092", po_number="PO-7731",
                amount=864.24, doc_date=date(2026, 6, 8))]
    report = analyze_buyer("Buyer", rows)
    assert kinds(report) == ["near_duplicate"]
    assert report.stopped() == (1, 864.24)


def test_same_po_outside_date_window_is_not_flagged():
    rows = [rec(invoice_number="A-1", po_number="PO-9", amount=300.00,
                doc_date=date(2026, 1, 5)),
            rec(invoice_number="A-2", po_number="PO-9", amount=300.00,
                doc_date=date(2026, 6, 5))]
    report = analyze_buyer("Buyer", rows)
    assert report.findings == []


def test_same_amount_no_link_is_not_flagged():
    # Two genuinely different bills that happen to cost the same are
    # not duplicates: no shared number, no shared PO, no flag.
    rows = [rec(invoice_number="A-1", amount=300.00),
            rec(invoice_number="B-9", amount=300.00)]
    report = analyze_buyer("Buyer", rows)
    assert report.findings == []


# --- credits -----------------------------------------------------------------------

def test_unapplied_credit_is_flagged_applied_is_counted():
    rows = [rec(doc_type="credit_memo", invoice_number="CM-1",
                amount=430.00, status="unapplied"),
            rec(doc_type="credit_memo", invoice_number="CM-2",
                amount=150.00, status="applied")]
    report = analyze_buyer("Buyer", rows)
    assert kinds(report) == ["unapplied_credit"]
    assert report.credits_unapplied() == (1, 430.00)
    assert report.credits_applied() == (1, 150.00)


def test_negative_invoice_is_reclassified_as_credit():
    rows = [rec(doc_type="invoice", invoice_number="NC-552",
                amount=-268.40, status="unpaid")]
    record = rows[0]
    # reclassification happens at load; emulate via payable_from_row path
    from ap_sentinel.model import payable_from_row
    loaded = payable_from_row(
        {"buyer": "Buyer", "vendor": "Unibec", "doc_type": "invoice",
         "invoice_number": "NC-552", "po_number": "",
         "doc_date": "2026-09-03", "amount": "-268.40", "tax": "",
         "status": "unpaid"}, 1)
    assert loaded.is_credit and loaded.reclassified_credit
    assert loaded.amount == 268.40
    report = analyze_buyer("Buyer", [loaded])
    assert kinds(report) == ["unapplied_credit"]
    assert report.credits_unapplied() == (1, 268.40)
    assert record.amount == -268.40  # untouched original stays as built


def test_credit_memo_is_never_a_duplicate_of_an_invoice():
    rows = [rec(invoice_number="100", amount=100.00),
            rec(doc_type="credit_memo", invoice_number="100",
                amount=100.00, status="applied")]
    report = analyze_buyer("Buyer", rows)
    assert report.findings == []


# --- dollar dedupe -------------------------------------------------------------------

def test_record_matching_exact_and_near_counts_once():
    # Rows 1-2 are an exact pair; row 2 also shares a PO and amount
    # with row 3 (a near link). Exact claims first: row 2 is an
    # extra exactly once, and the totals count each dollar once.
    rows = [rec(invoice_number="100", po_number="PO-1", status="paid"),
            rec(invoice_number="100", po_number="PO-1", status="paid"),
            rec(invoice_number="101", po_number="PO-1", status="paid",
                doc_date=date(2026, 1, 12))]
    report = analyze_buyer("Buyer", rows)
    stopped, recovered = report.stopped(), report.recovered()
    assert stopped[0] + recovered[0] == 1  # only ONE extra counted
    assert report.dollars_at_stake() == 100.00


def test_blank_amount_is_flagged_but_excluded_from_dollars():
    rows = [rec(amount=None), rec(amount=None)]
    report = analyze_buyer("Buyer", rows)
    assert kinds(report) == ["exact_duplicate"]
    assert report.stopped() == (1, 0.0)
    assert report.unknown_amount_flagged() == 1
    assert report.dollars_at_stake() == 0.0


# --- sample end to end -----------------------------------------------------------------

def test_sample_file_headline_numbers():
    records = load_payables(SAMPLE)
    by_buyer = {}
    for record in records:
        by_buyer.setdefault(record.buyer, []).append(record)
    assert len(by_buyer) == 1
    report = analyze_buyer("Distribution Riviere-Nord",
                           by_buyer["Distribution Riviere-Nord"])
    assert len(report.records) == 123
    assert len(report.invoices()) == 118
    assert len(report.credit_memos()) == 5
    assert report.stopped() == (3, 6088.84)
    assert report.recovered() == (2, 2663.65)
    assert report.credits_unapplied() == (3, 1723.90)
    assert report.credits_applied() == (2, 239.99)
    assert report.dollars_at_stake() == 10476.39
    data = register_dict(report, TODAY)
    assert data["dollars_at_stake"] == 10476.39
    assert len(data["findings"]) == 8  # 3 exact + 2 near + 3 credits
