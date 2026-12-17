"""Normalize small native selections from independent array readers."""
import hashlib
import math

import numpy as np


def samples(data, axes, *, dataset=None, components=False, tolerance=None, origin=None):
    """Axes are in NumPy order. A final interleaved component dimension is optional."""
    data = np.asanyarray(data)
    if np.ma.isMaskedArray(data):
        data = data.astype(np.float64).filled(np.nan)
    if data.dtype.names:
        names = data.dtype.names
        if names[:3] != ("R", "G", "B") and not (len(names) == 2 and names[0].startswith("real")):
            raise ValueError(f"Unknown compound fields {names}")
        data = np.stack([data[key] for key in names], axis=-1)
        components = True
    if data.dtype.kind == "c":
        data = np.stack([data.real, data.imag], axis=-1)
        components = True
    if data.dtype.kind == "b":
        data = data.astype(np.uint8)
    shape = data.shape[:-1] if components else data.shape
    if not shape or len(shape) != len(axes) or len(set(axes)) != len(axes) or min(shape) < 1:
        raise ValueError(f"Inconsistent shape {shape} and axes {axes}")
    dims = [dict(id=name, length=int(n)) for name, n in zip(axes, shape, strict=True)]
    series = len(shape) == 1
    width = min(17 if series else 5, shape[-1])
    height = 1 if series else min(3, shape[-2])
    x = (shape[-1] - width) * 2 // 5
    y = 0 if series else (shape[-2] - height) * 3 // 7
    if origin is not None:
        x, y = origin
    indices = tuple(n // 2 for n in shape[:-2])
    plane = data[None] if series else data[indices]
    block = plane[y:y+height, x:x+width]
    # Center on a peak if the usual crop is flat, for example a sparse
    # spectrum. Bound the temporary array used for ignoring masked values.
    if origin is None and plane.size <= 5_000_000 and np.unique(block).size == 1:
        # On an all-masked crop, select the boundary with the first finite value.
        peak_index = np.nanargmax(plane) if np.isfinite(block).any() else np.argmax(np.isfinite(plane))
        peak = np.unravel_index(peak_index, plane.shape)
        left = max(0, min(int(peak[1]) - width // 2, shape[-1] - width))
        top = max(0, min(int(peak[0]) - height // 2, plane.shape[0] - height))
        candidate = plane[top:top+height, left:left+width]
        if np.unique(candidate).size > 1 or not np.isfinite(block).any():
            block, x, y = candidate, left, top
    if not np.isfinite(block).any():
        raise ValueError("No finite samples in selected region")
    if block.size != width * height * (data.shape[-1] if components else 1):
        raise ValueError("Truncated selection")
    fixed = [dict(axisId=axis, index=index) for axis, index in zip(axes[:-2], indices, strict=True)]
    result = dict(axes=dims[::-1], sampleType=data.dtype.name,
                  selection=dict(displayAxes=axes[-2:][::-1], fixedIndices=fixed,
                                 x=x, y=y, width=width, height=height))
    if dataset is not None:
        result["dataset"] = dataset
    if data.dtype.kind not in "iuf" or np.isinf(block).any():
        raise ValueError(f"Unsupported sample encoding {data.dtype}")
    values = block.ravel().tolist()
    if data.dtype.kind in "iu" and any(abs(v) >= 2**53 for v in values):
        payload = block.astype(data.dtype.newbyteorder(">")).tobytes(order="C")
        result["sha256"] = hashlib.sha256(payload).hexdigest()
    else:
        result["values"] = [None if math.isnan(v) else v for v in values]
        if tolerance is not None:
            result["tolerance"] = tolerance
    return result


def indexed(data, **options):
    return samples(data, [f"axis{i}" for i in range(data.ndim)], **options)


def calibration(region, name, *, unit=None, step=None, origin=None):
    axis = next(a for a in region["axes"] if a["id"] == name)
    if unit:
        axis["unit"] = unit
    if step is not None:
        axis["step"] = float(step)
    if origin is not None:
        axis["origin"] = float(origin)
