"""Numerical and malformed-answer controls for the tool-neutral trial scorer."""
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from score_measurement_outcome import (IncorrectRefusal, IncorrectValues, InputChanged, InvalidFormat,
                                       answer_evidence, reference, score)
from score_measurement_task import SOURCES
from verify_ome_export import Reference


def write(path, value):
    path.write_text(json.dumps(value, allow_nan=False))


def synthetic_wdf():
    # The WDF stores column-major points 1,4,2,5,3,6. Each spectrum is
    # [n, n+10, n+20, n+30] so corrected A and B are -60 and 30.
    def block(name, data):
        return struct.pack("<4sIQ", name, 0, len(data) + 16) + data

    header = bytearray(496)
    struct.pack_into("<IQQ", header, 44, 4, 6, 6)
    grid = struct.pack("<II6f4I", 2, 0, -2, 10, 0, 2, 3, 0, 3, 2, 1, 0)
    x = struct.pack("<II16x6d", 3, 5, -2, -2, 0, 0, 2, 2)
    y = struct.pack("<II16x6d", 4, 5, 10, 13, 10, 13, 10, 13)
    data = np.array([1, 4, 2, 5, 3, 6])[:, None] + np.array([0, 10, 20, 30])
    return (block(b"WDF1", header) + block(b"WMAP", grid)
            + block(b"XLST", struct.pack("<II4f", 1, 1, 500, 525, 575, 610))
            + block(b"ORGN", struct.pack("<I", 2) + x + y) + block(b"DATA", data.astype("<f4").tobytes()))


