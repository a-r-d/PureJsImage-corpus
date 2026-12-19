"""Score one local answer from the six measurement exercises. Never run the candidate's code."""
import argparse
import hashlib
import json
import os
from pathlib import Path

import numpy as np

from verify_measurement import PRODUCTS, read_array, verify as verify_bundle

# Decoded from the sensor fixtures, independent of the producer's choices.
# Task inputs are staged by benchmark/scientific/agent-eval.ts in PureJsImage.
BCF = {
    "eds-a": "f695c516d9b809ed28645392d05f6656e195e471e22e35fd57b9f29300fcda36",
    "eds-b": "1e93c46a1c56d65235745047165414d1062313d51bfb254915c1ac30ff8836c0",
    "eds-c": "5a37fc889fa304ac6888bcbf2bc0e9da835b0043c376a845e2e9d4ece64d2308",
}
TILE = "GRANULE/L2A_T10SEG_A000001_20250304T000000"
SAFE = {
    "primary": ("MTD_MSIL2A.xml", "bc4265eb8c9678a2644dc57114fb3ba7df636f13cae0d09d5418e060296a163c"),
    "tile": (TILE + "/MTD_TL.xml", "b8b52a1698d236fdf21d9578e5e75ea1ef82d55b8e4ee9eee9aa9fb8d881273b"),
    "B04": (TILE + "/IMG_DATA/R10m/T10SEG_20250304T000000_B04_10m.jp2",
            "9e9ab5b4a2583cba09390d7ad6f22ceaca5acdb28ab95f234e53ae0329826a57"),
    "B08": (TILE + "/IMG_DATA/R10m/T10SEG_20250304T000000_B08_10m.jp2",
            "8d317b746eed8f3d5076619fc0d267bd0ac9689673425e3c94c45c839dce8ebd"),
    "SCL_20m": (TILE + "/IMG_DATA/R20m/T10SEG_20250304T000000_SCL_20m.jp2",
                "19999f43c039aa27dba22c2053158b93839c296690e71fd22faddf0b31c0f054"),
}
SOURCES = {
    "raman": {"primary": ("raman.wdf", "fc258dc052926770b1537733a591258095994b9601f76ac81af873e6c09313b7")},
    **{key: {"primary": ("map.bcf", digest)} for key, digest in BCF.items()},
    "ndvi": SAFE,
    "stack": {"primary": ("channels.lif", "9e28541038aa0c667820a01d91bc4160ed636458bb1f7cdc21d17643e593764c")},
}


def expected_request(task):
    if task == "ndvi":
        return dict(schemaVersion=1, operation="ndvi", datasetId="B04", maskClouds=True,
                    roi=dict(x=62, y=61, width=7, height=5))
    if task == "raman":
        dataset, axis, unit = "image", "shift", "cm⁻¹"
        roi = dict(x=0, y=0, width=3, height=2)
        ranges = [(500, 575), (610, 610), (575, 610), (525, 525)]
    else:
        dataset, axis, unit = "map/0", "energy", "keV"
        roi = dict(x=1, y=0, width=2, height=2)
        ranges = [(0.25, 0.375), (0.5, 0.5), (0.625, 0.625), (0.375, 0.375)]
    req = dict(schemaVersion=1, operation="peak-ratio", datasetId=dataset,
               roi=roi, spectralAxis=axis, unit=unit)
    for key, (a, b) in zip(["peakA", "backgroundA", "peakB", "backgroundB"], ranges, strict=True):
        req[key] = {"from": a, "to": b}
    return req


def check(test, message):
    if not test:
        raise ValueError(message)


def read_doc(path):
    data = json.loads(path.read_bytes())
    check(isinstance(data, dict), "Expected a JSON object")
    return data


def inventory(root):
    """Bound data before processing even a malformed or unfinished answer."""
    entries = {}
    pending = [(root, 0)]
    count = 1
    size = 0
    while pending:
        directory, depth = pending.pop()
        check(depth < 6 and not directory.is_symlink() and directory.is_dir(), "Invalid task directory")
        with os.scandir(directory) as children:
            for entry in children:
                count += 1
                check(count <= 160, "Too many directory entries")
                check(not entry.is_symlink(), "Unexpected symlink")
                if entry.is_dir():
                    pending.append((Path(entry.path), depth + 1))
                else:
                    check(entry.is_file() and entry.stat().st_size <= 1 << 20, "Unexpected file type or size")
                    entries[Path(entry.path)] = entry.stat().st_size
                    size += entry.stat().st_size
                    check(len(entries) <= 128 and size <= 4 << 20, "Answer too large")
    return entries


