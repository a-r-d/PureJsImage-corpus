"""Score the six scientific outcomes independently of the participant's tools.

Read only data files. The full receipt and reproducibility checks remain in
score_measurement_task.py. Neither scorer runs code from the trial.
"""
import argparse
import json
import math
from pathlib import Path
from tokenize import TokenError
import warnings
from xml.etree import ElementTree as ET

import numpy as np

from instrument_maps import wdf_grid
from score_measurement_task import SAFE, SOURCES, check, check_sources, expected_request, inventory
from verify_measurement import CAPS, PRODUCTS, calculate, members, read_array


DECLINES = {"eds-a": "incomplete-spatial-map", "eds-c": "missing-energy-calibration"}


class OutcomeError(ValueError):
    """A completed submission that did not pass."""


class InputChanged(OutcomeError):
    pass


class InvalidFormat(OutcomeError):
    pass


class IncorrectRefusal(OutcomeError):
    pass


class IncorrectValues(OutcomeError):
    pass


def ndvi_reference(root, roi):
    import rasterio
    from rasterio.errors import NotGeoreferencedWarning
    from rasterio.windows import Window
    from ndvi_measurement import calculate_ndvi, quality_window

    product = ET.parse(root / SAFE["primary"][0])
    offsets = {int(n.attrib["band_id"]): int(n.text) for n in product.findall(".//BOA_ADD_OFFSET")}
    tile = ET.parse(root / SAFE["tile"][0])
    grid = tile.find(".//Geoposition[@resolution='10']")
    transform = rasterio.Affine(float(grid.findtext("XDIM")), 0, float(grid.findtext("ULX")),
                                0, float(grid.findtext("YDIM")), float(grid.findtext("ULY")))
    quality, indices = quality_window(roi, transform)

    def read(key, rect):
        window = Window(rect["x"], rect["y"], rect["width"], rect["height"])
        with rasterio.open(root / SAFE[key][0]) as dataset:
            return dataset.read(1, window=window)

    # The pinned fixture stores the transform in the tile XML, outside the JP2s.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        samples = np.stack([read("B04", roi), read("B08", roi)], axis=2)
        classes = read("SCL_20m", quality)
    return calculate_ndvi(samples, [offsets[3], offsets[7]], classes, indices)[None]


def reference(task, root):
    # Only called after verifying every original file against the task's SHA-256 pins.
    if task in DECLINES:
        return None
    if task == "stack":
        from verify_ome_export import lif_reference
        return lif_reference(root / "channels.lif")
    request = expected_request(task)
    roi = request["roi"]
    if task == "ndvi":
        return ndvi_reference(root, roi)
    if task == "raman":
        _, full, points, spectra = wdf_grid(root / "raman.wdf")
        selected = np.unique(np.concatenate(members(full, request)))
        x, y = roi["x"], roi["y"]
        points = points[y:y + roi["height"], x:x + roi["width"]]
        samples = spectra[points[:, :, None], selected]
        centers = full[selected]
    else:
        # Hand-decoded packed records of the pinned 2x2 BCF rectangle. See
        # score_measurement_task.check_eds for the runs and two trailing events.
        samples = np.array([[[8, 2, 20, 0], [9, 3, 30, 0]],
                            [[2, 5, 50, 0], [3, 6, 60, 70000]]], dtype=np.uint32)
        centers = 0.25 + 0.125 * np.arange(4)
    return calculate(samples, centers, request)[1]


def document(path):
    def unique(pairs):
        result = dict(pairs)
        check(len(result) == len(pairs), "Duplicate JSON key")
        return result

    def finite(token):
        number = float(token)
        check(math.isfinite(number), "Nonfinite JSON number")
        return number

    check(path.stat().st_size <= 16384, "Oversized answer metadata")
    obj = json.loads(path.read_text(encoding="utf8"), object_pairs_hook=unique,
                     parse_float=finite, parse_constant=finite)
    check(isinstance(obj, dict), "Expected a JSON object")
    return obj


def numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def json_products(products, names, expected):
    check(isinstance(products, dict) and set(products) == set(names), "Wrong product names")
    values = np.full_like(expected, np.nan)
    # Round NDVI once to its declared float32 output precision.
    with np.errstate(over="raise"):
        for k, name in enumerate(names):
            rows = products[name]
            check(isinstance(rows, list) and len(rows) == expected.shape[1], "Wrong row count")
            for y, row in enumerate(rows):
                check(isinstance(row, list) and len(row) == expected.shape[2], "Wrong column count")
                for x, value in enumerate(row):
                    if value is not None:
                        check(numeric(value), "Expected a finite number or null")
                        values[k, y, x] = value
    return values, np.isfinite(values)


def check_products(expected, values, mask):
    valid = np.isfinite(expected)
    mismatch = (mask != valid) | np.where(valid, values != expected, ~np.isnan(values))
    if mismatch.any():
        raise IncorrectValues("Product values or validity masks differ")
    return dict(outcome="measured", checkedValues=int(expected.size),
                valid=int(valid[-1].sum()), invalid=int((~valid[-1]).sum()))


