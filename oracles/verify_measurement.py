"""Independently recompute a WDF, BCF, ENVI or Sentinel-2 measurement from the NumPy subset."""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import re

import numpy as np

from instrument_maps import linear, wdf_grid


CAPS = {"measurement.json": 1 << 20, "project.json": 1 << 20, "summary.json": 16384,
        "complete.json": 512, "values.npy": (14 << 20) + 256, "mask.npy": 7 * 262144 + 256,
        "classes.npy": 262144 + 256, "samples.npy": (16 << 20) + 256, "preview.bmp": (1 << 20) + 54}
WINDOWS = ("peakA", "backgroundA", "peakB", "backgroundB")
PRODUCTS = ("sumA", "meanA", "sumB", "meanB", "netA", "netB", "ratio")


def version_one(value):
    return type(value) is int and value == 1


def check_compatibility(manifest, project, summary):
    """Check v1 semantics without equating the library version with the calculation."""
    job = manifest["job"]
    graph = project["graph"]
    request = job["request"]
    roi_set = project["roiSet"]
    for name, doc in (("manifest", manifest), ("job", job), ("request", request),
                      ("project", project), ("graph", graph), ("summary", summary),
                      ("ROI set", roi_set), ("ROI", roi_set["rois"][0])):
        if not version_one(doc.get("schemaVersion")):
            raise ValueError(f"Unsupported measurement {name} version")
    if request["operation"] not in ("peak-ratio", "ndvi") or job["reader"]["version"] != "1.0.0":
        raise ValueError("Unsupported measurement operation or reader version")
    identity = project["sourceReferences"][0]["identity"]
    if identity["reader"] != job["reader"] or identity["datasetId"] != request["datasetId"]:
        raise ValueError("Measurement reader or dataset differs from the saved project")
    if (summary["operation"] != request["operation"] or summary["roi"] != request["roi"] or
            summary["hashes"] != project["hashes"]):
        raise ValueError("Measurement summary differs from the request or project")
    if len(graph["nodes"]) != 1:
        raise ValueError("Expected a single measurement operation")
    node, = graph["nodes"]
    operation = node["operation"]
    if (not version_one(operation.get("version")) or
            operation != dict(id="purejsimage.measurements." + request["operation"], version=1)):
        raise ValueError("Unsupported measurement operation version")

    build = project.get("createdWith")
    if (not isinstance(build, dict) or set(build) != {"packageVersion", "buildFingerprint"} or
            not all(isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+:_-]{0,127}", v)
                    for v in build.values())):
        raise ValueError("Invalid measurement producer")
    provider = dict(providerId="purejsimage.measurements.reference", providerVersion=1)
    policy = project.get("providerPolicy")
    if not isinstance(policy, dict) or not version_one(policy.get("providerVersion")):
        raise ValueError("Missing or incompatible measurement provider pin")
    if "buildFingerprint" in policy:
        # NumPy cannot establish that an exact JavaScript provider build ran.
        raise ValueError("Cannot replay a build-specific provider pin independently")
    if policy != dict(mode="pinned", **provider):
        raise ValueError("Unsupported measurement provider")
    producer = manifest.get("implementation")
    if (not isinstance(producer, dict) or not version_one(producer.get("providerVersion")) or
            producer != dict(**build, **provider, implementationVersion="1.0.0")):
        raise ValueError("Inconsistent producer or unsupported measurement implementation")


def payload(root, name, expected=None):
    path = root / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing regular file {name}")
    with path.open("rb") as stream:
        data = stream.read(CAPS[name] + 1)
    if not 0 < len(data) <= CAPS[name]:
        raise ValueError(f"Unexpected size for {name}")
    fingerprint = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    if name != "complete.json" and expected != fingerprint:
        raise ValueError(f"Size or digest mismatch for {name}")
    return data


def read_array(data, expected_shape, expected_dtype):
    # Check the shape before interpreting the payload. Never allow pickles.
    with io.BytesIO(data) as stream:
        if np.lib.format.read_magic(stream) != (1, 0):
            raise ValueError("Expected NPY 1.0")
        shape, fortran, dtype = np.lib.format.read_array_header_1_0(stream)
        if fortran or shape != expected_shape or dtype != np.dtype(expected_dtype):
            raise ValueError("Invalid NPY order, shape or type")
        offset = stream.tell()
    if len(data) - offset != math.prod(shape) * dtype.itemsize:
        raise ValueError("Invalid NPY payload size")
    return np.frombuffer(data, dtype=dtype, offset=offset).reshape(shape)


