"""Replay sparse public cloud trees using the upstream Zarr Python implementation."""
from importlib.metadata import version

import numpy as np
import zarr

from selection import samples


def geometry(group, layout):
    horizontal, vertical = ("x", "y") if layout else ("longitude", "latitude")
    x, y = (group[name][:].astype(np.float64) for name in (horizontal, vertical))
    dx, dy = x[1] - x[0], y[1] - y[0]
    np.testing.assert_allclose(x, x[0] + dx * np.arange(x.size), rtol=0, atol=1e-7)
    np.testing.assert_allclose(y, y[0] + dy * np.arange(y.size), rtol=0, atol=1e-7)
    affine = [float(v) for v in (dx, 0, x[0], 0, dy, y[0])]
    if layout:
        for attrs in (layout, group.attrs):
            np.testing.assert_allclose(affine, attrs["spatial:transform"], rtol=0, atol=1e-7)
            if attrs["spatial:shape"] != [y.size, x.size]:
                raise ValueError("Pyramid shape mismatch")
    elif (group[horizontal].attrs["units"], group[vertical].attrs["units"]) != ("degrees_east", "degrees_north"):
        raise ValueError("Missing angular units")
    return affine, (y.size, x.size)


def crops(plane, seam):
    height, width = plane.shape
    valid = np.isfinite(plane)
    if valid[100:103, 120:125].any():
        yield 120, 100
    if seam and valid[seam-1:seam+2, seam-2:seam+3].any():
        yield seam - 2, seam - 1
    if valid[-3:, -5:].any():
        yield width - 5, height - 3
    if not valid.all():
        ys, xs = np.where(valid[:, :-1] != valid[:, 1:])
        if xs.size:
            yield min(width - 5, max(0, int(xs[0]) - 2)), min(height - 3, max(0, int(ys[0]) - 1))


def measure(path, family, domain):
    root = zarr.open_group(path.parent, mode="r", use_consolidated=False)
    pyramid = path.name == "zarr.json"
    radar = pyramid and "vv" in root["r120m"]
    levels = ["r120m", "r360m", "r720m"] if pyramid else [""]
    names = ["vv", "vh"] if radar else ["b04", "b08"] if pyramid else ["2m_temperature"]
    times = range(3) if radar else [None] if pyramid else [701280, 701304]
    layout = {item["asset"]: item for item in root.attrs["multiscales"]["layout"]} if pyramid else {}
    metadata = {"levelAssets": ",".join(levels)} if pyramid else {}
    regions = []
    for level, key in enumerate(levels):
        group = root[key] if key else root
        affine, shape = geometry(group, layout[key] if key else None)
        fields = {}
        if pyramid:
            fields["crs"] = group.attrs["proj:code"]
        if None not in times:
            fields["timeCoordinates"] = ",".join(str(int(group["time"][i])) for i in times)
        for name in names:
            field = group[name]
            fields["unit"] = field.attrs["units"]
            dims = list(field.metadata.dimension_names) if pyramid else field.attrs["_ARRAY_DIMENSIONS"]
            expected = ["time", "y", "x"] if radar else ["y", "x"] if pyramid else ["time", "latitude", "longitude"]
            if dims != expected or field.shape[-2:] != shape or not np.isnan(field.fill_value):
                raise ValueError("Unexpected dimensions or fill")
            for prop, value in fields.items():
                if metadata.setdefault(prop, value) != value:
                    raise ValueError(f"Inconsistent {prop} across levels or fields")
            for i in times:
                # ERA5 has over a million hours. Read only the two pinned time chunks.
                plane = field[i, :, :] if i is not None else field[:, :]
                seam = field.chunks[-1] if field.chunks[-1] < shape[1] else None
                for origin in crops(plane, seam):
                    # Cover each acquisition and each level. Only repeat edge tests on one date.
                    if radar and i != 1 and origin != (120, 100):
                        continue
                    region = samples(plane, ["y", "x"], dataset=name, origin=origin)
                    if i is not None:
                        region["axes"].append(dict(id="time", length=field.shape[0], unit=group["time"].attrs["units"]))
                        region["selection"]["fixedIndices"] = [dict(axisId="time", index=i)]
                    if pyramid:
                        region["selection"]["resolutionLevel"] = level
                    region.update(pixelRegistration="pixel-is-area" if pyramid else "pixel-is-point",
                                  pixelToWorld=affine, noData=None,
                                  validMask=[v is not None for v in region["values"]])
                    regions.append(region)
    evidence = dict(implementation="zarr", version=version("zarr"), operation="cloud_zarr.py", result="success")
    return dict(regions=regions, metadata=metadata, evidence=evidence)