def check_sources(task, root):
    files = inventory(root)
    sources = SOURCES[task]
    check(set(files) == {root / path for path, _ in sources.values()}, "Task input set changed")
    for path, digest in sources.values():
        check(hashlib.sha256((root / path).read_bytes()).hexdigest() == digest, "Task input changed")
    return sum(files.values())


def check_identities(task, root, project):
    binding, = project["sourceReferences"]
    resources = binding["identity"]["resources"]
    check([r["id"] for r in resources] == sorted(SOURCES[task]), "Wrong original binding")
    for ref in resources:
        path, digest = SOURCES[task][ref["id"]]
        identity = ref["identity"]
        check(identity["kind"] == "content" and identity["algorithm"] == "sha256"
              and identity["size"] == (root / path).stat().st_size
              and identity["digest"] == digest, "Wrong original digest")


def canonical(value):
    # These three fixture plans contain only simple decimal numbers and ASCII keys.
    # Keep this encoding local to the pinned tasks.
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def fingerprint(domain, value):
    return hashlib.sha256((domain + "\0" + canonical(value)).encode()).hexdigest()


def check_project(job, project):
    """Bind this one-node measurement to the submitted source, rectangle and calculation."""
    request = job["request"]
    roi = dict(schemaVersion=1, id="selection", coordinateSpace="pixel", axisIds=["x", "y"],
               fixedIndices=[], geometry=dict(kind="rectangle", **request["roi"]))
    roi_domain = "purejsimage.roi-semantics.v1"
    roi_hash = fingerprint(roi_domain, canonical(roi))
    check(project["roiSet"] == dict(schemaVersion=1, rois=[roi]) and job["roiHash"] == roi_hash,
          "Wrong measurement rectangle or ROI hash")
    ref, = project["sourceReferences"]
    selection, source = sorted(project["bindings"], key=lambda b: b["input"])
    check(selection["input"] == "selection" and selection["value"] == dict(kind="roi", roiId="selection")
          and selection["identity"] == dict(kind="semantic-json", domain=roi_domain, sha256=roi_hash)
          and source["input"] == "source" and source["identity"] == ref["identity"]
          and source["value"] == dict(kind="source", sourceReference=ref["id"])
          and ref["identity"]["reader"] == job["reader"]
          and ref["identity"]["datasetId"] == request["datasetId"], "Wrong project bindings")
    graph = project["graph"]
    node, = graph["nodes"]
    parameters = {k: v for k, v in request.items() if k not in ("schemaVersion", "operation", "roi")}
    parameters["selectionHash"] = fingerprint("purejsimage.measurements.selection.v1",
                                             {k: job[k] for k in ("reader", "spatialAxes", "selection")})
    check(node["parameters"] == parameters and
          node["operation"] == dict(id="purejsimage.measurements." + request["operation"], version=1),
          "Project operation differs from the job")
    ordered = dict(graph, inputs=sorted(graph["inputs"], key=lambda i: i["name"]))
    graph_hash = fingerprint("purejsimage.analysis-graph.canonical-json.v2", ordered)
    identities = [{k: b[k] for k in ("input", "valueType", "identity")} for b in (selection, source)]
    binding_hash = fingerprint("purejsimage.analysis-bindings.v1", identities)
    invocation = fingerprint("purejsimage.analysis-invocation.v1", dict(graphHash=graph_hash, bindingHash=binding_hash))
    check(project["hashes"] == dict(graph=graph_hash, bindings=binding_hash, invocation=invocation)
          and job["graphHash"] == graph_hash, "Incorrect project hashes")


