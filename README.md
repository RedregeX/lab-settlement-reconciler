# Payment event reconciliation

A standalone Python 3.11 utility that compares an unordered stream of synthetic payment events with a settlement ledger. It uses only the standard library and performs no file or network access.

## Commands

```
python demo.py
python -m unittest -v
```

The first command prints a JSON report for built-in sample data. The second runs the tests.

## Usage

```python
from demo import reconcile

events = [
    {'event_id': 'e2', 'type': 'refund', 'payment_id': 'pay-1',
     'currency': 'USD', 'amount': 250},
    {'event_id': 'e1', 'type': 'capture', 'payment_id': 'pay-1',
     'currency': 'USD', 'amount': 1000},
]
payouts = [
    {'payout_id': 's1', 'payment_id': 'pay-1',
     'currency': 'USD', 'amount': 750},
]
report = reconcile(events, payouts)
assert report['matched'][0]['expected'] == 750
assert report['mismatched'] == []
```

## Input schemas

Both arguments are iterables of dictionaries. Every listed field is required, and extra fields are rejected.

### Event

| Field | Type | Rule |
| --- | --- | --- |
| `event_id` | str | Stable and unique per logical event |
| `type` | str | `capture` or `refund` |
| `payment_id` | str | Payment that the event belongs to |
| `currency` | str | Three uppercase ASCII letters |
| `amount` | int | Integer cents, greater than zero |

### Payout

| Field | Type | Rule |
| --- | --- | --- |
| `payout_id` | str | Stable and unique per ledger entry |
| `payment_id` | str | Payment that the entry settles |
| `currency` | str | Three uppercase ASCII letters |
| `amount` | int | Signed integer cents |

Identifiers must be non-empty and have no surrounding whitespace. Booleans and floats are never accepted as amounts, even when numerically equal to an integer.

## Sign conventions

- Event amounts are always positive. The `type` field determines direction.
- `expected = captures - refunds`.
- Payout amounts are signed: positive for funds settled, negative for funds taken back. Zero is allowed.
- `settled` is the sum of payout amounts.
- `difference = settled - expected`. A negative value means too little was settled.

## Report

Balances are grouped by the pair `(payment_id, currency)`. Each list is sorted by that pair, so input order does not affect the report.

| Key | Content |
| --- | --- |
| `matched` | Expected and settled amounts are equal |
| `missing` | Events exist with a nonzero expected balance, but there are no payouts |
| `unexpected` | Payouts exist, but there are no events |
| `mismatched` | Both sides exist, but the amounts differ |
| `over_refunded` | Refunds exceed captures, including refunds with no capture |
| `totals` | Per-currency `captured`, `refunded`, `expected`, `settled`, `difference` |
| `duplicates` | Number of ignored repeats in `events` and `payouts` |

Each pair appears in exactly one of the first four lists. `over_refunded` is an additional warning, so its rows also appear in one of those lists. A fully refunded payment with no payouts is matched at zero.

## Duplicates, conflicts and ordering

- A repeated ID with identical content is counted as a duplicate and applied once.
- A repeated ID with different content raises `ConflictError`.
- Malformed input raises `ValidationError`.
- Both exceptions derive from `ValueError`. Either one aborts the whole call, so no partial report is returned.
- Event IDs and payout IDs are separate namespaces.
- Refunds may arrive before captures because balances are evaluated only after all input has been read.

## Complexity

For E events, P payouts and K distinct payment and currency pairs, the expected running time is O(E + P + K log K). Sorting the report contributes the logarithmic term. Memory use is O(E + P), because unique records are retained to detect conflicts. These bounds treat integer arithmetic and identifier hashing as constant time.

## Limitations

- Processing is in memory, with no persistence between calls.
- There is no currency conversion, fee, tax, dispute or timing model.
- Currency codes are checked for format only, not against a registry.
- Amounts are treated as integer minor units. Currency-specific decimal places are not interpreted.
- Refunds are linked to a payment and currency, not to an individual capture.
- Repeated transactions with different IDs are treated as distinct.
