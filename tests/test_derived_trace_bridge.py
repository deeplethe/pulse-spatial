import json
import unittest

from pulse_spatial.experiments.derived_trace_bridge import (
    compare_with_lean,
    generated_python_traces,
)


class DerivedTraceBridgeTests(unittest.TestCase):
    def test_the_derived_grid_matches_exactly(self) -> None:
        result = compare_with_lean()
        self.assertEqual(result["leanCaseCount"], 128)
        self.assertEqual(result["pythonCaseCount"], 128)
        self.assertEqual(result["exactMatches"], 128)
        self.assertEqual(result["mismatchIndexes"], [])
        self.assertTrue(result["allExact"])

    def test_the_grid_actually_discriminates(self) -> None:
        cases = generated_python_traces()["cases"]
        outcomes = {
            (case["finalState"], case["pending"], json.dumps(case["trace"]))
            for case in cases
        }
        self.assertGreaterEqual(len(outcomes), 5)
        self.assertEqual({case["finalState"] for case in cases}, {0, 1, 2})
        self.assertEqual({case["pending"] for case in cases}, {0, 1})

    def test_the_rule_fires_although_it_never_names_the_sampled_member(self) -> None:
        # The whole point: the condition reads only the derived member, and
        # every sample is of its input. A runtime filtering on the named member
        # alone would leave every case inert.
        cases = generated_python_traces()["cases"]
        self.assertTrue(any(case["finalState"] != 0 for case in cases))
        self.assertTrue(any(case["trace"] for case in cases))


if __name__ == "__main__":
    unittest.main()
