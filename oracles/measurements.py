"""Independent physical selections. Only the requested samples enter arithmetic."""
import hashlib
import struct
from importlib.metadata import version

import numpy as np

from instrument_maps import series, wdf_grid, xy_selection


def digest(region):
    """Pixel-major binary64 values followed individually by validity bytes."""
    h = hashlib.sha256()
    for value, valid in zip(region["values"], region["validMask"], strict=True):
        if valid != (value is not None) or (valid and not np.isfinite(value)):
            raise ValueError("Inconsistent measurement validity")
        h.update(struct.pack(">dB", value if valid else 0, int(valid)))
    return h.hexdigest()


def peak_ratio(dataset, axes, selection, axis, unit, sample_unit, centers, cube, bounds, missing=None):
    """Last dimension varies over native channels. Retain all seven products and masks."""
    if cube.shape != (selection["height"], selection["width"], len(centers)):
        raise ValueError("Requested window and signal dimensions differ")
    if len(bounds) != 4 or not np.isfinite(centers).all():
        raise ValueError("Expected two peaks, two backgrounds and finite calibration")
    recipe = dict(spectralAxis=axis, unit=unit, sampleUnit=sample_unit)
    results = []
    for name, (lo, hi) in zip(("peakA", "backgroundA", "peakB", "backgroundB"), bounds, strict=True):
        indices = np.flatnonzero((centers >= lo) & (centers <= hi))
        if not len(indices):
            raise ValueError("Empty physical window")
        recipe[name] = {"from": float(lo), "to": float(hi), "indices": indices.tolist(),
                        "centers": centers[indices].tolist()}
        total = np.zeros(cube.shape[:-1], dtype=np.float64)
        for k in indices:
            values = cube[:, :, k].astype(np.float64)
            if missing is not None:
                values[values == missing] = np.nan
            total += values
        if name.startswith("background"):
            total /= len(indices)
        results.append(total)
    a = results[0] - len(recipe["peakA"]["indices"]) * results[1]
    b = results[2] - len(recipe["peakB"]["indices"]) * results[3]
    ratio = np.full_like(a, np.nan)
    np.divide(a, b, out=ratio, where=np.isfinite(b) & (b != 0))
    values = np.stack([*results, a, b, ratio], axis=-1).ravel()
    valid = np.isfinite(values)
    return dict(dataset=dataset, axes=axes, selection=selection, peakRatio=recipe,
                sampleType="float64", noData=None, validMask=valid.tolist(),
                values=[float(v) if ok else None for v, ok in zip(values, valid, strict=True)])


