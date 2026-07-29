import json
import unittest

from pulse_spatial.experiments.signal_trace_bridge import (
    compare_with_lean,
    generated_python_traces,
)


class SignalTraceBridgeTests(unittest.TestCase):
    def test_the_multi_signal_grid_matches_exactly(self) -> None:
        result = compare_with_lean()
        self.assertEqual(result["leanCaseCount"], 128)
        self.assertEqual(result["pythonCaseCount"], 128)
        self.assertEqual(result["exactMatches"], 128)
        self.assertEqual(result["mismatchIndexes"], [])
        self.assertTrue(result["allExact"])
        self.assertIn("general refinement theorem", result["claimBoundary"])

    def test_the_grid_actually_discriminates(self) -> None:
        # Agreement is only evidence if the cases differ.  Guard against a grid
        # that silently degenerates into one outcome repeated 128 times.
        cases = generated_python_traces()["cases"]
        outcomes = {
            (case["finalState"], case["pending"], json.dumps(case["trace"]))
            for case in cases
        }
        self.assertGreaterEqual(len(outcomes), 5)
        self.assertEqual({case["finalState"] for case in cases}, {0, 1, 2})
        self.assertEqual({case["pending"] for case in cases}, {0, 1})

    def test_neither_signal_alone_reaches_the_duration_state(self) -> None:
        cases = generated_python_traces()["cases"]
        # Both members start inside, only member A is sampled, and it goes
        # outside: the conjunction never holds, so the duration rule cannot
        # reach state 2 however the second sample of A lands.
        for second_inside in (False, True):
            case = next(
                candidate
                for candidate in cases
                if candidate["initialA"]
                and candidate["initialB"]
                and not candidate["firstMemberIsB"]
                and not candidate["firstInside"]
                and not candidate["secondMemberIsB"]
                and candidate["secondInside"] is second_inside
                and not candidate["immediate"]
            )
            self.assertEqual(case["finalState"], 0)
            self.assertEqual(case["trace"], [])

    def test_completing_the_conjunction_starts_a_monitor(self) -> None:
        cases = generated_python_traces()["cases"]
        # A starts outside and B starts inside; sampling B outside at t=2
        # completes the conjunction, so a monitor with deadline 4 is still
        # live when the horizon stops at 3.
        case = next(
            candidate
            for candidate in cases
            if not candidate["initialA"]
            and candidate["initialB"]
            and not candidate["firstMemberIsB"]
            and not candidate["firstInside"]
            and candidate["secondMemberIsB"]
            and not candidate["secondInside"]
            and not candidate["immediate"]
        )
        self.assertEqual(case["pending"], 1)
        self.assertEqual(case["trace"], [])
        self.assertEqual(case["finalState"], 0)


if __name__ == "__main__":
    unittest.main()
