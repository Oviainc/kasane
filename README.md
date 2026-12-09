# Kasane — Paiement en Double Arrêté

![Kasane](docs/banner.svg)

A duplicate-payment and unapplied-credit sentinel for accounts
payable (IDEA #32 in the OVIA income-ideas programme). A buyer's
AP team pays thousands of supplier invoices a year with no second
reading before the money leaves. Kasane reads the payables
ledger, matches every invoice against every other, and flags the
leaks: the same bill entered twice, the bill already paid twice,
and the supplier credit memo issued but never applied. It produces
the two artifacts a recovery needs: a **dated register** with the
exact records behind every finding, and a **recovery pack draft**
with one action per flagged vendor, ready for one approval.

Pure Python standard library. Local only — CSV in, files out,
nothing is sent anywhere.

## What it flags

| Finding | Rule |
|---|---|
| Exact duplicate | Same normalised vendor, invoice number and amount to the cent |
| Near duplicate (A) | Same vendor + same normalised number, amount within $0.05, dates within a year — a re-entry with a tax-rounding wobble |
| Near duplicate (B) | Same vendor + same non-blank PO, different numbers, amount within $0.05, dates within 45 days — re-issued under a new number |
| Unapplied credit | A credit memo the input does not mark `applied` |

Normalisation is deterministic and documented in
`ap_sentinel/model.py`: vendor names lose case, accents,
punctuation and legal suffixes ("UNIBEC INC" and "Unibec inc."
match); invoice numbers lose separators, leading zeros and a
leading letter prefix when the rest is numeric ("INV-004521" and
"4521" match). Abbreviations are never expanded — "St-Laurent"
and "Saint-Laurent" are not merged, because expanding them would
invent an identity the input does not prove. A negative-amount
row typed as an invoice is a credit note filed as an invoice and
is reclassified as a credit memo; the register says so.

Classification inside a duplicate group: the legitimate record is
the first **paid** copy when any copy was paid, otherwise the
earliest copy. Every other copy is an extra — a paid extra is
counted **to recover** (the money already left twice), an unpaid
extra is counted **stopped** (still open; paying it would pay the
bill twice).

Dollar rule: a record is an extra in at most one finding — exact
groups are claimed first, near matching runs only on what exact
matching left over. Dollars never double-count, however many
patterns a record matches.

## Input format

CSV with a header row. Required columns:

```
buyer, vendor, doc_type, invoice_number, po_number, doc_date,
amount, tax, status
```

- `buyer`: the firm whose payables these are; rows are grouped
  by it (one buyer per file is the normal case).
- `vendor`: supplier name as printed; variants are expected and
  normalised.
- `doc_type`: `invoice` or `credit_memo`.
- `invoice_number`: document number as printed; variants are
  expected and normalised.
- `po_number`: may be blank; a blank PO simply cannot form a
  rule-(B) link — it is never guessed.
- `doc_date`: `YYYY-MM-DD`.
- `amount`: document total. Credit memos may be recorded
  positive or negative; the sign is normalised away.
- `tax`: tax portion; may be blank, carried into the register
  as given.
- `status`: invoices — `paid` or `unpaid`; credit memos —
  `applied` or `unapplied`.

**No-invention rule:** a field the CSV leaves blank stays unknown
in every output. Nothing is estimated, assumed, or filled in. A
credit memo is flagged unapplied only because the input does not
mark it applied — never because the engine failed to find a match.

See `samples/payables-sample.csv` — one fictional distributor,
123 rows over Jan–Nov 2026, with planted findings of every type:
an invoice entered twice, a paid bill re-entered under a number
variant, a bill paid twice, two same-PO re-issues, three credits
never applied (one filed as a negative invoice) and two applied
credits that are counted, not flagged.

## Run

```bash
python -m ap_sentinel samples/payables-sample.csv --out out
python -m ap_sentinel payables.csv --out out --today 2026-11-30
```

`--today` fixes the date stamped on the register (default: the
real current date).

Per buyer, three files land in the output directory:

- `register-<buyer>-<date>.md` — the dated register: records
  read, duplicates stopped and to recover, credits unapplied
  and applied, total at stake, and every finding with the exact
  records behind it (source row, number, date, amount, status).
- `register-<buyer>-<date>.json` — the same register, structured.
- `recovery-pack-<buyer>-<date>.md` — one approval action per
  flagged vendor (HOLD / REQUEST A REFUND OR CREDIT / APPLY
  CREDIT) in vendor-neutral wording, EN with an FR section.
  Internal draft; the dollar figures are the buyer's own
  payables data, not prices.

## Tests

```bash
python -m pytest tests/ -q
```

19 tests: normalisation of vendor and number variants, exact
and near duplicate detection, paid-twice classification (incl.
the paid-copy-is-the-keeper case and the three-copy split),
unapplied-credit tracking, the negative-invoice reclassification,
dollar dedupe across overlapping patterns, the no-invention rule
for blank amounts, and the sample file end to end against its
planted totals.

## Honest limits

- **Prototype.** CSV input only — no live AP feeds, no OCR.
  The production build spec (IDEAS.md #32) scopes a CUDA batch
  pipeline for invoice PDF/scan extraction and live feed
  connectors first; this prototype proves the matching engine,
  the register, and the pack on exported data.
- Matching is only as good as the export that produced the CSV;
  the sentinel reads, it does not verify against source documents.
- Near-duplicate rules are deliberately narrow (a shared number
  or a shared PO plus a tight amount tolerance and date window).
  Two genuinely different bills that merely cost the same are
  never flagged — and, by the same token, a duplicate entered
  with a different PO, a different number and a moved date will
  be missed. The register is a second reading, not a proof.
- A credit memo is "unapplied" exactly as far as the input says
  so; if the export marks applications in a free-text field
  instead of the status column, that mapping is a connector
  decision, not something the engine guesses.
- Payment, vendor and purchasing decisions stay with the buyer,
  never with the machine; every pack action waits for a human tick.
