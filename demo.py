"""Reconcile unordered synthetic payment events with a settlement ledger."""

import json
import re

EVENT_FIELDS = frozenset(
    ('event_id', 'type', 'payment_id', 'currency', 'amount')
)
PAYOUT_FIELDS = frozenset(('payout_id', 'payment_id', 'currency', 'amount'))
EVENT_TYPES = ('capture', 'refund')
CURRENCY_PATTERN = re.compile('[A-Z]{3}')


class ValidationError(ValueError):
    """An input record does not follow its schema."""


class ConflictError(ValueError):
    """One stable ID was used for records with different content."""


def _validate_common(record, fields, id_field):
    if not isinstance(record, dict):
        raise ValidationError('record must be a dictionary')
    if set(record) != fields:
        raise ValidationError(f'record fields must be exactly {sorted(fields)}')
    for name in (id_field, 'payment_id'):
        value = record[name]
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValidationError(
                f'{name} must be a non-empty string without outer whitespace'
            )
    currency = record['currency']
    if not isinstance(currency, str) or not CURRENCY_PATTERN.fullmatch(currency):
        raise ValidationError('currency must be three uppercase ASCII letters')
    # An exact type check also excludes bool, which is a subclass of int.
    if type(record['amount']) is not int:
        raise ValidationError('amount must be an integer number of cents')


def _validate_event(record):
    _validate_common(record, EVENT_FIELDS, 'event_id')
    if record['type'] not in EVENT_TYPES:
        raise ValidationError('type must be capture or refund')
    if record['amount'] <= 0:
        raise ValidationError('event amount must be greater than zero')


def _validate_payout(record):
    _validate_common(record, PAYOUT_FIELDS, 'payout_id')


def _deduplicate(records, id_field, validate):
    """Return unique records and the number of identical repeats."""
    seen = {}
    duplicates = 0
    for record in records:
        validate(record)
        record_id = record[id_field]
        if record_id not in seen:
            seen[record_id] = dict(record)
        elif seen[record_id] == record:
            duplicates += 1
        else:
            raise ConflictError(f'conflicting content for {id_field} {record_id!r}')
    return list(seen.values()), duplicates


def reconcile(events, payouts):
    """Compare net captures with signed payouts per payment and currency.

    Raises ValidationError for malformed records and ConflictError when an ID
    is reused with different content. Inputs are not modified.
    """
    unique_events, duplicate_events = _deduplicate(
        events, 'event_id', _validate_event
    )
    unique_payouts, duplicate_payouts = _deduplicate(
        payouts, 'payout_id', _validate_payout
    )

    activity = {}
    for event in unique_events:
        key = (event['payment_id'], event['currency'])
        sums = activity.setdefault(key, {'capture': 0, 'refund': 0})
        sums[event['type']] += event['amount']

    settlements = {}
    for payout in unique_payouts:
        key = (payout['payment_id'], payout['currency'])
        settlements[key] = settlements.get(key, 0) + payout['amount']

    report = {
        'matched': [],
        'missing': [],
        'unexpected': [],
        'mismatched': [],
        'over_refunded': [],
    }
    totals = {}

    for key in sorted(activity.keys() | settlements.keys()):
        payment_id, currency = key
        sums = activity.get(key, {'capture': 0, 'refund': 0})
        expected = sums['capture'] - sums['refund']
        settled = settlements.get(key, 0)
        row = {
            'payment_id': payment_id,
            'currency': currency,
            'expected': expected,
            'settled': settled,
            'difference': settled - expected,
        }

        if key not in activity:
            status = 'unexpected'
        elif expected == settled:
            status = 'matched'
        elif key not in settlements:
            status = 'missing'
        else:
            status = 'mismatched'
        report[status].append(row)

        if expected < 0:
            report['over_refunded'].append(
                {
                    'payment_id': payment_id,
                    'currency': currency,
                    'captured': sums['capture'],
                    'refunded': sums['refund'],
                }
            )

        total = totals.setdefault(
            currency,
            {
                'captured': 0,
                'refunded': 0,
                'expected': 0,
                'settled': 0,
                'difference': 0,
            },
        )
        total['captured'] += sums['capture']
        total['refunded'] += sums['refund']
        total['expected'] += expected
        total['settled'] += settled
        total['difference'] += settled - expected

    report['totals'] = dict(sorted(totals.items()))
    report['duplicates'] = {
        'events': duplicate_events,
        'payouts': duplicate_payouts,
    }
    return report


def sample_data():
    """Return synthetic events and payouts covering each main status."""
    refund = {
        'event_id': 'e2',
        'type': 'refund',
        'payment_id': 'pay-1',
        'currency': 'USD',
        'amount': 250,
    }
    events = [
        refund,
        {
            'event_id': 'e1',
            'type': 'capture',
            'payment_id': 'pay-1',
            'currency': 'USD',
            'amount': 1000,
        },
        dict(refund),
        {
            'event_id': 'e3',
            'type': 'capture',
            'payment_id': 'pay-1',
            'currency': 'EUR',
            'amount': 500,
        },
        {
            'event_id': 'e4',
            'type': 'capture',
            'payment_id': 'pay-2',
            'currency': 'USD',
            'amount': 700,
        },
    ]
    payouts = [
        {
            'payout_id': 's1',
            'payment_id': 'pay-1',
            'currency': 'USD',
            'amount': 750,
        },
        {
            'payout_id': 's2',
            'payment_id': 'pay-1',
            'currency': 'EUR',
            'amount': 480,
        },
        {
            'payout_id': 's3',
            'payment_id': 'pay-9',
            'currency': 'USD',
            'amount': 300,
        },
    ]
    return events, payouts


def main():
    events, payouts = sample_data()
    print(json.dumps(reconcile(events, payouts), indent=2))


if __name__ == '__main__':
    main()