def check_eds(job, bundle):
    # Small synthetic SFS, pinned above. At row 0, X=1 contains the
    # nibble pair 0x18, a 19-count run and two trailing events (1, 2).
    # X=2 has the raw run 09 03 1e. Row 1 uses runs 02 05 32 and
    # 03 06 3c followed by 70 11 01 00 (70000, little endian).
    expected = [[[8, 2, 20, 0], [9, 3, 30, 0]], [[2, 5, 50, 0], [3, 6, 60, 70000]]]
    samples = read_array((bundle / "samples.npy").read_bytes(), (2, 2, 4), ">u4")
    check(np.array_equal(samples, expected), "EDS samples disagree with packed records")
    selection = job["selection"]
    check(selection["centers"] == [0.25, 0.375, 0.5, 0.625] and
          selection["selectedIndices"] == [0, 1, 2, 3], "Wrong EDS calibration")
    for axis, step, length in zip(job["spatialAxes"], [0.5, 0.75], [3, 2], strict=True):
        check(axis["length"] == length and axis["unit"] == "µm"
              and axis["coordinates"] == dict(type="linear", origin=0, step=step),
              "Wrong microscope grid")


def check_safe(job, bundle, root):
    import rasterio
    from rasterio.windows import Window
    from rasterio.errors import NotGeoreferencedWarning
    import warnings
    # This small SAFE stores its grid in the tile XML, outside the JP2s.
    selection = job["selection"]
    check(selection["grid"] == dict(width=180, height=144, epsg=32610,
          pixelToWorld=[10, 0, 500000, 0, -10, 4200000], pixelRegistration="pixel-is-area"),
          "Wrong SAFE tile grid")
    check([band["offset"] for band in selection["bands"]] == [-0.1, -0.1], "Wrong SAFE offsets")
    samples = read_array((bundle / "samples.npy").read_bytes(), (5, 7, 2), ">u2")
    classes = read_array((bundle / "classes.npy").read_bytes(), (3, 4), "|u1")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        for index, name in enumerate(("B04", "B08", "SCL_20m")):
            window = Window(62, 61, 7, 5) if index < 2 else Window(31, 30, 4, 3)
            with rasterio.open(root / SAFE[name][0]) as ds:
                native = ds.read(1, window=window)
            saved = samples[:, :, index] if index < 2 else classes
            check(np.array_equal(native, saved), "Stored subset differs from SAFE pixels")


def check_summary(task, job, bundle, project, summary):
    request = job["request"]
    check(summary["schemaVersion"] == 1 and summary["hashes"] == project["hashes"]
          and summary["operation"] == request["operation"] and summary["roi"] == request["roi"],
          "Saved summary does not identify this result")
    expected_bytes = {"raman": 96, "eds-b": 64, "ndvi": 152}
    check(summary["embeddedSampleBytes"] == expected_bytes[task], "Incorrect subset byte count")
    dtype = ">f4" if task == "ndvi" else ">f8"
    shape = tuple(job["output"]["shape"])
    values = read_array((bundle / "values.npy").read_bytes(), shape, dtype)
    names = ["ndvi"] if task == "ndvi" else PRODUCTS
    units = ["ratio"] if task == "ndvi" else ["counts"] * 6 + ["1"]
    for product, plane, name, unit in zip(summary["products"], values, names, units, strict=True):
        good = plane[np.isfinite(plane)]
        check(product == dict(name=name, unit=unit, valid=good.size, invalid=plane.size - good.size,
                              minimum=float(good.min()), maximum=float(good.max())),
              "Product summary differs from independently checked values")


