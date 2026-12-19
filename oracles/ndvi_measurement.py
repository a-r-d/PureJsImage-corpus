"""Independent SAFE NDVI subset verification. Only T10SEG is accepted as an original."""
from pathlib import Path
from xml.etree import ElementTree as ET
import hashlib
import json

import numpy as np
import rasterio
from rasterio import Affine
from rasterio.windows import Window

from optical_analysis import ratio


def quality_window(roi, transform):
    """Find all SCL cells containing a 10 m pixel center, even for odd origins."""
    row, col = np.indices((roi["height"], roi["width"]))
    xy = rasterio.transform.xy(transform, row + roi["y"], col + roi["x"])
    y, x = rasterio.transform.rowcol(transform * Affine.scale(2), *xy)
    top, left = int(y.min()), int(x.min())
    rect = dict(x=left, y=top, width=int(x.max()) + 1 - left, height=int(y.max()) + 1 - top)
    return rect, (y - top, x - left)


def calculate_ndvi(samples, offsets, classes=None, indices=None):
    # Compute with integer numerators. The common quantification factor cancels.
    red, nir = samples.astype(np.int64).transpose(2, 0, 1)
    valid = (red != 0) & (nir != 0)
    if classes is not None:
        if indices is None or np.any(classes > 11):
            raise ValueError("Invalid SCL cells")
        valid &= np.isin(classes[indices].reshape(red.shape), (2, 4, 5, 6, 7, 11))
    values = ratio(nir + offsets[1], red + offsets[0])
    return np.where(valid, values, np.nan).astype("float32")


def pinned_sources(source, screened):
    catalog = Path(__file__).resolve().parents[1] / "catalog/cases/geo/geo-sentinel2-t10seg-20240625.json"
    records = json.loads(catalog.read_bytes())["assets"]
    suffixes = {"primary": "MTD_MSIL2A.xml", "tile": "/MTD_TL.xml",
                "B04": "_B04_10m.jp2", "B08": "_B08_10m.jp2"}
    if screened:
        suffixes["SCL_20m"] = "_SCL_20m.jp2"
    paths = {}
    for key, suffix in suffixes.items():
        expected, = (row for row in records if row["path"].endswith(suffix))
        path = source if key == "primary" else source.parent / expected["path"]
        if path.stat().st_size != expected["bytes"]:
            raise ValueError(f"Unexpected T10SEG {key} size")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected["sha256"]:
                raise ValueError(f"Unexpected T10SEG {key} digest")
        paths[key] = (path, expected)
    return paths


def check_original(source, identity, grid, window, offsets, samples, quality, classes):
    pinned = pinned_sources(source, quality is not None)
    resources = identity["resources"]
    if [r["id"] for r in resources] != sorted(pinned):
        raise ValueError("Incorrect SAFE resources for the selected mask")
    paths = {}
    for ref in resources:
        key = ref["id"]
        path, expected = pinned[key]
        proof = ref["identity"]
        if (proof["kind"] != "content" or proof["algorithm"] != "sha256" or
                proof["size"] != expected["bytes"] or proof["digest"] != expected["sha256"]):
            raise ValueError(f"Expected the pinned T10SEG {key} resource")
        paths[key] = path
    product = ET.parse(paths["primary"])
    declared = {int(n.attrib["band_id"]): int(n.text) for n in product.findall(".//BOA_ADD_OFFSET")}
    if int(product.findtext(".//BOA_QUANTIFICATION_VALUE")) != 10000 or offsets != [declared[3], declared[7]]:
        raise ValueError("SAFE offset or quantification differs")
    base = Affine(*grid["pixelToWorld"])
    for i, key in enumerate(["B04", "B08"] + (["SCL_20m"] if quality else [])):
        factor = 2 if i == 2 else 1
        with rasterio.open(paths[key]) as ds:
            if (ds.crs.to_epsg() != grid["epsg"] or ds.transform != base * Affine.scale(factor)
                    or (ds.width * factor, ds.height * factor) != (grid["width"], grid["height"])):
                raise ValueError(f"{key} georeferencing differs from the artifact")
            actual = ds.read(1, window=quality if i == 2 else window)
            if not np.array_equal(actual, classes if i == 2 else samples[:, :, i]):
                raise ValueError(f"Native samples differ for {key}")


def verify_ndvi(job, project, files, read_array, source):
    selection = job["selection"]
    grid = selection["grid"]
    request = job["request"]
    roi = request["roi"]
    screened = request["maskClouds"]
    w, h = roi["width"], roi["height"]
    identity = project["sourceReferences"][0]["identity"]
    if (job["reader"]["id"] != "purejsimage/geo/sentinel2" or request["datasetId"] != "B04"
            or type(screened) is not bool or identity["reader"] != job["reader"] or identity["datasetId"] != "B04"
            or selection["kind"] != "ndvi" or selection["selectedIndices"] != [3, 7]
            or selection["sampleType"] != "uint16" or selection["outputs"] != [dict(name="ndvi", unit="ratio")]
            or grid["pixelRegistration"] != "pixel-is-area" or job["output"]["sampleType"] != "float32"
            or job["output"]["shape"] != [1, h, w]):
        raise ValueError("Expected a Sentinel-2 NDVI job")
    transform = Affine(*grid["pixelToWorld"])
    window = Window(roi["x"], roi["y"], w, h)
    if (transform.a, transform.b, transform.d, transform.e) != (10, 0, 0, -10):
        raise ValueError("Incorrect SAFE grid")
    if list(rasterio.windows.transform(window, transform))[:6] != selection["regionPixelToWorld"]:
        raise ValueError("Incorrect cropped pixel transform")
    for axis, expected, size, step in zip(job["spatialAxes"], transform * (0.5, 0.5),
                                          ("width", "height"), (10, -10), strict=True):
        if (axis["length"] != grid[size] or axis["unit"] != "m" or
                axis["coordinates"] != dict(type="linear", origin=expected, step=step)):
            raise ValueError("Incorrect pixel center calibration")
    offsets = []
    for band, key in zip(selection["bands"], ["B04", "B08"], strict=True):
        dn = round(10000 * band["offset"])
        if (band["id"] != key or band["noData"] != 0 or band["calibrationApplied"] is not False or
                band["scale"] != 0.0001 or dn / 10000 != band["offset"] or abs(dn) > 65535):
            raise ValueError("Expected raw SAFE samples with integral BOA offsets")
        offsets.append(dn)
    samples = read_array(files["samples.npy"], (h, w, 2), ">u2")
    classes = indices = quality = None
    if screened:
        rect, indices = quality_window(roi, transform)
        if selection["quality"] != dict(id="SCL_20m", roi=rect, excluded=[0, 1, 3, 8, 9, 10]):
            raise ValueError("Incorrect classification window or exclusion list")
        quality = Window(rect["x"], rect["y"], rect["width"], rect["height"])
        classes = read_array(files["classes.npy"], (rect["height"], rect["width"]), "|u1")
    elif selection["quality"] is not None or "classes.npy" in files:
        raise ValueError("Unexpected quality data")
    if source is not None:
        check_original(source, identity, grid, window, offsets, samples, quality, classes)
    measured = calculate_ndvi(samples, offsets, classes, indices)
    valid = np.isfinite(measured)
    return samples.size, measured[None], valid[None], ("ndvi",)
