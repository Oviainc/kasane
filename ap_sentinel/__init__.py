"""AP Sentinel — duplicate-payment and unapplied-credit sentinel
(Paiement en Double Arrêté, IDEA #32).

Reads a CSV of one buyer's payables, matches every invoice against
every other, and flags the leaks an accounts-payable team pays for
without a second reading: exact duplicates, near duplicates
(re-sent or re-entered bills), bills paid twice, and supplier
credit memos issued but never applied. Produces a dated register
plus a recovery pack draft per buyer. Local only: CSV in, files
out, nothing is sent anywhere and no vendor system is called.
"""

__version__ = "0.1.0"