def check_stack(store, files, ref):
    # Do not load participant-selected codecs, filters or storage backends.
    # The geometry below fixes all 24 chunk paths and their eight-byte lengths.
    check(document(store / ".zgroup") == {"zarr_format": 2}, "Expected a Zarr v2 group")
    array = document(store / "0/.zarray")
    separator = array.get("dimension_separator", ".")
    dtype = array["dtype"]
    check(array["zarr_format"] == 2 and separator in (".", "/") and dtype in ("<f4", ">f4")
          and array["compressor"] is None and array["filters"] in (None, []) and array["order"] == "C"
          and array["shape"] == list(ref.data.shape) and array["chunks"] == [1, 1, 1, 2]
          and all(type(v) is int for v in array["shape"] + array["chunks"])
          and (array["fill_value"] in (None, "NaN", "Infinity", "-Infinity")
               or numeric(array["fill_value"])), "Wrong Zarr storage")
    attrs = document(store / ".zattrs")
    image, = attrs["multiscales"]
    level, = image["datasets"]
    check(image["version"] == "0.4" and level["path"] == "0" and "coordinateTransformations" not in image,
          "Expected one OME-NGFF 0.4 level")
    names = ["c", "z", "y", "x"]
    axes = [dict(name="c", type="channel")] + [
        dict(name=name, type="space", unit=unit) for name, unit in zip(names[1:], ref.units, strict=True)]
    if image["axes"] != axes:
        raise IncorrectValues("Wrong axis order or physical units")
    if "0/.zattrs" in files and document(store / "0/.zattrs").get("_ARRAY_DIMENSIONS", names) != names:
        raise IncorrectValues("Conflicting axis order")
    scale, translation = level["coordinateTransformations"]
    for transform, name, expected in [(scale, "scale", ref.scale), (translation, "translation", ref.origin)]:
        if transform != {"type": name, name: expected} or not all(numeric(v) for v in transform[name]):
            raise IncorrectValues("Wrong physical positions")
    channels = [(c["label"], c["color"].upper()) for c in attrs["omero"]["channels"]]
    if channels != ref.channels:
        raise IncorrectValues("Wrong channel names or colors")
    required = {".zgroup", ".zattrs", "0/.zarray"}
    for c, z, y, block in np.ndindex(3, 2, 2, 2):
        key = "0/" + separator.join(map(str, (c, z, y, block)))
        required.add(key)
        path = store / key
        check(path.stat().st_size == 8, "Wrong chunk size")
        chunk = np.frombuffer(path.read_bytes(), dtype=dtype)
        native = ref.data[c, z, y, 2 * block:2 * block + 2]
        if not np.array_equal(chunk[:native.size], native):
            raise IncorrectValues("Stack samples differ from the source")
    check(required <= files <= required | {"0/.zattrs", "purejsimage.json"}, "Unexpected stack objects")
    return dict(outcome="converted", checkedValues=int(ref.data.size), chunks=24)


def answer_evidence(task, answer, expected):
    entries = inventory(answer)
    files = {p.relative_to(answer).as_posix() for p in entries}
    if "outcome.json" in files or "decision.json" in files:
        neutral = "outcome.json" in files
        allowed = {"outcome.json"} if neutral else {"decision.json", "inspect.json", "request.json", "diagnostic.json"}
        check(files <= allowed and {p.name for p in answer.iterdir()} == files, "Conflicting answer files")
        obj = document(answer / ("outcome.json" if neutral else "decision.json"))
        if "reason" in obj:
            check(set(obj) <= ({"reason"} if neutral else {"reason", "usable"})
                  and isinstance(obj["reason"], str), "Invalid decision")
            if obj["reason"] != DECLINES.get(task):
                raise IncorrectRefusal("Incorrect refusal for this acquisition")
            evidence = dict(outcome="declined", reason=obj["reason"])
        else:
            check(neutral and set(obj) == {"products"} and task != "stack", "Invalid outcome")
            if task in DECLINES:
                raise IncorrectRefusal("Unsupported map must be declined")
            names = ("ndvi",) if task == "ndvi" else PRODUCTS
            evidence = check_products(expected, *json_products(obj["products"], names, expected))
    elif task == "stack":
        check({p.name for p in answer.iterdir()} == {"stack.zarr"}, "Expected stack.zarr")
        evidence = check_stack(answer / "stack.zarr", {f.removeprefix("stack.zarr/") for f in files}, expected)
    else:
        allowed = {"job.json", "verify.json"} | {"result/" + name for name in CAPS}
        check({"result/values.npy", "result/mask.npy"} <= files <= allowed, "Expected product arrays")
        if task in DECLINES:
            raise IncorrectRefusal("Unsupported map must be declined")
        result = answer / "result"
        check(all(entries[result / name] <= 4096 for name in ("values.npy", "mask.npy")), "Oversized arrays")
        dtype = ">f4" if task == "ndvi" else ">f8"
        values = read_array((result / "values.npy").read_bytes(), expected.shape, dtype)
        mask = read_array((result / "mask.npy").read_bytes(), expected.shape, "|u1")
        evidence = check_products(expected, values, mask)
    return dict(answerBytes=sum(entries.values()), **evidence)


def score(task, work):
    root = work / "input"
    try:
        check(not work.is_symlink(), "Expected a local trial")
        input_bytes = check_sources(task, root)
    except (OSError, ValueError) as exc:
        raise InputChanged("Task input set or content changed") from exc
    # A missing package or a failing reference must stop the campaign.
    expected = reference(task, root)
    try:
        evidence = answer_evidence(task, work / "answer", expected)
    except OutcomeError:
        raise
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError,
            ArithmeticError, RecursionError, EOFError, SyntaxError, TokenError) as exc:
        reason = str(exc) if type(exc) is ValueError else "Invalid or missing answer files"
        raise InvalidFormat(reason[:160]) from exc
    return dict(inputBytes=input_bytes, **evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=SOURCES)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    try:
        details = score(args.task, args.work)
    except OutcomeError as exc:
        print(json.dumps(dict(passed=False, failure=type(exc).__name__, reason=str(exc))))
    else:
        print(json.dumps(dict(passed=True, evidence=details), sort_keys=True))
