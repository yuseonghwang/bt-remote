import unittest

from helpers import FakeClock, make_dispatcher  # noqa: F401  (sets sys.path)
from btremote.power import PowerGuard


class PowerGuardTests(unittest.TestCase):
    def make_guard(self, ttl=30.0, nonces=None):
        clock = FakeClock()
        seq = list(nonces) if nonces else None

        def factory():
            if seq:
                return seq.pop(0)
            factory.counter += 1
            return "nonce-%d" % factory.counter

        factory.counter = 0
        return PowerGuard(ttl_seconds=ttl, clock=clock, nonce_factory=factory), clock

    def test_request_then_confirm_succeeds_once(self):
        guard, _ = self.make_guard()
        challenge = guard.request("shutdown")
        self.assertIn("nonce", challenge)
        self.assertEqual(challenge["expires_in"], 30)
        ok, reason = guard.confirm("shutdown", True, challenge["nonce"])
        self.assertTrue(ok)
        self.assertEqual(reason, "")
        # Replay of the same nonce fails.
        ok, reason = guard.confirm("shutdown", True, challenge["nonce"])
        self.assertFalse(ok)
        self.assertEqual(reason, "CHALLENGE_INVALID")

    def test_confirm_flag_must_be_literal_true(self):
        for bad in (False, None, "true", "True", 1, 0, [], {}, "yes"):
            guard, _ = self.make_guard()
            nonce = guard.request("shutdown")["nonce"]
            ok, reason = guard.confirm("shutdown", bad, nonce)
            self.assertFalse(ok, "confirm=%r should be rejected" % (bad,))
            self.assertEqual(reason, "CONFIRM_REQUIRED")
            # Challenge is not consumed by a rejected confirm flag.
            ok, _ = guard.confirm("shutdown", True, nonce)
            self.assertTrue(ok)

    def test_missing_or_non_string_nonce(self):
        for bad in (None, "", 123, ["x"], {"a": 1}):
            guard, _ = self.make_guard()
            ok, reason = guard.confirm("shutdown", True, bad)
            self.assertFalse(ok)
            self.assertEqual(reason, "CHALLENGE_REQUIRED")

    def test_unknown_nonce(self):
        guard, _ = self.make_guard()
        guard.request("shutdown")
        ok, reason = guard.confirm("shutdown", True, "made-up-nonce")
        self.assertFalse(ok)
        self.assertEqual(reason, "CHALLENGE_INVALID")

    def test_nonce_is_bound_to_action(self):
        guard, _ = self.make_guard()
        nonce = guard.request("shutdown")["nonce"]
        ok, reason = guard.confirm("restart", True, nonce)
        self.assertFalse(ok)
        self.assertEqual(reason, "CHALLENGE_MISMATCH")
        # The challenge is still valid for its own action.
        ok, _ = guard.confirm("shutdown", True, nonce)
        self.assertTrue(ok)

    def test_challenge_expires(self):
        guard, clock = self.make_guard(ttl=10.0)
        nonce = guard.request("restart")["nonce"]
        clock.advance(9.9)
        self.assertEqual(guard.pending_count(), 1)
        clock.advance(0.2)
        self.assertEqual(guard.pending_count(), 0)
        ok, reason = guard.confirm("restart", True, nonce)
        self.assertFalse(ok)
        self.assertEqual(reason, "CHALLENGE_INVALID")

    def test_max_pending_evicts_oldest(self):
        guard, _ = self.make_guard()
        guard.max_pending = 2
        first = guard.request("shutdown")["nonce"]
        guard.request("restart")
        guard.request("sleep")
        self.assertEqual(guard.pending_count(), 2)
        ok, reason = guard.confirm("shutdown", True, first)
        self.assertFalse(ok)
        self.assertEqual(reason, "CHALLENGE_INVALID")

    def test_nonce_factory_collision_retried(self):
        guard, _ = self.make_guard(nonces=["dup", "dup", "fresh"])
        first = guard.request("shutdown")["nonce"]
        second = guard.request("restart")["nonce"]
        self.assertEqual(first, "dup")
        self.assertEqual(second, "fresh")

    def test_clear_removes_challenges(self):
        guard, _ = self.make_guard()
        nonce = guard.request("sleep")["nonce"]
        guard.clear()
        self.assertEqual(guard.pending_count(), 0)
        self.assertEqual(guard.confirm("sleep", True, nonce)[1], "CHALLENGE_INVALID")

    def test_invalid_ttl(self):
        with self.assertRaises(ValueError):
            PowerGuard(ttl_seconds=0)


if __name__ == "__main__":
    unittest.main()
