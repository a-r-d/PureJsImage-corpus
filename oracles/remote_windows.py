"""Offline numerical controls for repeated range reads. No network or library code."""
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

from instrument_maps import wdf_grid, xy_selection
from measurements import peak_ratio

MAPS = {
    "streamline": "scientific/wdf/renishaw-renishaw-test-streamline-wdf",
    "wood": "scientific/wdf/wood-delignified-se-acetylated",
}


def digest(region):
    """Pixel-major binary64 values followed individually by validity bytes."""
    h = hashlib.sha256()
    for value, valid in zip(region["values"], region["validMask"], strict=True):
        if valid != (value is not None) or (valid and not np.isfinite(value)):
            raise ValueError("Inconsistent measurement validity")
        h.update(struct.pack(">dB", value if valid else 0, valid))
    return h.hexdigest()


def measure(case, root):
    asset, = case["assets"]
    path = root / asset["path"]
    with path.open("rb") as f:
        if (path.stat().st_size != asset["bytes"] or
                hashlib.file_digest(f, "sha256").hexdigest() != asset["sha256"]):
            raise ValueError("WDF input mismatch")
    saved, = (r for r in case["expected"]["comparison"]["regions"] if "peakRatio" in r)
    recipe = saved["peakRatio"]
    names = ("peakA", "backgroundA", "peakB", "backgroundB")
    bounds = [(recipe[name]["from"], recipe[name]["to"]) for name in names]
    axes, centers, positions, spectra = wdf_grid(path)
    h, w = positions.shape
    crops = {"start": (2, 3, 16, 19), "pan": (11, 12, 16, 19),
             "jump": (w-16, h-19, 16, 19), "point": (4, 5, 1, 1)}
    hashes = {}
    for name, (x, y, width, height) in crops.items():
        ids = positions[y:y+height, x:x+width]
        region = peak_ratio("image", axes, xy_selection(x, y, width, height), "shift",
                            "cm⁻¹", "counts", centers, spectra[ids], bounds)
        if region["peakRatio"] != recipe:
            raise ValueError("Window calibration changed")
        hashes[name] = digest(region)
    return dict(input=asset["sha256"], bounds=bounds,
                counts=[len(recipe[name]["indices"]) for name in names],
                crops=crops, hashes=hashes)


if __name__ == "__main__":
    cases = json.loads(Path("generated/catalog.json").read_text())["cases"]
    results = {}
    for name, key in MAPS.items():
        case, = (c for c in cases if c["id"] == key)
        results[name] = measure(case, Path(".cache/materialized") / key)
    print(json.dumps({"numpy": np.__version__, "maps": results}, indent=2))