def members(centers, request):
    groups = []
    for name in WINDOWS:
        lo, hi = request[name]["from"], request[name]["to"]
        if not math.isfinite(lo) or not math.isfinite(hi):
            raise ValueError(f"Nonfinite {name} window")
        chosen = np.flatnonzero((lo <= centers) & (centers <= hi))
        if not len(chosen):
            raise ValueError(f"Empty {name} window")
        groups.append(chosen)
    return groups


def calculate(samples, centers, request, missing=None):
    """Use increasing storage order and double precision for every addition."""
    groups = members(centers, request)
    if np.unique(np.concatenate(groups)).size != len(centers):
        raise ValueError("Unrequested samples in subset")
    terms = []
    for j, channels in enumerate(groups):
        result = np.zeros(samples.shape[:2], dtype=np.float64)
        for k in channels:
            column = samples[:, :, k].astype(np.float64)
            if missing is not None:
                column[column == missing] = np.nan
            result += np.where(np.isfinite(column), column, np.nan)
        if j in (1, 3):
            result /= len(channels)
        terms.append(result)
    a = terms[0] - len(groups[0]) * terms[1]
    b = terms[2] - len(groups[2]) * terms[3]
    ratio = np.full_like(a, np.nan)
    np.divide(a, b, out=ratio, where=np.isfinite(b) & (b != 0))
    planes = np.stack([*terms, a, b, ratio])
    return groups, planes, np.isfinite(planes)


def check_energy_axis(axis, indices, centers, request):
    n = axis["length"]
    calibration = axis["coordinates"]
    if (type(n) is not int or not 0 < n <= 4096 or calibration["type"] != "linear" or
            not math.isfinite(calibration["origin"]) or not math.isfinite(calibration["step"]) or
            calibration["step"] <= 0 or axis["unit"] != "keV"):
        raise ValueError("Invalid BCF energy axis")
    full = calibration["origin"] + calibration["step"] * np.arange(n, dtype=np.float64)
    expected = np.unique(np.concatenate(members(full, request)))
    if not np.array_equal(indices, expected) or not np.array_equal(centers, full[expected]):
        raise ValueError("BCF subset omits or changes a selected energy")


def bcf_grid(source, identity, axis):
    from bcf_measurements import EXPECTED, read_map
    # The specialist reader materializes the full hypermap. Limit it to the
    # verified compact acquisitions, even if a user renamed a local copy.
    cases = Path(__file__).resolve().parents[1] / "catalog/cases/scientific"
    for record in cases.glob("scientific-bcf-*.json"):
        asset = json.loads(record.read_text())["assets"][0]
        if (asset["path"] in EXPECTED and asset["sha256"] == identity["digest"] and
                asset["bytes"] == identity["size"]):
            break
    else:
        raise ValueError("BCF input is outside the pinned reference set")
    header, spectrum, cube, _, omitted = read_map(source, asset["path"])
    if omitted:
        raise ValueError("Cannot verify spatial samples against an incomplete map")
    h, w, n = cube.shape
    calibration = axis["coordinates"]
    if (axis["length"], calibration["origin"], calibration["step"]) != (n, spectrum.offset, spectrum.scale):
        raise ValueError("Original energy calibration differs")
    axes = [linear("x", w, 0, header.x_res, header.units),
            linear("y", h, 0, header.y_res, header.units)]
    energies = spectrum.offset + spectrum.scale * np.arange(n, dtype=np.float64)
    return axes, energies, np.arange(w * h).reshape(h, w), cube.reshape(-1, n)