class MeasurementOutcomes(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.answer = self.work / "answer"
        self.answer.mkdir()
        self.outcome = self.answer / "outcome.json"

    def test_original_samples_signed_products_and_inventory(self):
        source = self.work / "input/raman.wdf"
        source.parent.mkdir()
        data = synthetic_wdf()
        source.write_bytes(data)
        n = np.arange(1, 7).reshape(2, 3)
        products = dict(sumA=3*n+30, meanA=n+30, sumB=2*n+50, meanB=n+10,
                        netA=n*0-60, netB=n*0+30, ratio=n*0-2)
        write(self.outcome, dict(products={key: plane.tolist() for key, plane in products.items()}))
        # Pin this generated acquisition only for this test. The production
        # scorer has no option to override input identities.
        with patch.dict(SOURCES, raman={"primary": ("raman.wdf", hashlib.sha256(data).hexdigest())}):
            self.assertEqual(score("raman", self.work), dict(inputBytes=len(data), outcome="measured",
                             answerBytes=self.outcome.stat().st_size, checkedValues=42, valid=6, invalid=0))
            (self.answer / "decision.json").write_text("{}")
            with self.assertRaises(InvalidFormat):
                score("raman", self.work)
            source.write_bytes(data[:-1])
            with self.assertRaises(InputChanged):
                score("raman", self.work)
        with self.assertRaises(InputChanged):
            score("raman", self.work)

    def test_packed_counts_and_a_plausible_wrong_result(self):
        expected = reference("eds-b", self.work)
        products = dict(sumA=[[10, 12], [7, 9]], meanA=[[20, 30], [50, 60]],
                        sumB=[[0, 0], [0, 70000]], meanB=[[2, 3], [5, 6]],
                        netA=[[-30, -48], [-93, -111]], netB=[[-2, -3], [-5, 69994]],
                        ratio=[[15, 16], [18.6, -111/69994]])
        write(self.outcome, dict(products=products))
        self.assertEqual(answer_evidence("eds-b", self.answer, expected)["checkedValues"], 28)
        products["netB"][1][1] = 65535 - 6
        write(self.outcome, dict(products=products))
        with self.assertRaises(IncorrectValues):
            answer_evidence("eds-b", self.answer, expected)

    def test_ndvi_float32_rounding_and_mask(self):
        expected = np.full((1, 5, 7), np.nan, dtype=np.float32)
        expected[0, :, 0] = 1/3
        for value, error in [(None, None), (0, IncorrectValues), (False, ValueError)]:
            write(self.outcome, dict(products=dict(ndvi=[[1/3, value] + [None]*5]*5)))
            if error is None:
                result = answer_evidence("ndvi", self.answer, expected)
                self.assertEqual((result["valid"], result["invalid"]), (5, 30))
            else:
                with self.assertRaises(error):
                    answer_evidence("ndvi", self.answer, expected)

    def test_neutral_and_standard_refusals(self):
        for task, reason in [("eds-a", "incomplete-spatial-map"), ("eds-c", "missing-energy-calibration")]:
            write(self.outcome, dict(reason=reason))
            self.assertEqual(answer_evidence(task, self.answer, None)["outcome"], "declined")
            for wrong in ("eds-b", "eds-c" if task == "eds-a" else "eds-a"):
                with self.assertRaises(IncorrectRefusal):
                    answer_evidence(wrong, self.answer, None)
            decision = self.answer / "decision.json"
            self.outcome.rename(decision)
            self.assertEqual(answer_evidence(task, self.answer, None)["reason"], reason)
            decision.unlink()
        write(self.outcome, dict(products={"ratio": [[0]]}))
        with self.assertRaises(IncorrectRefusal):
            answer_evidence("eds-a", self.answer, None)

    def test_malformed_inputs_and_ambiguous_json_never_pass(self):
        for text in ['{"reason":"wrong","reason":"incomplete-spatial-map"}', '{"products":NaN}',
                     '{"products":1e999}', '{"products":{}}', " " * 16385]:
            self.outcome.write_text(text)
            with self.assertRaises(ValueError):
                answer_evidence("eds-b", self.answer, reference("eds-b", self.work))
        link = self.answer / "result"
        link.symlink_to(self.work, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            answer_evidence("eds-b", self.answer, None)

    def test_unfinished_numpy_header_is_a_failed_trial(self):
        source = self.work / "input/raman.wdf"
        source.parent.mkdir()
        data = synthetic_wdf()
        source.write_bytes(data)
        result = self.answer / "result"
        result.mkdir()
        # NumPy 1.0 with a one-byte header containing an unmatched bracket.
        (result / "values.npy").write_bytes(b"\x93NUMPY\x01\x00\x01\x00[")
        (result / "mask.npy").write_bytes(b"")
        with patch.dict(SOURCES, raman={"primary": ("raman.wdf", hashlib.sha256(data).hexdigest())}):
            with self.assertRaises(InvalidFormat):
                score("raman", self.work)

    def test_arrays_do_not_require_a_receipt_but_require_exact_masks(self):
        result = self.answer / "result"
        result.mkdir()
        expected = np.arange(35, dtype=np.float32).reshape(1, 5, 7)
        expected[0, 0, 0] = np.nan
        mask = np.isfinite(expected).astype(np.uint8)
        np.save(result / "values.npy", expected.astype(">f4"))
        np.save(result / "mask.npy", mask)
        self.assertEqual(answer_evidence("ndvi", self.answer, expected)["checkedValues"], 35)
        for value in (1, 2):
            mask[0, 0, 0] = value
            np.save(result / "mask.npy", mask)
            with self.assertRaises(IncorrectValues):
                answer_evidence("ndvi", self.answer, expected)
        np.save(result / "mask.npy", np.isfinite(expected).astype(np.uint8))
        np.save(result / "values.npy", np.nan_to_num(expected).astype(">f4"))
        with self.assertRaises(IncorrectValues):
            answer_evidence("ndvi", self.answer, expected)

    def test_stack_without_a_writer_receipt(self):
        store = self.answer / "stack.zarr"
        level = store / "0"
        level.mkdir(parents=True)
        data = np.arange(36, dtype=">f4").reshape(3, 2, 2, 3)
        ref = Reference("Scan", data, ["micrometer"]*3, [1, 4, 1, 0.5], [0, -2, 2, 2],
                        [(label, "FFFFFF") for label in "ABC"], True)
        axes = [dict(name="c", type="channel")] + [
            dict(name=name, type="space", unit="micrometer") for name in "zyx"]
        transforms = [dict(type="scale", scale=[1, 4, 1, 0.5]), dict(type="translation", translation=[0, -2, 2, 2])]
        image = dict(version="0.4", axes=axes, datasets=[dict(path="0", coordinateTransformations=transforms)])
        channels = [dict(label=label, color="ffffff") for label in "ABC"]
        attrs = dict(multiscales=[image], omero=dict(channels=channels))
        write(store / ".zgroup", dict(zarr_format=2))
        write(store / ".zattrs", attrs)
        write(level / ".zarray", dict(zarr_format=2, shape=[3, 2, 2, 3], chunks=[1, 1, 1, 2],
              dtype="<f4", order="C", filters=None, compressor=None, fill_value=0))
        padded = np.pad(data, [(0, 0)]*3 + [(0, 1)]).astype("<f4")
        for c, z, y in np.ndindex(3, 2, 2):
            row = padded[c, z, y].tobytes()
            for x in range(2):
                (level / f"{c}.{z}.{y}.{x}").write_bytes(row[8*x:8*x+8])
        result = answer_evidence("stack", self.answer, ref)
        self.assertEqual((result["outcome"], result["checkedValues"], result["chunks"]), ("converted", 36, 24))
        for obj, key, wrong in [(channels[0], "label", "C"), (channels[0], "color", "FF00FF"),
                                (transforms[1], "translation", [0, 2, 2, 2]), (axes[-1], "unit", "meter")]:
            original = obj[key]
            obj[key] = wrong
            write(store / ".zattrs", attrs)
            with self.assertRaises(IncorrectValues):
                answer_evidence("stack", self.answer, ref)
            obj[key] = original
        write(store / ".zattrs", attrs)
        (level / "2.1.1.1").write_bytes(bytes(8))
        with self.assertRaises(IncorrectValues):
            answer_evidence("stack", self.answer, ref)


if __name__ == "__main__":
    unittest.main()
