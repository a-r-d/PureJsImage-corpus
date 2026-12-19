"""Exercise independent ENVI replay with the four vendored signal controls."""
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from verify_measurement import PRODUCTS, WINDOWS, verify_spectra


ROOT = Path(__file__).resolve().parents[1]


def control(name):
    path = ROOT / "catalog/cases/scientific" / f"scientific-envi-signal-{name}.json"
    return json.loads(path.read_bytes())


def vendored(asset):
    digest = asset["sha256"]
    return (ROOT / "assets/vendored/sha256" / digest[:2] / digest).read_bytes()


def encoded(samples):
    out = io.BytesIO()
    np.save(out, samples, allow_pickle=False)
    return {"samples.npy": out.getvalue()}


class EnviMeasurement(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.header = self.root / "signal.hdr"
        self.data = self.root / "signal.bin"
        case = control("bip")
        regions = case["expected"]["comparison"]["regions"]
        self.expected = next(r for r in regions if "peakRatio" in r)
        recipe = self.expected["peakRatio"]
        roi = dict(x=2, y=1, width=4, height=3)
        request = dict(operation="peak-ratio", datasetId="raster", spectralAxis="channel", unit="nm", roi=roi)
        centers, indices, outputs = [], [], []
        for i, name in enumerate(WINDOWS):
            group = recipe[name]
            request[name] = {key: group[key] for key in ("from", "to")}
            indices.extend(group["indices"])
            centers.extend(group["centers"])
            outputs.append(dict(name=PRODUCTS[i], kind="window", reduction="mean" if i % 2 else "sum",
                                unit=None, indices=group["indices"], **request[name]))
        outputs.extend([
            dict(name="netA", kind="correction", unit=None, peak="sumA", background="meanA", peakChannels=2),
            dict(name="netB", kind="correction", unit=None, peak="sumB", background="meanB", peakChannels=3),
            dict(name="ratio", kind="ratio", unit="1", numerator="netA", denominator="netB"),
        ])
        axis = dict(id="channel", kind="spectral", unit="nm", length=11,
                    coordinates=dict(type="lookup", first=400, last=575, minimum=400, maximum=575),
                    calibration=dict(kind="sidecar", resourceId="header", locator="wavelength, wavelength units"))
        selection = dict(kind="spectral", inclusion="inclusive-centers", missingSamples=[-32768],
                         invalid="propagate-nodata-nonfinite-zero-divisor", outputs=outputs, sampleUnit=None,
                         sampleType="int16", axis=axis, selectedIndices=indices, centers=centers)
        spatial = [dict(id=k, kind="space", length=n, coordinates=dict(type="index"))
                   for k, n in (("x", 7), ("y", 5))]
        self.job = dict(request=request, selection=selection, reader=dict(id="purejsimage/envi"),
                        spatialAxes=spatial, output=dict(shape=[7, 3, 4], sampleType="float64"))
        # Always take the embedded samples from BIP. Every other layout must
        # independently agree in Y, X, selected-channel order.
        binary = next(a for a in case["assets"] if a["role"] == "payload")
        cube = np.frombuffer(vendored(binary), dtype="<i2", offset=3).reshape(5, 7, 11)
        self.samples = cube[1:4, 2:6, :][:, :, indices].astype(">i2")
        self.files = encoded(self.samples)
        self.bind("bip")

    def bind(self, layout):
        resources = []
        for asset in control(layout)["assets"]:
            (self.root / asset["path"]).write_bytes(vendored(asset))
            role = "header" if asset["role"] == "header" else "data"
            proof = dict(kind="content", algorithm="sha256", size=asset["bytes"], digest=asset["sha256"],
                         stability="content-addressed", strength="strong")
            resources.append(dict(id=role, identity=proof))
        resources.sort(key=lambda r: r["id"])
        identity = dict(kind="scientific-dataset", resources=resources)
        self.project = dict(sourceReferences=[dict(identity=identity)])
        total = sum(ref["identity"]["size"] for ref in resources)
        self.job["costs"] = dict(identityBytesPerPass=total, identityPasses=2,
                                 selectedSampleBytes=self.samples.nbytes)

    def replay(self, original=True):
        return verify_spectra(self.job, self.project, self.files, self.header if original else None)

    def test_all_layouts_match_the_catalog_and_keep_invalid_products_local(self):
        for layout in ("bip", "bil", "bsq"):
            self.bind(layout)
            for original in (False, True):
                with self.subTest(layout=layout, original=original):
                    count, planes, mask, _ = self.replay(original)
                    self.assertEqual(count, 108)
                    self.assertEqual(int(mask[-1].sum()), 9)
                    np.testing.assert_array_equal(mask.transpose(1, 2, 0).ravel(), self.expected["validMask"])
                    np.testing.assert_array_equal(planes.transpose(1, 2, 0).ravel(),
                                                  np.array(self.expected["values"], dtype=np.float64))

    def test_identical_binary_with_unitless_header_cannot_justify_nm(self):
        before = self.data.read_bytes()
        self.bind("unitless")
        self.assertEqual(before, self.data.read_bytes())
        with self.assertRaisesRegex(ValueError, "requires wavelength centers in nm"):
            self.replay()

    def test_extensionless_unsigned_pair_keeps_high_counts_and_marker(self):
        # Interpret the same native words as unsigned in this temporary copy.
        # The selected counts at (2, 1) all shift by 65536, which cancels
        # during background subtraction. The missing marker also changes.
        header = self.header.read_bytes().replace(b"data type = 2", b"data type = 12")
        header = header.replace(b"-32768", b"32768")
        self.header.write_bytes(header)
        self.data.rename(self.root / "signal")
        proof = self.project["sourceReferences"][0]["identity"]["resources"][1]["identity"]
        proof.update(size=len(header), digest=hashlib.sha256(header).hexdigest())
        self.job["selection"].update(sampleType="uint16", missingSamples=[32768])
        self.files = encoded(self.samples.view(">u2"))
        _, planes, mask, _ = self.replay()
        self.assertEqual(planes[0, 0, 0], 2 * 65536 - 350)
        self.assertEqual(planes[6, 0, 0], 42 / 9)
        self.assertFalse(mask[6, 2, 1])

    def test_both_resources_are_required_even_outside_the_selection(self):
        for path, role in ((self.header, "header"), (self.data, "data")):
            with self.subTest(role=role):
                original = path.read_bytes()
                path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
                with self.assertRaisesRegex(ValueError, role + " digest"):
                    self.replay()
                path.write_bytes(original)
        (self.root / "signal.raw").write_bytes(self.data.read_bytes())
        with self.assertRaisesRegex(ValueError, "exactly one"):
            self.replay()
        (self.root / "signal.raw").unlink()
        self.data.unlink()
        with self.assertRaisesRegex(ValueError, "exactly one"):
            self.replay()
        self.project["sourceReferences"][0]["identity"]["resources"].pop()
        with self.assertRaisesRegex(ValueError, "header identities"):
            self.replay(False)

    def test_reselect_centers_marker_and_samples_from_original(self):
        selected = self.job["selection"]
        selected["centers"][0] += 0.01
        with self.assertRaisesRegex(ValueError, "wavelength table"):
            self.replay()
        selected["centers"][0] = 410.25
        selected["missingSamples"] = []
        with self.assertRaisesRegex(ValueError, "missing marker"):
            self.replay()
        selected["missingSamples"] = [-32768]
        self.samples[0, 0, 0] += 1
        self.files = encoded(self.samples)
        with self.assertRaisesRegex(ValueError, "samples differ"):
            self.replay()

    def test_refuse_wrong_dtype_calibration_and_marker_in_subset(self):
        selected = self.job["selection"]
        selected["sampleType"] = "uint16"
        with self.assertRaisesRegex(ValueError, "shape or type"):
            self.replay(False)
        selected["sampleType"] = "int16"
        selected["axis"]["calibration"]["resourceId"] = "data"
        with self.assertRaisesRegex(ValueError, "calibration"):
            self.replay(False)
        selected["axis"]["calibration"]["resourceId"] = "header"
        selected["missingSamples"] = [65535]
        with self.assertRaisesRegex(ValueError, "marker"):
            self.replay(False)


if __name__ == "__main__":
    unittest.main()
