"""Verify an embedded native ENVI subset and optionally its original header and data."""
import hashlib
import math
import re
from uuid import uuid4
import warnings

import numpy as np


def read_original(path, role, proof, limit):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular ENVI {role} file")
    if proof["size"] > limit or path.stat().st_size != proof["size"]:
        raise ValueError(f"Unexpected ENVI {role} size")
    with path.open("rb") as stream:
        data = stream.read(proof["size"] + 1)
    if len(data) != proof["size"] or hashlib.sha256(data).hexdigest() != proof["digest"]:
        raise ValueError(f"Original ENVI {role} digest differs")
    return data


def original_samples(source, proofs, job, indices, centers, samples, missing, members):
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.windows import Window

    if source.suffix.lower() != ".hdr":
        raise ValueError("Supply the ENVI .hdr file as the original")
    base = source.with_suffix("")
    candidates = [base.with_name(base.name + suffix) for suffix in ("", ".bin", ".raw", ".img", ".dat")]
    found = [p for p in candidates if p.exists() or p.is_symlink()]
    if len(found) != 1:
        raise ValueError("Expected exactly one ENVI binary companion")
    header = read_original(source, "header", proofs["header"], 1 << 20)
    data = read_original(found[0], "data", proofs["data"], 128 << 20)
    # Give GDAL only the two checked snapshots. No sidecars from the caller's
    # directory can change calibration or provide pixel values.
    key = uuid4().hex
    with (MemoryFile(header, dirname=key, filename="input.hdr"),
          MemoryFile(data, dirname=key, filename="input.bin") as payload,
          warnings.catch_warnings()):
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(payload.name, driver="ENVI") as raster:
            tags = raster.tags(ns="ENVI")
            if tags.get("wavelength_units") != "nm" or "wavelength" not in tags:
                raise ValueError("ENVI header requires wavelength centers in nm")
            selection = job["selection"]
            axis = selection["axis"]
            offset = int(tags.get("header_offset", "0"))
            if (tags["file_type"].lower() != "envi standard" or tags.get("file_compression", "0") != "0" or
                    tags["interleave"].lower() not in ("bip", "bil", "bsq") or
                    tags["byte_order"] not in ("0", "1") or offset < 0 or
                    offset + 2 * raster.width * raster.height * raster.count != len(data) or
                    [raster.width, raster.height] != [a["length"] for a in job["spatialAxes"]] or
                    raster.count != axis["length"] or raster.dtypes[0] != selection["sampleType"] or
                    raster.nodata != missing):
                raise ValueError("ENVI layout, sample type or missing marker differs")
            full = np.array([float(v) for v in tags["wavelength"].strip("{}").split(",")])
            if len(full) != raster.count or not np.isfinite(full).all():
                raise ValueError("Invalid ENVI wavelength table")
            bounds = dict(type="lookup", first=full[0], last=full[-1], minimum=full.min(), maximum=full.max())
            expected = np.unique(np.concatenate(members(full, job["request"])))
            if (axis["coordinates"] != bounds or not np.array_equal(indices, expected)
                    or not np.array_equal(centers, full[expected])):
                raise ValueError("Physical selection differs from the ENVI wavelength table")
            roi = job["request"]["roi"]
            window = Window(roi["x"], roi["y"], roi["width"], roi["height"])
            raw = raster.read((expected + 1).tolist(), window=window)
            if not np.array_equal(raw.transpose(1, 2, 0), samples):
                raise ValueError("Selected ENVI samples differ from the original")


def check_envi(job, identity, indices, centers, samples, source, members):
    selection = job["selection"]
    axis = selection["axis"]
    bounds = axis["coordinates"]
    calibration = dict(kind="sidecar", resourceId="header", locator="wavelength, wavelength units")
    if (axis["kind"] != "spectral" or axis["calibration"] != calibration or
            type(axis["length"]) is not int or axis["length"] < 2 or bounds["type"] != "lookup" or
            not all(math.isfinite(bounds[k]) for k in ("minimum", "maximum", "first", "last")) or
            not bounds["minimum"] <= bounds["first"] <= bounds["maximum"] or
            not bounds["minimum"] <= bounds["last"] <= bounds["maximum"] or
            np.any(centers < bounds["minimum"]) or np.any(centers > bounds["maximum"]) or
            (indices[0] == 0 and centers[0] != bounds["first"]) or
            (indices[-1] == axis["length"] - 1 and centers[-1] != bounds["last"])):
        raise ValueError("Invalid ENVI wavelength calibration")
    for spatial in job["spatialAxes"]:
        if (spatial["kind"] != "space" or spatial["coordinates"] != dict(type="index")
                or spatial.get("unit") is not None or spatial.get("calibration") is not None):
            raise ValueError("Expected ENVI pixel indices")
    markers = selection["missingSamples"]
    limits = np.iinfo(samples.dtype)
    if (not isinstance(markers, list) or len(markers) > 1 or
            any(type(n) is not int or not limits.min <= n <= limits.max for n in markers)):
        raise ValueError("Invalid native ENVI missing marker")
    missing = markers[0] if markers else None
    resources = identity["resources"]
    if identity["kind"] != "scientific-dataset" or [r["id"] for r in resources] != ["data", "header"]:
        raise ValueError("Expected ENVI data and header identities")
    proofs = {r["id"]: r["identity"] for r in resources}
    for proof in proofs.values():
        if (proof["kind"] != "content" or proof["algorithm"] != "sha256" or
                proof["stability"] != "content-addressed" or proof["strength"] != "strong" or
                type(proof["size"]) is not int or proof["size"] < 1 or
                not isinstance(proof["digest"], str) or not re.fullmatch("[0-9a-f]{64}", proof["digest"])):
            raise ValueError("Invalid ENVI content identity")
    costs = job["costs"]
    if (costs["identityBytesPerPass"] != sum(p["size"] for p in proofs.values()) or
            costs["identityPasses"] != 2 or costs["selectedSampleBytes"] != samples.nbytes):
        raise ValueError("ENVI resource or subset byte counts differ")
    if source is not None:
        original_samples(source, proofs, job, indices, centers, samples, missing, members)
    return missing