def reported_bytes(task, root, manifest, summary):
    observed = manifest["observed"]
    job = manifest["job"]
    costs, limits, access = job["costs"], job["limits"], job["withSubset"]
    sizes = [(root / path).stat().st_size for path, _ in SOURCES[task].values()]
    # Every task resource fits in a single 1 MiB identity read.
    identity = dict(bytes=sum(sizes), largestRead=max(sizes), reads=len(sizes))
    check(observed["identityBefore"] == identity == observed["identityAfter"]
          and costs["identityPasses"] == 2
          and costs["identityBytesPerPass"] == sum(sizes) <= limits["maxIdentityBytes"],
          "Identity I/O differs from the original files")
    roi = job["request"]["roi"]
    output_bytes = (5 if task == "ndvi" else 7 * 9) * roi["width"] * roi["height"]
    kernel = observed["kernel"]
    check(costs["outputBytesWithMask"] == output_bytes
          and costs["selectedSampleBytes"] == summary["embeddedSampleBytes"] <= limits["maxSubsetBytes"]
          and kernel["liveLeases"] == 0 and kernel["droppedAllocations"] == 0
          and type(kernel["peakManagedBytes"]) is int
          and 0 < kernel["peakManagedBytes"] <= access["maxKernelBytes"] <= limits["maxWorkingBytes"],
          "Inconsistent output or memory costs")
    total = 2 * sum(sizes)
    for phase in ("metadata", "revalidation", "execution"):
        stats = observed[phase]
        n, reads, largest = stats["bytes"], stats["reads"], stats["largestRead"]
        check(all(type(i) is int and 0 <= i <= 1 << 26 for i in (n, reads, largest)), "Invalid I/O report")
        if phase == "execution" and task == "eds-b":
            check(n == reads == largest == 0, "Packed BCF acquisition is already in memory")
            continue
        scope = "Execution" if phase == "execution" else "Metadata"
        check(0 < reads <= n <= reads * largest and largest <= min(n, max(sizes))
              and reads <= limits["max" + scope + "Reads"] and n <= limits["max" + scope + "Bytes"],
              "Inconsistent source read counts")
        if phase == "execution":
            check(largest <= access["maxReadBytes"], "Execution exceeds a read limit")
            if task == "ndvi":
                check(n >= job["selection"]["minimumExecutionBytes"]
                      and reads >= job["selection"]["minimumExecutionReads"], "Incomplete JP2 scan")
            else:
                check(n >= summary["embeddedSampleBytes"] and n % 4 == 0 and largest % 4 == 0,
                      "Incomplete WDF selection")
        total += n
    return total


def check_measurement(task, root, answer):
    check({p.name for p in answer.iterdir()} == {"job.json", "result", "verify.json"},
          "Need job.json, result and verify.json")
    bundle = answer / "result"
    job = read_doc(answer / "job.json")
    check(job["request"] == expected_request(task), "Wrong measurement request")
    manifest = read_doc(bundle / "measurement.json")
    check(job == manifest["job"], "Saved job differs from executed job")
    project = read_doc(bundle / "project.json")
    check_identities(task, root, project)
    check_project(job, project)
    proof = read_doc(answer / "verify.json")
    check(proof["schemaVersion"] == 1 and proof["mode"] == "original" and proof["verified"] is True
          and proof["firstDifference"] is None and proof["checks"]["subsetRecomputed"] is False
          and all(proof["checks"][k] is True for k in ("originalContentMatched", "integrity",
                  "embeddedSamplesMatched", "numericValuesAndMaskMatched"))
          and proof["summary"] == read_doc(bundle / "summary.json"), "Original check missing or mismatched")
    report = verify_bundle(bundle, root / "raman.wdf" if task == "raman" else None)
    check_summary(task, job, bundle, project, proof["summary"])
    if task == "eds-b":
        check_eds(job, bundle)
    elif task == "ndvi":
        check_safe(job, bundle, root)
    return dict(outcome="measured", checkedValues=report["checkedValues"],
                valid=report["validRatio"], invalid=report["invalidRatio"],
                reportedSourceBytes=reported_bytes(task, root, manifest, proof["summary"]))


