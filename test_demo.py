"""Tests for the payment event reconciliation utility."""

import copy
import itertools
import unittest

from demo import ConflictError, ValidationError, reconcile, sample_data


def event(event_id, kind, amount, payment_id='p1', currency='USD'):
    return {
        'event_id': event_id,
        'type': kind,
        'payment_id': payment_id,
        'currency': currency,
        'amount': amount,
    }


def payout(payout_id, amount, payment_id='p1', currency='USD'):
    return {
        'payout_id': payout_id,
        'payment_id': payment_id,
        'currency': currency,
        'amount': amount,
    }


def row(expected, settled, payment_id='p1', currency='USD'):
    return {
        'payment_id': payment_id,
        'currency': currency,
        'expected': expected,
        'settled': settled,
        'difference': settled - expected,
    }


class ReconcileTests(unittest.TestCase):
    def test_empty_input(self):
        report = reconcile([], [])
        for key in (
            'matched', 'missing', 'unexpected', 'mismatched', 'over_refunded'
        ):
            self.assertEqual(report[key], [])
        self.assertEqual(report['totals'], {})
        self.assertEqual(report['duplicates'], {'events': 0, 'payouts': 0})

    def test_sample_statuses_and_totals(self):
        report = reconcile(*sample_data())
        self.assertEqual(report['matched'], [row(750, 750, 'pay-1')])
        self.assertEqual(report['missing'], [row(700, 0, 'pay-2')])
        self.assertEqual(report['unexpected'], [row(0, 300, 'pay-9')])
        self.assertEqual(
            report['mismatched'], [row(500, 480, 'pay-1', 'EUR')]
        )
        self.assertEqual(
            report['totals'],
            {
                'EUR': {
                    'captured': 500,
                    'refunded': 0,
                    'expected': 500,
                    'settled': 480,
                    'difference': -20,
                },
                'USD': {
                    'captured': 1700,
                    'refunded': 250,
                    'expected': 1450,
                    'settled': 1050,
                    'difference': -400,
                },
            },
        )

    def test_all_input_permutations_give_same_report(self):
        events, payouts = sample_data()
        baseline = reconcile(events, payouts)
        for ordering in itertools.permutations(events):
            self.assertEqual(reconcile(ordering, payouts), baseline)
        for ordering in itertools.permutations(payouts):
            self.assertEqual(reconcile(events, ordering), baseline)

    def test_refund_before_capture(self):
        report = reconcile(
            [event('r1', 'refund', 30), event('c1', 'capture', 100)],
            [payout('s1', 70)],
        )
        self.assertEqual(report['matched'], [row(70, 70)])
        self.assertEqual(report['over_refunded'], [])

    def test_duplicate_refund_is_applied_once(self):
        refund = event('r1', 'refund', 30)
        report = reconcile(
            [refund, event('c1', 'capture', 100), dict(refund), dict(refund)],
            [payout('s1', 70)],
        )
        self.assertEqual(report['matched'], [row(70, 70)])
        self.assertEqual(report['totals']['USD']['refunded'], 30)
        self.assertEqual(report['duplicates']['events'], 2)

    def test_distinct_partial_refunds_are_summed(self):
        report = reconcile(
            [
                event('c1', 'capture', 100),
                event('r1', 'refund', 30),
                event('r2', 'refund', 30),
            ],
            [payout('s1', 40)],
        )
        self.assertEqual(report['matched'], [row(40, 40)])

    def test_signed_and_duplicate_payouts(self):
        adjustment = payout('s2', -30)
        report = reconcile(
            [event('c1', 'capture', 100), event('r1', 'refund', 30)],
            [payout('s1', 100), adjustment, dict(adjustment)],
        )
        self.assertEqual(report['matched'], [row(70, 70)])
        self.assertEqual(report['duplicates']['payouts'], 1)

    def test_conflicting_event_ids(self):
        original = event('e1', 'capture', 100)
        changes = (
            {'amount': 101},
            {'type': 'refund'},
            {'payment_id': 'p2'},
            {'currency': 'EUR'},
        )
        for change in changes:
            changed = {**original, **change}
            for ordering in ([original, changed], [changed, original]):
                with self.subTest(change=change, first=ordering[0]):
                    with self.assertRaises(ConflictError):
                        reconcile(ordering, [])

    def test_conflicting_payout_ids(self):
        with self.assertRaises(ConflictError):
            reconcile([], [payout('s1', 100), payout('s1', 99)])

    def test_currencies_do_not_offset_each_other(self):
        report = reconcile(
            [
                event('c1', 'capture', 100, currency='USD'),
                event('c2', 'capture', 100, currency='EUR'),
            ],
            [payout('s1', 200, currency='USD')],
        )
        self.assertEqual(report['mismatched'], [row(100, 200)])
        self.assertEqual(report['missing'], [row(100, 0, currency='EUR')])
        self.assertEqual(report['totals']['USD']['difference'], 100)
        self.assertEqual(report['totals']['EUR']['difference'], -100)

    def test_full_refund_without_payout_is_matched(self):
        report = reconcile(
            [event('c1', 'capture', 100), event('r1', 'refund', 100)], []
        )
        self.assertEqual(report['matched'], [row(0, 0)])
        self.assertEqual(report['missing'], [])

    def test_refund_without_capture_is_flagged(self):
        report = reconcile([event('r1', 'refund', 40)], [])
        self.assertEqual(report['missing'], [row(-40, 0)])
        self.assertEqual(
            report['over_refunded'],
            [
                {
                    'payment_id': 'p1',
                    'currency': 'USD',
                    'captured': 0,
                    'refunded': 40,
                }
            ],
        )

    def test_invalid_event_amounts(self):
        for kind in ('capture', 'refund'):
            for amount in (True, False, 1.0, 1.5, -1, 0, '100', None):
                with self.subTest(kind=kind, amount=amount):
                    with self.assertRaises(ValidationError):
                        reconcile([event('e1', kind, amount)], [])

    def test_invalid_payout_amounts(self):
        for amount in (True, False, 1.0, '100', None):
            with self.subTest(amount=amount):
                with self.assertRaises(ValidationError):
                    reconcile([], [payout('s1', amount)])

    def test_invalid_repeat_is_not_treated_as_duplicate(self):
        for amount in (True, 1.0):
            with self.subTest(amount=amount):
                with self.assertRaises(ValidationError):
                    reconcile(
                        [
                            event('e1', 'capture', 1),
                            event('e1', 'capture', amount),
                        ],
                        [],
                    )

    def test_invalid_schemas(self):
        valid = event('e1', 'capture', 100)
        missing_field = dict(valid)
        del missing_field['currency']
        invalid = (
            None,
            missing_field,
            {**valid, 'extra': 1},
            {**valid, 'event_id': ''},
            {**valid, 'event_id': 7},
            {**valid, 'payment_id': ' p1'},
            {**valid, 'currency': 'usd'},
            {**valid, 'currency': 'USDX'},
            {**valid, 'type': 'unknown'},
        )
        for record in invalid:
            with self.subTest(record=record):
                with self.assertRaises(ValidationError):
                    reconcile([record], [])

    def test_large_integers_remain_exact(self):
        amount = 2**60 + 1
        report = reconcile(
            [event('c1', 'capture', amount)], [payout('s1', amount - 1)]
        )
        self.assertEqual(report['mismatched'][0]['difference'], -1)

    def test_generators_are_supported_and_inputs_unchanged(self):
        events, payouts = sample_data()
        before = copy.deepcopy((events, payouts))
        expected = reconcile(events, payouts)
        actual = reconcile(iter(events), iter(payouts))
        self.assertEqual(actual, expected)
        self.assertEqual((events, payouts), before)


if __name__ == '__main__':
    unittest.main()