def check_source(source, project, job, indices, centers, samples):
    identity = project["sourceReferences"][0]["identity"]["resources"][0]["identity"]
    if (identity["kind"] != "content" or identity["algorithm"] != "sha256"
            or source.stat().st_size != identity["size"] or identity["size"] > 128 * 1024**2):
        raise ValueError("Unexpected original source size or identity")
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != identity["digest"]:
            raise ValueError("Original source digest differs")
    if job["reader"]["id"] == "purejsimage/bcf":
        axes, full, points, data = bcf_grid(source, identity, job["selection"]["axis"])
    else:
        axes, full, points, data = wdf_grid(source)
    for original, saved in zip(axes, job["spatialAxes"], strict=True):
        for field in ("id", "unit", "length"):
            if original[field] != saved[field]:
                raise ValueError("Spatial grid differs")
        if any(original[key] != saved["coordinates"][key] for key in ("origin", "step")):
            raise ValueError("Spatial calibration differs")
    request = job["request"]
    expected = np.unique(np.concatenate(members(full, request)))
    if not np.array_equal(expected, indices) or not np.array_equal(full[expected], centers):
        raise ValueError("Physical selection differs from full acquisition")
    roi = request["roi"]
    x, y = roi["x"], roi["y"]
    points = points[y:y + roi["height"], x:x + roi["width"]]
    # Joint advanced indexing avoids reading a complete spectrum per pixel.
    if not np.array_equal(data[points[:, :, None], expected], samples, equal_nan=True):
        raise ValueError("Selected samples differ from native stage positions")


def check_products(selection, request, indices, groups, *, unit="counts", missing=None):
    """Check the saved recipe as well as its seven numerical planes."""
    if (selection["kind"] != "spectral" or selection["inclusion"] != "inclusive-centers"
            or selection["invalid"] != "propagate-nodata-nonfinite-zero-divisor"
            or selection["missingSamples"] != ([] if missing is None else [missing])):
        raise ValueError("Unexpected spectral selection or missing-sample policy")
    expected = []
    for i, (key, group) in enumerate(zip(WINDOWS, groups, strict=True)):
        expected.append(dict(name=PRODUCTS[i], kind="window", unit=unit,
                             reduction="mean" if i % 2 else "sum", indices=indices[group].tolist(),
                             **request[key]))
    for name, peak, background, group in (("netA", "sumA", "meanA", groups[0]),
                                          ("netB", "sumB", "meanB", groups[2])):
        expected.append(dict(name=name, kind="correction", unit=unit, peak=peak,
                             background=background, peakChannels=len(group)))
    expected.append(dict(name="ratio", kind="ratio", unit="1", numerator="netA", denominator="netB"))
    if selection["outputs"] != expected:
        raise ValueError("Recorded products differ from the requested windows or arithmetic")


def verify_spectra(job, project, files, source):
    request = job["request"]
    selection = job["selection"]
    output = job["output"]
    w, h = request["roi"]["width"], request["roi"]["height"]
    reader = job["reader"]["id"]
    profiles = {
        "purejsimage/wdf": ("image", "cm⁻¹", "shift", "counts", {"float32": ">f4"}),
        "purejsimage/bcf": ("map/0", "keV", "energy", "counts", {"uint32": ">u4"}),
        "purejsimage/envi": ("raster", "nm", "channel", None, {"int16": ">i2", "uint16": ">u2"}),
    }
    if reader not in profiles:
        raise ValueError("Expected a calibrated spectral ratio and its ROI")
    dataset, unit, axis, sample_unit, dtypes = profiles[reader]
    if (request["operation"] != "peak-ratio" or selection["sampleUnit"] != sample_unit
            or (request["datasetId"], request["unit"], request["spectralAxis"]) != (dataset, unit, axis)
            or selection["sampleType"] not in dtypes
            or selection["axis"]["unit"] != request["unit"] or selection["axis"]["id"] != request["spectralAxis"]
            or output["sampleType"] != "float64" or output["shape"] != [7, h, w]):
        raise ValueError("Expected a calibrated spectral ratio and its ROI")
    indices = np.asarray(selection["selectedIndices"])
    centers = np.asarray(selection["centers"], dtype=np.float64)
    if (indices.ndim != 1 or indices.dtype.kind != "i" or not 0 < indices.size <= 4096
            or not np.all(np.diff(indices) > 0) or indices[0] < 0 or indices[-1] >= selection["axis"]["length"]
            or centers.shape != indices.shape or not np.isfinite(centers).all()):
        raise ValueError("Invalid spectral selection")
    if reader == "purejsimage/bcf":
        check_energy_axis(selection["axis"], indices, centers, request)
    samples = read_array(files["samples.npy"], (h, w, len(indices)), dtypes[selection["sampleType"]])
    missing = None
    if reader == "purejsimage/envi":
        from envi_measurement import check_envi
        identity = project["sourceReferences"][0]["identity"]
        missing = check_envi(job, identity, indices, centers, samples, source, members)
    elif source is not None:
        check_source(source, project, job, indices, centers, samples)
    groups, measured, valid = calculate(samples, centers, request, missing)
    check_products(selection, request, indices, groups, unit=sample_unit, missing=missing)
    return samples.size, measured, valid, PRODUCTS


