"""Synthetic policy tests, not evidence of host ownership or physical completion."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / 'integration' / 'spike'))
from barrier_candidate import BarrierIdentity, CandidateGuard


class BarrierCandidateTests(unittest.TestCase):
    def setUp(self):
        self.identity = BarrierIdentity.create('session', 'job', 'insert_1', 1, 1)
        self.guard = CandidateGuard('session', 'job', 1)
        self.guard.arm(self.identity)

    def sent(self):
        self.guard.observe_sent('M400')
        self.guard.observe_sent('M118 ' + self.identity.token)

    def test_short_unique_nonce_and_context_association(self):
        other = BarrierIdentity.create('session', 'job', 'insert_1', 1, 1)
        self.assertNotEqual(self.identity.token, other.token)
        self.assertLess(len('N2147483647 M118 ' + self.identity.token + '*255\n'), 96)
        self.assertEqual(self.identity.checkpoint, 'insert_1')

    def test_spoof_before_barrier_and_nonmatching_responses(self):
        flags = dict(ownership_proven=True, ordering_proven=True)
        self.assertEqual(self.guard.receive(self.identity.token, 1, **flags), 'OUT_OF_ORDER')
        self.assertEqual(self.guard.receive('ok', 1, **flags), 'UNRELATED_OR_FORGED')
        with self.assertRaises(ValueError): self.guard.observe_sent('M118 ' + self.identity.token)

    def test_matching_token_without_ownership_is_not_accepted(self):
        self.sent()
        self.assertEqual(self.guard.receive(self.identity.token, 1, ownership_proven=False, ordering_proven=False),
                         'UNPROVEN_OWNERSHIP_OR_ORDER')
        self.assertEqual(self.guard.stage, 'MARKER_SENT')

    def test_synthetic_proofs_duplicates_and_order(self):
        self.sent()
        flags = dict(ownership_proven=True, ordering_proven=True)
        self.assertEqual(self.guard.receive(self.identity.token, 1, **flags), 'CANDIDATE_ONLY')
        self.assertEqual(self.guard.receive(self.identity.token, 1, **flags), 'DUPLICATE')
        with self.assertRaises(ValueError): self.guard.arm(self.identity)
        self.guard.arm(BarrierIdentity.create('session', 'job', 'reposition_1', 2, 1))

    def test_disconnect_invalidates_generation_and_pending_barrier(self):
        self.sent(); self.guard.invalidate()
        self.assertEqual(self.guard.receive(self.identity.token, 1, ownership_proven=True, ordering_proven=True),
                         'STALE_OR_UNEXPECTED')
        with self.assertRaises(ValueError):
            self.guard.arm(BarrierIdentity.create('session', 'job', 'insert_1', 2, 2))


if __name__ == '__main__':
    unittest.main()
