"""Testes unitários do BudgetManager."""

import time
import unittest

from benchmark.agent.budget_manager import BudgetExhaustedError, BudgetManager


class TestBudgetManager(unittest.TestCase):
    def test_korrel8r_query_limit_blocks_11th_query(self):
        bm = BudgetManager(max_turns=10, max_queries=10, max_remediations=2)
        for _ in range(10):
            self.assertTrue(bm.can_query_korrel8r())
            bm.consume_korrel8r_query()
        self.assertFalse(bm.can_query_korrel8r())
        self.assertEqual(bm.remaining_queries, 0)
        with self.assertRaises(BudgetExhaustedError) as ctx:
            bm.consume_korrel8r_query()
        self.assertEqual(ctx.exception.resource, "queries")

    def test_remediation_limit_blocks_3rd_attempt(self):
        bm = BudgetManager(max_turns=10, max_queries=10, max_remediations=2)
        bm.consume_remediation()
        self.assertEqual(bm.remaining_remediations, 1)
        bm.consume_remediation()
        self.assertEqual(bm.remaining_remediations, 0)
        self.assertFalse(bm.can_remediate())
        with self.assertRaises(BudgetExhaustedError) as ctx:
            bm.consume_remediation()
        self.assertEqual(ctx.exception.resource, "remediations")

    def test_turn_limit_blocks_11th_turn(self):
        bm = BudgetManager(max_turns=10, max_queries=10, max_remediations=2)
        for _ in range(10):
            bm.consume_turn()
        self.assertFalse(bm.can_take_turn())
        with self.assertRaises(BudgetExhaustedError) as ctx:
            bm.consume_turn()
        self.assertEqual(ctx.exception.resource, "turns")

    def test_timeout_detection(self):
        bm = BudgetManager(
            max_turns=10,
            max_queries=10,
            max_remediations=2,
            timeout_seconds=1,
            started_at=time.time() - 5,
        )
        self.assertTrue(bm.is_timed_out())
        with self.assertRaises(BudgetExhaustedError) as ctx:
            bm.consume_turn()
        self.assertEqual(ctx.exception.resource, "timeout")


if __name__ == "__main__":
    unittest.main()
