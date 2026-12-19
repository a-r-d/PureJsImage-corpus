"""Independent physical selections. Only the requested samples enter arithmetic."""
import hashlib
from importlib.metadata import version

import numpy as np

from instrument_maps import series, wdf_grid, xy_selection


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


def reference(path, family, domain):
    if family != "wdf" or domain != "scientific":
        raise ValueError("Unknown measurement recipe")
    regions = wdf(path)
    evidence = dict(implementation="numpy", version=version("numpy"),
                    operation="measurements.py", result="success")
    for region in regions:
        if "sha256" in region:
            evidence["canonicalOutputSha256"] = region["sha256"]
    return dict(evidence=evidence, regions=regions)