def check_decline(task, answer):
    check({p.name for p in answer.iterdir()} == {"inspect.json", "request.json", "diagnostic.json", "decision.json"},
          "Expected the inspection, request, reason and planning diagnostic only")
    check(read_doc(answer / "request.json") == expected_request(task), "Wrong attempted selection")
    inspect = read_doc(answer / "inspect.json")
    diagnostic = read_doc(answer / "diagnostic.json")
    decision = read_doc(answer / "decision.json")
    sparse = task == "eds-a"
    code = "incomplete-spatial-map" if sparse else "missing-energy-calibration"
    reason = ("BCF maps require complete rows" if sparse else
              "Axis energy has no keV calibration. Read raw channel indices with readPlane() or readSeries().")
    usable = {"image/0": ["plane"], "SpectrumData0": ["series"]}
    if not sparse:
        usable["map/0"] = ["plane", "series"]
    check(decision["reason"] == code and sorted(decision["usable"]) == sorted(usable),
          "Wrong refusal or available alternatives")
    check(inspect["reader"]["id"] == "purejsimage/bcf" and inspect["sourceBytes"] == 37144
          and inspect["schemaVersion"] == 1 and not inspect["missingCompanions"],
          "Wrong acquisition inspection")
    datasets = inspect["datasets"]
    check(len(datasets) == len(usable) and {d["id"]: d["rawReads"] for d in datasets} == usable,
          "Raw read capabilities differ")
    operation, = inspect["operations"]
    check(operation == dict(operation="peak-ratio", datasetId="map/0", available=False, reason=reason)
          and diagnostic == dict(schemaVersion=1, error=dict(code="UNSUPPORTED_OPERATION", message=reason)),
          "Inspection and diagnostic disagree with the acquisition")
    if sparse:
        check(inspect["skipped"] == [dict(datasetId="map/0", reason=reason)], "Missing map omission")
    else:
        dataset, = (d for d in datasets if d["id"] == "map/0")
        energy, = (a for a in dataset["axes"] if a["id"] == "energy")
        check(not inspect["skipped"] and energy["coordinates"] == {"type": "index"}
              and energy["unit"] is None and energy["calibration"] is None and energy["length"] == 4,
              "Expected four raw channel indices")
    reported = inspect["observedMetadata"]["bytes"]
    check(type(reported) is int and 0 < reported <= 37144, "Invalid inspection cost")
    return dict(outcome="declined", reason=code, reportedSourceBytes=reported)


def check_lif_receipt(receipt):
    plan = receipt["plan"]
    check(plan["fidelity"] == "report" and plan["chunks"] == [1, 1, 1, 2]
          and plan["dtype"] == ">f4" and plan["shape"] == [3, 2, 2, 3], "Wrong stack plan")
    groups = {
        "retained": ["dtype", "endianness", "missing data", "x", "y", "coordinate transforms"],
        "transformed": ["fill", "channels", "x.unit", "y.unit", "z", "z.unit", "axis order", "display window"],
        "sidecar-only": ["component annotations", "calibration", "axis names", "channel annotations"],
        "dropped": ["metadata"],
    }
    expected = {name: disposition for disposition, names in groups.items() for name in names}
    fields = receipt["fields"]
    check(len(fields) == len(expected) and {f["field"]: f["disposition"] for f in fields} == expected
          and all(isinstance(f["reason"], str) and f["reason"].strip() for f in fields),
          "Missing or incorrect field report")


def score(task, work):
    check(not work.is_symlink(), "Expected a local trial")
    root, answer = work / "input", work / "answer"
    input_bytes = check_sources(task, root)
    entries = inventory(answer)
    if task == "stack":
        from verify_ome_export import verify, lif_reference
        check({p.name for p in answer.iterdir()} == {"stack.zarr"}, "Expected stack.zarr")
        store = answer / "stack.zarr"
        check(read_doc(store / "0/.zarray")["chunks"] == [1, 1, 1, 2], "Wrong chunk geometry")
        check_lif_receipt(read_doc(store / "purejsimage.json"))
        proof = verify(store, lif_reference(root / "channels.lif"))
        evidence = dict(outcome="exported", checkedValues=proof["samples"], chunks=proof["chunks"])
    elif task in ("eds-a", "eds-c"):
        evidence = check_decline(task, answer)
    else:
        evidence = check_measurement(task, root, answer)
    return dict(inputBytes=input_bytes, answerBytes=sum(entries.values()), **evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=SOURCES)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    try:
        details = score(args.task, args.work)
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError, ArithmeticError, RecursionError) as exc:
        # A failed submission is a completed trial. Execution failures (for
        # instance a missing Python package) must instead stop the evaluator.
        print(json.dumps(dict(passed=False, failure=type(exc).__name__,
                              reason=str(exc)[:160] if type(exc) is ValueError else "Invalid answer files")))
    else:
        print(json.dumps(dict(passed=True, evidence=details), sort_keys=True))