def verify(root, source=None):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a local measurement directory")
    for entry in root.iterdir():
        if entry.name not in CAPS:
            raise ValueError("Unexpected measurement file")
    receipt = json.loads(payload(root, "complete.json"))
    manifest = json.loads(payload(root, "measurement.json", receipt["manifest"]))
    if (not version_one(receipt["schemaVersion"]) or not version_one(manifest["schemaVersion"])
            or manifest["profile"] != "purejsimage.measurement"):
        raise ValueError("Unsupported artifact version")
    entries = manifest["files"]
    required = set(CAPS) - {"measurement.json", "complete.json"}
    if "classes.npy" not in entries:
        required.remove("classes.npy")
    if set(entries) != required or {p.name for p in root.iterdir()} != required | {"measurement.json", "complete.json"}:
        raise ValueError("A complete embedded subset is required")
    files = {name: payload(root, name, digest) for name, digest in entries.items()}
    project = json.loads(files["project.json"])
    summary = json.loads(files["summary.json"])
    check_compatibility(manifest, project, summary)
    job = manifest["job"]
    request = job["request"]
    output = job["output"]
    roi = request["roi"]
    geometry = project["roiSet"]["rois"][0]["geometry"]
    if (output["mask"] != "uint8" or output["absoluteTolerance"] != 0 or output["relativeTolerance"] != 0
            or output["axes"] != ["product", "y", "x"] or geometry != dict(kind="rectangle", **roi)
            or job["graphHash"] != project["hashes"]["graph"]):
        raise ValueError("Invalid measurement version, ROI or output contract")
    w, h = roi["width"], roi["height"]
    if not all(type(n) is int and n > 0 for n in (w, h)) or w * h > 262144:
        raise ValueError("Invalid measurement extent")
    for axis, name, span in zip(job["spatialAxes"], ("x", "y"), (w, h), strict=True):
        start = roi[name]
        if (type(start) is not int or start < 0 or axis["id"] != name or
                type(axis["length"]) is not int or start + span > axis["length"]):
            raise ValueError("Region is outside the spatial grid")
    if request["operation"] == "ndvi":
        from ndvi_measurement import verify_ndvi
        size, measured, valid, products = verify_ndvi(job, project, files, read_array, source)
        dtype = ">f4"
    else:
        if "classes.npy" in entries:
            raise ValueError("Unexpected classification cells")
        size, measured, valid, products = verify_spectra(job, project, files, source)
        dtype = ">f8"
    values = read_array(files["values.npy"], measured.shape, dtype)
    mask = read_array(files["mask.npy"], values.shape, "|u1")
    mismatch = (mask != valid) | np.where(valid, values != measured, ~np.isnan(values))
    if mismatch.any():
        k, row, col = np.unravel_index(mismatch.argmax(), mismatch.shape)
        raise ValueError(f"{products[k]} at x={roi['x'] + col}, y={roi['y'] + row}: "
                         f"saved {values[k,row,col]} mask {mask[k,row,col]}, "
                         f"computed {measured[k,row,col]} mask {int(valid[k,row,col])}")
    return dict(numpy=np.__version__, selectedSamples=size, checkedValues=values.size,
                validRatio=int(valid[-1].sum()), invalidRatio=int((~valid[-1]).sum()),
                masksMatched=True, sourceChecked=source is not None, absoluteTolerance=0,
                relativeTolerance=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source", type=Path, help="Also read the original WDF, pinned BCF, ENVI .hdr pair or T10SEG MTD_MSIL2A.xml independently")
    args = parser.parse_args()
    print(json.dumps(verify(args.directory, args.source), sort_keys=True))