def wdf(path):
    axes, shifts, positions, data = wdf_grid(path)
    h, w = positions.shape
    n = len(shifts)
    if n < 40:
        raise ValueError("Signal is too short for the reference windows")
    # Use the same relative bands on each acquisition, independent of counts.
    bounds = [sorted([shifts[start], shifts[start + count - 1]])
              for start, count in [(n//8, 5), (n//4, 3), (n//2, 7), (3*n//4, 4)]]
    x, y = max(1, w//3), h//5
    pixels = positions[y:y+2, x:x+3]
    region = xy_selection(x, y, pixels.shape[1], pixels.shape[0])
    ratio = peak_ratio("image", axes, region, "shift", "cm⁻¹", "counts", shifts,
                       data[pixels], bounds)
    if path.name == "Delignified_SE-acetylated_map.wdf":
        return [ratio]
    raw = data[positions[0, w - 1], n//5:n//5+7]
    trace = dict(dataset="image", axes=axes + [dict(id="shift", length=n, unit="cm⁻¹")],
                 selection=series("shift", n//5, len(raw), x=w - 1, y=0),
                 sampleType="float32", values=raw.tolist())
    regions = [trace, ratio]
    if path.name == "renishaw_test_streamline.wdf":
        sums = np.zeros(data.shape[0], dtype=np.float64)
        for k in range(100, 164):
            sums += data[:, k]
        value_hash = hashlib.sha256(sums[positions].astype(">f8").tobytes()).hexdigest()
        regions.append(dict(dataset="image", axes=axes, selection=xy_selection(0, 0, w, h),
                            reduction={"spectralAxis": "shift", "reduction": "sum",
                                       "from": float(shifts[100]), "to": float(shifts[163])},
                            sampleType="float64", sha256=value_hash))
    return regions


def instrument_envi(path):
    """Check the two extensionless payloads against their own ENVI fields."""
    import rasterio
    apple = path.name == "square"
    bands, height, width, dtype = (120, 64, 64, "<f4") if apple else (978, 1, 1600, "<u2")
    if path.stat().st_size != bands * height * width * np.dtype(dtype).itemsize:
        raise ValueError("Unexpected raw ENVI size")
    # BSQ and one-line BIL both store a complete X row per band.
    data = np.fromfile(path, dtype=dtype).reshape(bands, height, width)
    with rasterio.open(path) as raster:
        tags = raster.tags(ns="ENVI")
        if (raster.count != bands or raster.shape != (height, width) or
                tags["interleave"] != ("bsq" if apple else "bil") or
                tags["header_offset"] != "0" or tags["byte_order"] != "0" or
                raster.nodata is not None):
            raise ValueError("Unexpected ENVI layout or missing value marker")
        np.testing.assert_array_equal(data, raster.read(), strict=True)
        centers = np.array([float(s) for s in tags["wavelength"].strip("{}").split(",")])
        unit = tags.get("wavelength_units")
    if (len(centers) != bands or not np.all(np.diff(centers) > 0) or
            not np.isfinite(centers).all() or not np.isfinite(data).all()):
        raise ValueError("Expected a finite cube and an increasing coordinate table")
    axes = [dict(id="x", length=width), dict(id="y", length=height)]

    def raw(k, x, y, w, h):
        return dict(dataset="raster", axes=axes + [dict(id="channel", length=bands)],
                    sampleType=data.dtype.name, selection=xy_selection(x, y, w, h, channel=k),
                    values=data[k, y:y+h, x:x+w].ravel().tolist())

    if apple:
        if unit is not None or (centers[0], centers[-1]) != (400, 1000):
            raise ValueError("The apple header must have numeric centers without a unit")
        # This off-center crop includes the negative minimum. Never clip it.
        first = raw(0, 50, 18, 3, 2)
        first["axes"][-1].update(coordinateType="lookup", lookup=centers.tolist())
        first["unavailableWindow"] = {"spectralAxis": "channel", "unit": "nm",
                                      "from": 500, "to": 550}
        return [first, raw(119, 60, 61, 4, 3)]

    if unit != "nm" or (centers[0], centers[-1]) != (379.027, 1000.95):
        raise ValueError("Expected the Headwall dark reference calibration")
    ratio = peak_ratio("raster", axes, xy_selection(1444, 0, 9, 1), "channel", unit, None,
                       centers, data[:, :, 1444:1453].transpose(1, 2, 0),
                       [(442.683, 444.593), (490.425, 491.698),
                        (682.031, 685.214), (996.494, 1000.95)])
    # Cross-check the denominator with integer arithmetic before division.
    zero = 8 * data[476:482, 0, :].sum(axis=0) == 6 * data[970:978, 0, :].sum(axis=0)
    if ratio["validMask"][6::7] != (~zero[1444:1453]).tolist() or not zero[1446]:
        raise ValueError("Dark reference ratio mask changed")
    total = dict(dataset="raster", axes=axes, selection=xy_selection(1597, 0, 3, 1),
                 reduction={"spectralAxis": "channel", "from": 379.027, "to": 1000.95,
                            "reduction": "sum"}, sampleType="float64",
                 values=data[:, 0, -3:].sum(axis=0, dtype=np.uint64).astype(np.float64).tolist())
    return [raw(977, 1595, 0, 5, 1), ratio, total]


def envi(path):
    import rasterio
    with rasterio.open(path.with_suffix(".bin")) as raster:
        tags = raster.tags(ns="ENVI")
        centers = np.array([float(s) for s in tags["wavelength"].strip("{}").split(",")])
        unit = tags.get("wavelength_units")
        data = raster.read()
        if (data.shape != (11, 5, 7) or data.dtype.name != "int16" or
                raster.nodata != -32768 or tags["header_offset"] != "3"):
            raise ValueError("Unexpected signal geometry, marker or header offset")
        np.testing.assert_array_equal(raster.read_masks() != 0, data != -32768)
    axes = [dict(id="x", length=7), dict(id="y", length=5)]
    if unit is None:
        # Centers alone cannot specify a physical unit. Still check the last band.
        return [dict(dataset="raster", sampleType="int16",
                     axes=axes + [dict(id="channel", length=11, coordinateType="lookup",
                                      lookup=centers.tolist())],
                     selection=xy_selection(4, 3, 3, 2, channel=10),
                     values=data[10, 3:, 4:].ravel().tolist(),
                     unavailableWindow={"spectralAxis": "channel", "unit": "nm",
                                        "from": 410.25, "to": 414})]
    if unit != "nm":
        raise ValueError("Unknown wavelength unit")
    region = peak_ratio("raster", axes, xy_selection(2, 1, 4, 3), "channel", unit, None,
                        centers, data[:, 1:4, 2:6].transpose(1, 2, 0),
                        [(410.25, 414), (419, 427.5), (470, 490.25), (505, 540)], -32768)
    for p, value in enumerate(region["values"][6::7]):
        x, y = 2 + p % 4, 1 + p // 4
        expected = None if (x, y) in ((4, 2), (3, 3), (5, 2)) else (34 + 4*x) / (6 + 3*y)
        if value != expected:
            raise ValueError(f"ENVI analytic ratio differs at {(x, y)}")
    return [region]


def reference(path, family, domain):
    if domain != "scientific":
        raise ValueError("Expected a scientific measurement")
    if family == "wdf":
        regions = wdf(path)
    elif family == "envi" and path.name in ("square", "darkReference"):
        regions = instrument_envi(path)
    elif family == "envi" and path.name == "signal.hdr":
        regions = envi(path)
    else:
        raise ValueError("Unknown measurement recipe")
    evidence = dict(implementation="numpy", version=version("numpy"),
                    operation="measurements.py", result="success")
    for region in regions:
        if "sha256" in region:
            evidence["canonicalOutputSha256"] = region["sha256"]
    return dict(evidence=evidence, regions=regions)
