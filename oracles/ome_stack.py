"""Generate and independently interpret one calibrated NGFF 0.4 image on Zarr v2."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import zarr


SHAPE = (3, 3, 7, 11)
CHUNKS = (1, 1, 4, 6)
NAMES = ["c", "z", "y", "x"]
SCALE = [1, 2.5, 0.75, 0.25]
ORIGIN = [0, -7.5, 12.125, -0.25]
CHANNELS = [("Violet", "7E57C2"), ("Green", "388E3C"), ("Amber", "FFB300")]
SELECTIONS = [
    # Channel, depth, left, top, width, height.
    (0, 0, 0, 0, 3, 2),
    (1, 1, 0, 0, 3, 2),  # The first sample is a real zero.
    (1, 0, 2, 1, 3, 2),
    (2, 1, 5, 3, 3, 2),  # Cross both source chunk seams.
    (0, 2, 7, 5, 4, 2),
    (2, 2, 9, 4, 2, 3),
]


def stack():
    c, z, y, x = np.indices(SHAPE)
    return (10000 * c + 2000 * z + 37 * y + 7 * x - 12000).astype("<i2")


def generate(root):
    group = zarr.open_group(str(root), mode="w-", zarr_format=2)
    axes = [dict(name="c", type="channel")] + [
        dict(name=name, type="space", unit="micrometer") for name in NAMES[1:]]
    transforms = [dict(type="scale", scale=SCALE), dict(type="translation", translation=ORIGIN)]
    group.attrs["multiscales"] = [dict(version="0.4", axes=axes,
                                       datasets=[dict(path="0", coordinateTransformations=transforms)])]
    group.attrs["omero"] = dict(channels=[dict(
        label=name, color=color, window=dict(min=-32768, max=32767, start=-32768, end=32767))
        for name, color in CHANNELS])
    group.create_array("0", data=stack(), chunks=CHUNKS, filters=None, compressors=None,
                       fill_value=0, order="C", attributes=dict(_ARRAY_DIMENSIONS=NAMES),
                       chunk_key_encoding={"name": "v2", "configuration": {"separator": "/"}})
    # Canonical JSON keeps replay independent of the serializer's indentation
    # and dictionary insertion order. Leave the native chunks untouched.
    for name in (".zgroup", ".zattrs", "0/.zarray", "0/.zattrs"):
        path = root / name
        canonical = json.dumps(json.loads(path.read_bytes()), sort_keys=True, separators=(",", ":"))
        path.write_bytes((canonical + "\n").encode("utf8"))


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def check_control(root):
    expected = stack()
    group = zarr.open_group(str(root), mode="r", zarr_format=2)
    image, = group.attrs["multiscales"]
    level, = image["datasets"]
    axes = image["axes"]
    scale, translation = level["coordinateTransformations"]
    channels = [(c["label"], c["color"]) for c in group.attrs["omero"]["channels"]]
    if (image["version"] != "0.4" or level["path"] != "0" or
            [a["name"] for a in axes] != NAMES or [a["type"] for a in axes] != ["channel"] + ["space"] * 3 or
            [a["unit"] for a in axes[1:]] != ["micrometer"] * 3 or
            scale != dict(type="scale", scale=SCALE) or translation != dict(type="translation", translation=ORIGIN)
            or channels != CHANNELS):
        raise ValueError("NGFF channel, axis or transform mismatch")
    array = group[level["path"]]
    if (array.shape != SHAPE or array.chunks != CHUNKS or array.dtype.str != "<i2"
            or array.attrs["_ARRAY_DIMENSIONS"] != NAMES or not np.array_equal(array[:], expected)):
        raise ValueError("Zarr CZYX array mismatch")
    # Independently inspect all physical chunks, including out-of-array padding.
    for c, z, row, col in np.ndindex(3, 3, 2, 2):
        raw = root / f"0/{c}/{z}/{row}/{col}"
        block = np.fromfile(raw, dtype="<i2").reshape(CHUNKS[-2:])
        padded = np.zeros_like(block)
        crop = expected[c, z, 4*row:4*row+4, 6*col:6*col+6]
        padded[:crop.shape[0], :crop.shape[1]] = crop
        if not np.array_equal(padded, block):
            raise ValueError("Native edge samples or padding differ")
    regions = []
    for c, z, x, y, width, height in SELECTIONS:
        values = array[c, z, y:y+height, x:x+width]
        region_axes = []
        for i in (3, 2, 1, 0):
            axis = dict(id=NAMES[i], length=SHAPE[i], coordinateType="linear",
                        step=SCALE[i], origin=ORIGIN[i])
            if i:
                axis["unit"] = axes[i]["unit"]
            region_axes.append(axis)
        selection = dict(x=x, y=y, width=width, height=height, displayAxes=["x", "y"],
                         fixedIndices=[dict(axisId="c", index=c), dict(axisId="z", index=z)])
        regions.append(dict(selection=selection, axes=region_axes, sampleType="int16",
                            values=values.ravel().tolist()))
    metadata = dict(ngffAxes=",".join(NAMES), ngffVersion="0.4",
                    ngffChannels=",".join(label for label, _ in channels),
                    ngffColors=",".join(rgb for _, rgb in channels))
    return dict(regions=regions, metadata=metadata, evidence=dict(
        implementation="zarr", version=zarr.__version__, operation="ome_stack.py", result="success",
        canonicalOutputSha256=hashlib.sha256(expected.tobytes()).hexdigest(),
        notes=f"NumPy {np.__version__}. Full CZYX little-endian int16, excluding storage padding."))


def reference(path, family, domain):
    if (path.name, family, domain) != (".zgroup", "ome-zarr", "scientific"):
        raise ValueError("Expected the calibrated CZYX control")
    with TemporaryDirectory() as temp:
        generated = Path(temp) / "control.zarr"
        generate(generated)
        for name, expected in files(generated).items():
            candidate = path.parent / name
            if candidate.stat().st_size != len(expected) or candidate.read_bytes() != expected:
                raise ValueError(f"Generated NGFF control changed at {name}")
    return check_control(path.parent)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    generate(args.directory)
    print(json.dumps(reference(args.directory / ".zgroup", "ome-zarr", "scientific")))
