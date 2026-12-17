"""Focused tests for the optional offline reference environment."""
import hashlib
import json
from pathlib import Path
import struct
import unittest

import numpy as np

from regions import verify
from selection import samples


class IndependentMeasurements(unittest.TestCase):
    def test_offset_and_order(self):
        cube = np.arange(3*8*12, dtype=">i2").reshape(3, 8, 12)
        r = samples(cube, ["slice", "y", "x"])
        self.assertEqual(r["selection"], dict(displayAxes=["x", "y"], x=2, y=2, width=5, height=3,
                                              fixedIndices=[dict(axisId="slice", index=1)]))
        self.assertEqual(r["values"], [122, 123, 124, 125, 126, 134, 135, 136, 137, 138,
                                        146, 147, 148, 149, 150])
        with self.assertRaisesRegex(ValueError, "Inconsistent shape"):
            samples(cube, ["x", "y", "x"])

    def test_series_peak_and_masks(self):
        spectrum = np.zeros(128, dtype=np.uint16)
        spectrum[10] = 54321
        r = samples(spectrum, ["energy"])
        self.assertEqual(r["selection"]["x"], 2)
        self.assertEqual(r["values"][8], 54321)
        masked = np.ma.masked_all((12, 12))
        masked[1, 2] = 4.5
        r = samples(masked, ["y", "x"])
        self.assertIn(4.5, r["values"])
        self.assertEqual(r["values"].count(None), 14)
        with self.assertRaisesRegex(ValueError, "No finite"):
            samples(np.full(4, np.nan), ["energy"])

    def test_components_and_exact_integers(self):
        r = samples(np.array([2+3j, -1+4j]), ["signal"])
        self.assertEqual(r["values"], [2, 3, -1, 4])
        words = (2**53+1, 2**64-1)
        r = samples(np.array(words, dtype="<u8"), ["labels"])
        self.assertNotIn("values", r)
        self.assertEqual(r["sha256"], hashlib.sha256(struct.pack(">QQ", *words)).hexdigest())

    def test_replay_rejects_drift(self):
        case_id = "scientific/gsf/float32-3x2"
        case = next(c for c in json.loads(Path("generated/catalog.json").read_text())["cases"]
                    if c["id"] == case_id)
        root = Path(".cache/materialized") / case_id
        verify(case, root)
        case["expected"]["comparison"]["regions"][0]["values"][0] += 1
        with self.assertRaisesRegex(ValueError, "Measurement or version drift"):
            verify(case, root)
        case["assets"][0]["bytes"] += 1
        with self.assertRaisesRegex(ValueError, "Input mismatch"):
            verify(case, root)


if __name__ == "__main__":
    unittest.main()
