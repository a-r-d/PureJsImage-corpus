"""Focused tests for the optional offline reference environment."""
import hashlib
import json
from pathlib import Path
import struct
import unittest
from tempfile import TemporaryDirectory

import numpy as np

from regions import column_major_wdf, measure, rpc_reference, selected_cases, unpack_c1, verify
from selection import samples


class IndependentMeasurements(unittest.TestCase):
    def test_scored_costs_include_both_original_reads_and_stay_within_budget(self):
        from score_measurement_task import reported_bytes
        access = dict(maxKernelBytes=512, maxReadBytes=96)
        limits = dict(maxMetadataReads=18, maxMetadataBytes=920, maxExecutionReads=3,
                      maxExecutionBytes=96, maxIdentityBytes=920, maxSubsetBytes=96, maxWorkingBytes=512)
        costs = dict(identityPasses=2, identityBytesPerPass=920, selectedSampleBytes=96,
                     outputBytesWithMask=378)
        job = dict(request=dict(roi=dict(width=3, height=2)), costs=costs, limits=limits, withSubset=access)
        identity = dict(bytes=920, largestRead=920, reads=1)
        metadata = dict(bytes=844, largestRead=512, reads=17)
        execution = dict(bytes=96, largestRead=32, reads=3)
        kernel = dict(liveLeases=0, droppedAllocations=0, peakManagedBytes=502)
        observed = dict(metadata=metadata, revalidation=metadata, identityBefore=identity,
                        identityAfter=identity, execution=execution, kernel=kernel)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "raman.wdf").write_bytes(bytes(920))

            def count(record):
                return reported_bytes("raman", root, dict(observed=record, job=job),
                                      dict(embeddedSampleBytes=96))

            self.assertEqual(count(observed), 3624)
            for key, update in (("identityAfter", {"bytes": 0}), ("metadata", {"reads": 0}),
                                ("execution", {"largestRead": 31}), ("execution", {"bytes": 95}),
                                ("kernel", {"liveLeases": 1}), ("kernel", {"peakManagedBytes": 513})):
                with self.subTest(key=key, update=update), self.assertRaises(ValueError):
                    count({**observed, key: {**observed[key], **update}})
            limits["maxIdentityBytes"] -= 1
            with self.assertRaisesRegex(ValueError, "Identity I/O"):
                count(observed)

    def test_task_inventory_counts_empty_directories_too(self):
        from score_measurement_task import inventory
        with TemporaryDirectory() as root:
            for index in range(160):
                (Path(root) / str(index)).mkdir()
            with self.assertRaisesRegex(ValueError, "Too many"):
                inventory(Path(root))

    def test_task_score_recomputes_a_summary_with_missing_pixels(self):
        from score_measurement_task import check_summary, expected_request
        request = expected_request("ndvi")
        job = dict(request=request, output=dict(shape=[1, 5, 7]))
        project = dict(hashes=dict(graph="graph"))
        values = np.full((1, 5, 7), np.nan, dtype=">f4")
        values[0, 0, 0:2] = [-0.5, 0.25]
        product = dict(name="ndvi", unit="ratio", minimum=-0.5, maximum=0.25, valid=2, invalid=33)
        summary = dict(schemaVersion=1, operation="ndvi", hashes=project["hashes"], products=[product],
                       roi=request["roi"], embeddedSampleBytes=152)
        with TemporaryDirectory() as root:
            path = Path(root)
            np.save(path / "values.npy", values, allow_pickle=False)
            check_summary("ndvi", job, path, project, summary)
            for update in [dict(valid=35), dict(maximum=0), dict(minimum=0), dict(unit="counts")]:
                with self.assertRaisesRegex(ValueError, "Product summary"):
                    check_summary("ndvi", job, path, project, dict(summary, products=[dict(product, **update)]))
            with self.assertRaisesRegex(ValueError, "identify"):
                check_summary("ndvi", job, path, project, dict(summary, hashes={}))

    def test_task_score_refuses_an_altered_source_or_link_before_reading_answers(self):
        from score_measurement_task import check_sources
        with TemporaryDirectory() as root:
            path = Path(root)
            (path / "raman.wdf").write_bytes(bytes(920))
            with self.assertRaisesRegex(ValueError, "input changed"):
                check_sources("raman", path)
            (path / "unexpected").symlink_to("raman.wdf")
            with self.assertRaisesRegex(ValueError, "symlink"):
                check_sources("raman", path)

    def test_range_controls_hash_masks_in_pixel_order(self):
        from measurements import digest
        encoded = bytes.fromhex("3ff800000000000001 000000000000000000 c00000000000000001")
        region = {"values": [1.5, None, -2], "validMask": [True, False, True]}
        self.assertEqual(digest(region), hashlib.sha256(encoded).hexdigest())
        for values in [[1.5, 0, -2], [1.5, None, np.inf], [None, None, -2], [1.5, None]]:
            with self.assertRaises(ValueError):
                digest(dict(region, values=values))

    def test_bcf_digests_include_disjoint_channels_and_original_uint32_counts(self):
        from bcf_measurements import map_digests
        centers = np.arange(2048, dtype=np.float64) / 100
        data = np.zeros((4, 4, 2048), dtype=np.uint32)
        data[:, :, 100] = 70000
        data[:, :, 101] = 3
        data[3, 3, -1] = 27
        result = map_digests(centers, data)
        self.assertEqual(result["single"], hashlib.sha256(struct.pack(">dB", 70000, 1) * 16).hexdigest())
        self.assertEqual(result["pair"], hashlib.sha256(struct.pack(">dB", 70003, 1) * 16).hexdigest())
        distant = struct.pack(">dBdB", 70000, 1, 0, 1) * 15 + struct.pack(">dBdB", 70000, 1, 27, 1)
        self.assertEqual(result["distant"], hashlib.sha256(distant).hexdigest())
        self.assertEqual(result["invalidRatios"], 16)
        self.assertEqual(result["channels"], 28 + 21 + 26 + 11)
        packed = bytes(4 * 48) + struct.pack(">I", 70000) + bytes(4 * 37)
        self.assertEqual(result["samples"], hashlib.sha256(packed * 16).hexdigest())
        with self.assertRaisesRegex(ValueError, "increasing"):
            map_digests(centers[::-1], data)

    def test_stac_offset_is_applied_once_before_cloud_screening(self):
        from stac_control import generate, reference
        with TemporaryDirectory() as root:
            path = Path(root) / "page.json"
            for name, data in generate().items():
                (path.parent / name).write_bytes(data)
            result = reference(path, "sentinel2", "geo")
            first, second = result["analysis"]["windows"]
            raw = first["layers"][0]["values"]
            screened = second["layers"][0]["values"]
            self.assertEqual(sum(v is not None for v in raw), 23)
            self.assertEqual(sum(v is not None for v in screened), 11)
            self.assertIsNone(raw[0])
            self.assertIsNone(raw[19])
            self.assertEqual(raw[1], float(np.float32((2924 - 1307) / (2924 + 1307))))
            self.assertIsNone(screened[1])
            self.assertEqual(result["metadata"]["B08.offset"], 0)
            path.write_bytes(path.read_bytes().replace(b"true", b"false"))
            with self.assertRaisesRegex(ValueError, "control changed"):
                reference(path, "sentinel2", "geo")

    def test_ngff_stack_interprets_metadata_and_checks_physical_padding(self):
        from ome_stack import generate, check_control
        with TemporaryDirectory() as temp:
            root = Path(temp) / "control.zarr"
            generate(root)
            result = check_control(root)
            self.assertEqual(result["regions"][1]["values"][0], 0)
            self.assertEqual(result["regions"][-1]["values"][-1], 12292)
            attrs = root / ".zattrs"
            original = attrs.read_bytes()
            change = json.loads(original)
            change["multiscales"][0]["axes"][1:3] = change["multiscales"][0]["axes"][2:0:-1]
            attrs.write_text(json.dumps(change))
            with self.assertRaisesRegex(ValueError, "NGFF"):
                check_control(root)
            attrs.write_bytes(original)
            corner = root / "0/2/2/1/1"
            corner.write_bytes(corner.read_bytes()[:-1] + bytes([1]))
            with self.assertRaisesRegex(ValueError, "padding"):
                check_control(root)

    def test_native_stack_words_and_sidecar_markers_are_independent_of_display_fill(self):
        from verify_ome_export import check_native_annotations, native_reference
        reference = native_reference("float32")
        self.assertEqual(reference.data[0, 1].tobytes()[:24].hex(),
                         "000000008000000000000001800000017fc000427fa00037")
        self.assertEqual(native_reference("uint16").data[2, 0, 0].tobytes().hex(), "008000ff01000101")
        entries = [dict(name=name, color=color) for name, color in zip("ABC", [-2147483648, 255, 4294967295])]
        depth = dict(type="linear", origin=6, step=-4)
        original = dict(noDataValue="-0", axes=[dict(id="c", entries=entries), dict(id="z", coordinates=depth)])
        receipt = dict(plan=dict(source=original), source=dict(selection=None))
        check_native_annotations(receipt, reference)
        for obj, key, changed in [(original, "noDataValue", 0), (entries[0], "color", 0xFFFFFF),
                                  (depth, "step", 4), (receipt["source"], "selection", {})]:
            saved, obj[key] = obj[key], changed
            with self.assertRaisesRegex(ValueError, "Native marker"):
                check_native_annotations(receipt, reference)
            obj[key] = saved

    def test_export_verifier_checks_native_byte_order_transforms_and_receipt_independently(self):
        from ome_stack import generate
        from verify_ome_export import control_reference, verify, verify_array
        with TemporaryDirectory() as temp:
            root = Path(temp) / "stack"
            generate(root)
            reference = control_reference()
            with self.assertRaisesRegex(ValueError, "storage profile"):
                verify_array(root, reference)
            # Build big-endian storage without using the writer under test.
            manifest = root / "0/.zarray"
            storage = json.loads(manifest.read_bytes())
            storage["dtype"] = ">i2"
            manifest.write_text(json.dumps(storage))
            digests = hashlib.sha256()
            for entry in sorted((root / "0").glob("*/*/*/*")):
                raw = np.frombuffer(entry.read_bytes(), dtype="<i2").byteswap().tobytes()
                entry.write_bytes(raw)
                digests.update(hashlib.sha256(raw).digest())
            attributes = [".zattrs", "0/.zarray", "0/.zattrs"]
            for key in attributes:
                # Emulate the writer's compact, individually sorted JSON files.
                data = json.loads((root / key).read_bytes())
                (root / key).write_text(json.dumps(data, sort_keys=True, separators=(",", ":")))
            encoded = json.dumps({key: json.loads((root / key).read_bytes()) for key in attributes},
                                 sort_keys=True, separators=(",", ":")).encode()
            axes = [dict(id="c", kind="channel", length=3, coordinates=dict(type="linear", origin=0, step=1),
                         entries=[dict(name=name, color=int(rgb, 16)) for name, rgb in reference.channels])]
            for i, name in enumerate("zyx", 1):
                axes.append(dict(id=name, kind="space", length=reference.data.shape[i], unit="micrometer",
                                 coordinates=dict(type="linear", origin=reference.origin[i],
                                                  step=reference.scale[i])))
            for i, axis in enumerate(axes):
                axis["calibration"] = dict(kind="embedded", locator=f"ome:multiscales/0/axes/{i}",
                                           resourceId=".zattrs")
            fields = {"retained": ["dtype", "endianness", "channels", "x", "y", "z", "coordinate transforms",
                                   "x.unit", "y.unit", "z.unit", "axis order", "missing data"],
                      "transformed": ["fill", "display window"], "dropped": ["metadata", "display settings"],
                      "sidecar-only": ["axis names", "component annotations", "calibration", "channel annotations"]}
            receipt = {
                "schemaVersion": 1, "writer": "purejsimage/czyx-v1",
                "metadataSha256": hashlib.sha256(encoded).hexdigest(),
                "fields": [dict(field=name, disposition=status, reason="Test control.")
                           for status, names in fields.items() for name in names],
                "plan": dict(profile="ngff-0.4-zarr-v2-czyx", fidelity="report", source=dict(axes=axes),
                             channelAxis="c", sampleType="int16", dtype=">i2", shape=[3, 3, 7, 11],
                             channels=[dict(label=n, color=c) for n, c in reference.channels],
                             chunks=[1, 1, 4, 6], chunkBytes=48, paddedBytes=1728, digestTableBytes=1152,
                             spaceUnits=reference.units, scale=reference.scale, translation=reference.origin,
                             chunkCount=36, reverseZ=False),
                "source": dict(selection=dict(datasetId="image", reader=dict(id="purejsimage/ome-zarr")),
                               order="czyx-padded-sha256",
                               chunkTableSha256=digests.hexdigest()),
            }
            sidecar = root / "purejsimage.json"
            sidecar.write_text(json.dumps(receipt))
            result = verify(root, reference)
            self.assertEqual((result["samples"], result["probes"]), (693, 6))
            self.assertEqual(result["querySha256"],
                             "9f9c4ca005e0df8a917890ba89b786e9ad57e07a57b2dbd42d2342776b18773b")
            # The native chunks, NGFF metadata and both digests stay intact throughout.
            for obj, key, bad in [(receipt["plan"], "dtype", "<i2"), (receipt["plan"], "chunkBytes", 96),
                                  (receipt["plan"], "chunks", [1, 1, 6, 4]), (axes[2], "unit", "second"),
                                  (axes[1]["coordinates"], "step", -2.5), (axes[0]["entries"][0], "name", "A"),
                                  (axes[-1]["calibration"], "locator", "other"), (receipt, "fields", []),
                                  (receipt["fields"][0], "reason", ""), (receipt["fields"][-2], "disposition", "dropped")]:
                old, obj[key] = obj[key], bad
                sidecar.write_text(json.dumps(receipt))
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "receipt"):
                    verify(root, reference)
                obj[key] = old
            sidecar.write_text(json.dumps(receipt))
            stored = manifest.read_bytes()
            manifest.write_bytes(stored + b"\n")
            with self.assertRaisesRegex(ValueError, "receipt"):
                verify(root, reference)
            manifest.write_bytes(stored)
            receipt["source"]["chunkTableSha256"] = "0" * 64
            sidecar.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, "receipt"):
                verify(root, reference)
            # A bad receipt cannot bypass the independent semantic checks.
            attrs = root / ".zattrs"
            original = attrs.read_bytes()
            info = json.loads(original)
            info["multiscales"][0]["datasets"][0]["coordinateTransformations"].reverse()
            attrs.write_text(json.dumps(info))
            with self.assertRaisesRegex(ValueError, "NGFF"):
                verify(root, reference)
            info = json.loads(original)
            info["omero"]["channels"].reverse()
            attrs.write_text(json.dumps(info))
            with self.assertRaisesRegex(ValueError, "channel identities"):
                verify(root, reference)
            attrs.write_bytes(original)
            corner = root / "0/2/2/1/1"
            chunk = corner.read_bytes()
            for index in (0, -1):
                damaged = bytearray(chunk)
                damaged[index] ^= 1
                corner.write_bytes(damaged)
                with self.assertRaisesRegex(ValueError, "edge padding"):
                    verify(root, reference)
            corner.unlink()
            with self.assertRaisesRegex(ValueError, "Missing"):
                verify(root, reference)

    def test_ndvi_native_check_refuses_a_replaced_product_before_reading_tiles(self):
        from ndvi_measurement import pinned_sources
        catalog = Path(__file__).resolve().parents[1] / "catalog/cases/geo/geo-sentinel2-t10seg-20240625.json"
        primary, = (row for row in json.loads(catalog.read_bytes())["assets"]
                    if row["path"] == "MTD_MSIL2A.xml")
        with TemporaryDirectory() as root:
            path = Path(root) / primary["path"]
            path.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "primary size"):
                pinned_sources(path, False)
            path.write_bytes(bytes(primary["bytes"]))
            with self.assertRaisesRegex(ValueError, "primary digest"):
                pinned_sources(path, True)

    def test_ndvi_subset_calibration_and_odd_class_window(self):
        from ndvi_measurement import Affine, calculate_ndvi, quality_window
        samples = np.array([[[2096, 1857], [0, 1000], [900, 1100]],
                            [[1000, 1200], [1900, 1500], [1200, 1200]]], dtype=">u2")
        raw = calculate_ndvi(samples, [-1000, -1000])
        np.testing.assert_array_equal(raw, np.array([
            [-239 / 1953, np.nan, np.nan], [1, -2 / 7, 0]], dtype="float32"))
        roi = dict(x=2061, y=233, width=3, height=2)
        rect, indices = quality_window(roi, Affine(10, 0, 499980, 0, -10, 4200000))
        self.assertEqual(rect, dict(x=1030, y=116, width=2, height=2))
        classes = np.array([[10, 5], [1, 4]], dtype="uint8")
        screened = calculate_ndvi(samples, [-1000, -1000], classes, indices)
        self.assertTrue(np.isnan(screened[0]).all())
        self.assertTrue(np.isnan(screened[1, 0]))
        np.testing.assert_array_equal(screened[1, 1:], raw[1, 1:])
        classes[1, 1] = 12
        with self.assertRaisesRegex(ValueError, "Invalid SCL"):
            calculate_ndvi(samples, [-1000, -1000], classes, indices)

    def test_bcf_subset_reconstructs_omitted_energy_centers(self):
        from verify_measurement import check_energy_axis, calculate
        axis = dict(length=6, unit="keV", coordinates=dict(type="linear", origin=-0.25, step=0.25))
        indices = np.array([0, 1, 2, 5])
        centers = np.array([-0.25, 0, 0.25, 1])
        request = {"peakA": {"from": -0.25, "to": 0}, "backgroundA": {"from": 0, "to": 0},
                   "peakB": {"from": 0.25, "to": 0.25}, "backgroundB": {"from": 1, "to": 1}}
        check_energy_axis(axis, indices, centers, request)
        with self.assertRaisesRegex(ValueError, "omits"):
            check_energy_axis(axis, indices[1:], centers[1:], request)
        with self.assertRaisesRegex(ValueError, "changes"):
            check_energy_axis(axis, indices, centers + 0.01, request)
        raw = np.array([[[1, 3, 70002, 70000]]], dtype=">u4")
        _, products, valid = calculate(raw, centers, request)
        np.testing.assert_array_equal(products[:, 0, 0], [4, 3, 70002, 70000, -2, 2, -1])
        self.assertTrue(valid.all())

    def test_check_the_saved_arithmetic_even_when_the_samples_are_correct(self):
        from score_measurement_task import expected_request
        from verify_measurement import check_products, members
        request = expected_request("eds-b")
        indices = np.arange(4)
        groups = members(np.array([0.25, 0.375, 0.5, 0.625]), request)
        outputs = [
            dict(name="sumA", kind="window", reduction="sum", unit="counts", indices=[0, 1], **request["peakA"]),
            dict(name="meanA", kind="window", reduction="mean", unit="counts", indices=[2], **request["backgroundA"]),
            dict(name="sumB", kind="window", reduction="sum", unit="counts", indices=[3], **request["peakB"]),
            dict(name="meanB", kind="window", reduction="mean", unit="counts", indices=[1], **request["backgroundB"]),
            dict(name="netA", kind="correction", unit="counts", peak="sumA", background="meanA", peakChannels=2),
            dict(name="netB", kind="correction", unit="counts", peak="sumB", background="meanB", peakChannels=1),
            dict(name="ratio", kind="ratio", unit="1", numerator="netA", denominator="netB"),
        ]
        selection = dict(kind="spectral", inclusion="inclusive-centers", missingSamples=[],
                         invalid="propagate-nodata-nonfinite-zero-divisor", outputs=outputs)
        check_products(selection, request, indices, groups)
        for index, update in [(0, dict(reduction="mean")), (1, dict(indices=[1])), (2, dict(unit="keV")),
                              (4, dict(peakChannels=1)), (6, dict(denominator="netA"))]:
            altered = outputs.copy()
            altered[index] = dict(altered[index], **update)
            with self.assertRaisesRegex(ValueError, "Recorded products"):
                check_products(dict(selection, outputs=altered), request, indices, groups)
        with self.assertRaisesRegex(ValueError, "policy"):
            check_products(dict(selection, invalid="all-valid"), request, indices, groups)

    def test_bcf_sparse_occupancy_differs_from_a_zero_spectrum(self):
        from bcf_measurements import occupancy
        header = struct.pack("<II408x", 2, 3)
        def pixel(x):
            return struct.pack("<I8xH2xHI", x, 1, 0, 0)
        first = header + struct.pack("<I", 3) + pixel(2) + pixel(0) + pixel(1)
        tail = struct.pack("<I", 2) + pixel(2)
        self.assertEqual(occupancy(first + tail + pixel(0), (2, 3)), (1, 1))
        with self.assertRaisesRegex(ValueError, "coordinate"):
            occupancy(first + tail + pixel(2), (2, 3))
        with self.assertRaisesRegex(ValueError, "framing"):
            occupancy(first + tail + pixel(1) + b"X", (2, 3))

    def test_subset_replay_keeps_invalid_products_local(self):
        from verify_measurement import calculate
        centers = np.array([10, 12, 18, 25, 26], dtype=np.float64)
        request = {"peakA": {"from": 10, "to": 12}, "backgroundA": {"from": 12, "to": 12},
                   "peakB": {"from": 18, "to": 18}, "backgroundB": {"from": 25, "to": 26}}
        samples = np.array([[[9, 3, 8, 1, 3], [9, 3, 2, 1, 3],
                             [np.nan, 3, 8, 1, 3]]], dtype=">f4")
        groups, measured, valid = calculate(samples, centers, request)
        self.assertEqual([x.tolist() for x in groups], [[0, 1], [1], [2], [3, 4]])
        np.testing.assert_array_equal(measured[:, 0, 0], [12, 3, 8, 2, 6, 6, 1])
        np.testing.assert_array_equal(np.argwhere(~valid),
                                      [[0, 0, 2], [4, 0, 2], [6, 0, 1], [6, 0, 2]])
        with self.assertRaisesRegex(ValueError, "Unrequested"):
            calculate(samples, np.append(centers, 100), request)

    def test_subset_npy_profile(self):
        import io
        from verify_measurement import read_array
        output = io.BytesIO()
        data = np.arange(6, dtype=">f4").reshape(1, 3, 2)
        np.save(output, data, allow_pickle=False)
        raw = output.getvalue()
        np.testing.assert_array_equal(read_array(raw, data.shape, ">f4"), data)
        for shape, dtype in [((3, 1, 2), ">f4"), (data.shape, "<f4")]:
            with self.assertRaisesRegex(ValueError, "order, shape or type"):
                read_array(raw, shape, dtype)
        for broken in [raw[:-1], raw + b"\0"]:
            with self.assertRaisesRegex(ValueError, "payload size"):
                read_array(broken, data.shape, ">f4")

    def test_hdf5_layouts_and_sparse_chunk(self):
        from hdf5_windows import generate, reference
        with TemporaryDirectory() as root:
            path = Path(root) / "signal.hspy"
            path.write_bytes(generate())
            compressed, plain, sparse, final = reference(path, "hspy", "scientific")["regions"]
            self.assertEqual(compressed["values"], plain["values"])
            self.assertEqual(compressed["validMask"], plain["validMask"])
            self.assertEqual(sparse["values"][-3:], [-23, -23, -23])
            self.assertEqual(final["values"][-1], 400 + 60 - 7 + 700 + 40)
            self.assertEqual(compressed["peakRatio"]["peakA"]["indices"], [2, 3, 4, 5])
            path.write_bytes(path.read_bytes()[:-1])
            with self.assertRaisesRegex(ValueError, "Regenerated HSpy"):
                reference(path, "hspy", "scientific")

    def test_peak_ratio_windows_and_independent_masks(self):
        from measurements import peak_ratio
        centers = np.array([20, 18, 17.5, 14, 11, 10])
        cube = np.array([[[5, 9, 3, 7, 4, 1], [5, 9, 3, 1, 1, 1],
                          [5, -999, 3, 7, 4, 1]]], dtype=np.int16)
        region = peak_ratio("map", [], dict(width=3, height=1), "shift", "cm⁻¹",
                            "counts", centers, cube, [(18, 20), (17.5, 17.5),
                                                       (11, 14), (10, 10)], -999)
        self.assertEqual(region["peakRatio"]["peakA"]["indices"], [0, 1])
        self.assertEqual(region["values"], [14, 3, 11, 1, 8, 9, 8/9, 14, 3, 2, 1, 8, 0, None,
                                            None, 3, 11, 1, None, 9, None])
        self.assertEqual([i for i, v in enumerate(region["validMask"]) if not v], [13, 14, 18, 20])

    def test_explicit_collection_selection(self):
        group = dict(id="sample", caseIds=["a", "b"], exclusions=["a"], selectors=[])
        catalog = dict(cases=[dict(id=k) for k in "abc"], collections=[group])
        self.assertEqual(selected_cases(catalog, collection="sample"), [dict(id="b")])
        self.assertEqual(selected_cases(catalog, case_id="a"), [dict(id="a")])
        with self.assertRaisesRegex(ValueError, "Unknown collection"):
            selected_cases(catalog, collection="unknown")
        group["caseIds"].append("missing")
        with self.assertRaisesRegex(ValueError, "missing"):
            selected_cases(catalog, collection="sample")
        group["selectors"] = [dict(domain="geo")]
        with self.assertRaisesRegex(ValueError, "explicit case IDs"):
            selected_cases(catalog, collection="sample")

    def test_c1_bit_order_and_restart(self):
        # Hand-coded 16 by 8 control. Two 1D rows with runs (4, 12) and (9, 7)
        # followed by three vertical-mode rows each. No corpus asset required.
        block = bytes.fromhex("001d8700128009c005800e83001600270012800c006003001800c0060030")
        starts = np.array([4, 3, 4, 4, 9, 9, 10, 9])
        np.testing.assert_array_equal(unpack_c1(block, 16, 8), np.arange(16) >= starts[:, None])
        with self.assertRaisesRegex(ValueError, "out of range"):
            unpack_c1(block, 2048, 8)

    def test_rpc_native_tag_and_crops(self):
        import tifffile
        image = np.arange(400, dtype=np.uint8).reshape(20, 20)
        tag = [-1., -1., 10., 10., 5., 6., 7., 10., 10., .2, .3, 12.] + [0.] * 80
        for i in [14, 32, 53, 72]:
            tag[i] = 1.
        tag[-1] = 1 / 300
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.tif"
            for order in ("<", ">"):
                tifffile.imwrite(path, image, byteorder=order, extratags=[(50844, "d", 92, tag, False)])
                ref = rpc_reference(path)
                self.assertEqual(ref["metadata"]["rpcTagSha256"],
                                 hashlib.sha256(struct.pack(">92d", *tag)).hexdigest())
                self.assertEqual(ref["regions"][0]["values"], image[7:10, 6:11].ravel().tolist())
                self.assertEqual(ref["regions"][1]["values"], image[18:, 17:].ravel().tolist())
                self.assertEqual(ref["regions"][2]["sha256"], hashlib.sha256(image.tobytes()).hexdigest())
            tifffile.imwrite(path, image)
            with self.assertRaisesRegex(ValueError, "RPC-only"):
                rpc_reference(path)

    def test_zarr_index_order_and_zero_mask(self):
        from containers import unregistered_zarr
        import zarr
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sample.zarr"
            a = zarr.create_array(str(path), shape=(2, 3), chunks=(2, 3), dtype="<i2",
                                  compressors=None, fill_value=0,
                                  attributes={"_ARRAY_DIMENSIONS": ["y", "x"],
                                              "crs": "EPSG:4326", "transform": [10, .5, 0, 20, 0, -.5]})
            a[:] = np.array([[7, 1, -1], [32767, 0, 42]], dtype="<i2")
            _, (full, row, column) = unregistered_zarr(path / "zarr.json")
            self.assertNotIn("pixelToWorld", full)
            self.assertEqual(row["values"], [0, 42])
            self.assertEqual(row["validMask"], [False, True])
            self.assertEqual(column["values"], [-1, 42])
            a.attrs["_ARRAY_DIMENSIONS"] = ["x", "y"]
            with self.assertRaisesRegex(ValueError, "dimensions"):
                unregistered_zarr(path / "zarr.json")

    def test_gtx_node_and_mask(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nodes.gtx"
            path.write_bytes(struct.pack(">4d2i4f", 10, 20, 1, 2, 2, 2, 3, 4, -88.8888, 2))
            _, r = measure(path, "gtx", "geo")
            self.assertEqual(r["pixelRegistration"], "pixel-is-point")
            self.assertEqual(r["pixelToWorld"], [2, 0, 20, 0, -1, 11])
            self.assertEqual(r["noData"], -88.8888)
            self.assertEqual(r["values"], [float(np.float32(-88.8888)), 2, 3, 4])
            self.assertEqual(r["validMask"], [False, True, True, True])

    def test_netcdf_index_dimensions(self):
        from netCDF4 import Dataset
        from containers import netcdf
        with TemporaryDirectory() as directory:
            path = Path(directory) / "indexed.nc"
            with Dataset(path, "w", format="NETCDF3_CLASSIC") as ds:
                for dim, size in (("x", 3), ("y", 2), ("time", 2)):
                    ds.createDimension(dim, size)
                ds.createVariable("time", "i4", ("time",))[:] = [6, 18]
                ds.createVariable("data", "i2", ("x", "y", "time"))[:] = np.arange(12).reshape(3, 2, 2)
            _, r = netcdf(path, "netcdf-classic", pixel_space=True)
            self.assertEqual(r["values"], [1, 5, 9, 3, 7, 11])
            self.assertEqual(r["axes"], [dict(id="x", length=3, coordinateType="index"),
                                         dict(id="y", length=2, coordinateType="index"),
                                         dict(id="time", length=2, coordinateType="lookup", lookup=[6, 18])])
            self.assertNotIn("pixelToWorld", r)
            with Dataset(path, "a") as ds:
                ds.createVariable("x", "f4", ("x",))[:] = [1, 2, 3]
            with self.assertRaisesRegex(ValueError, "two bounded"):
                netcdf(path, "netcdf-classic", pixel_space=True)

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

    def test_wdf_uses_stage_positions_and_checks_the_native_stream(self):
        def block(name, payload):
            return struct.pack("<4sIQ", name, 0, 16 + len(payload)) + payload

        def origin(kind, values):
            return struct.pack("<II16x6d", kind, 5, *values)

        stream = np.arange(12, dtype="<f4").reshape(3, 2, 2)
        y = origin(4, [20, 21, 22, 20, 21, 22])
        x = origin(3, [10, 10, 10, 12, 12, 12])
        data = block(b"DATA", stream.tobytes()) + block(b"XLST", struct.pack("<IIff", 1, 1, 10, 11))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.wdf"
            path.write_bytes(data + block(b"ORGN", struct.pack("<I", 2) + x + y))
            grid, axes = column_major_wdf(path, stream)
            self.assertEqual(grid[:, :, 1].tolist(), [[1, 7], [3, 9], [5, 11]])
            self.assertEqual([a["step"] for a in axes], [2, 1])
            with self.assertRaisesRegex(ValueError, "DATA"):
                column_major_wdf(path, stream[::-1])
            x = origin(3, [10, 12, 10, 12, 10, 12])
            path.write_bytes(data + block(b"ORGN", struct.pack("<I", 2) + x + y))
            with self.assertRaisesRegex(ValueError, "stage records"):
                column_major_wdf(path, stream)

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
