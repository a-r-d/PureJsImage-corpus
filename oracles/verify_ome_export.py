"""Independently check calibrated CZYX exports against pinned LIF or generated samples."""
import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

import numpy as np
import zarr

from microscopy import lif_stack
from ome_stack import CHANNELS, NAMES, ORIGIN, SCALE, stack


@dataclass(frozen=True)
class Reference:
    dataset: str | None
    data: np.ndarray
    units: list[str]
    scale: list[float]
    origin: list[float]
    channels: list[tuple[str, str]]
    reverse_z: bool = False


def control_reference():
    return Reference("image", stack().astype(">i2"), ["micrometer"] * 3, SCALE, ORIGIN, CHANNELS)


def native_reference(kind):
    # Six input planes in C, Z order. Plane p starts at word p and wraps.
    # Rotate unsigned words before viewing them as floats to retain NaN payloads.
    if kind == "uint16":
        words = np.array([0, 65535, 1, 32768, 32767, 128, 255, 256, 257, 4660, 43981, 32769], dtype=">u2")
    elif kind == "float32":
        words = np.array([0, 0x80000000, 1, 0x80000001, 0x7FC00042, 0x7FA00037, 0x7F800000,
                          0xFF800000, 0x3F800000, 0xBF000000, 0x7F7FFFFF, 0xFFC01234], dtype=">u4")
    else:
        raise ValueError("Unknown native sample control")
    data = words[(np.arange(6)[:, None] + np.arange(12)) % 12].reshape(3, 2, 3, 4)
    if kind == "float32":
        data = data.view(">f4")
    return Reference(None, data[:, ::-1], ["nanometer"] * 3, [1, 4, 3, 2], [0, 2, -7, 5],
                     [("A", "FFFFFF"), ("B", "0000FF"), ("C", "FFFFFF")], True)


def check_native_annotations(receipt, reference):
    original = receipt["plan"]["source"]
    axes = {a["id"]: a for a in original["axes"]}
    entries = [dict(name="A", color=-2147483648), dict(name="B", color=255),
               dict(name="C", color=4294967295)]
    marker = "-0" if reference.data.dtype.str == ">f4" else 65535
    if (receipt["source"]["selection"] is not None or original["noDataValue"] != marker
            or axes["c"]["entries"] != entries
            or axes["z"]["coordinates"] != dict(type="linear", origin=6, step=-4)):
        raise ValueError("Native marker, channel colors or original depth calibration changed")


def lif_reference(path):
    # Check the original acquisition before interpreting its first image.
    catalog = Path(__file__).resolve().parents[1] / "catalog/cases/scientific"
    for slug in ("channels-lif", "project007-lif"):
        case = json.loads((catalog / f"scientific-lif-{slug}.json").read_text())
        asset, = case["assets"]
        if asset["bytes"] != path.stat().st_size:
            continue
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        if asset["sha256"] == digest:
            break
    else:
        raise ValueError("Expected the pinned Project007.lif or channels.lif")
    key, data, dims, channels = lif_stack(path, 16 << 20)
    if list(dims) != NAMES[1:]:
        raise ValueError("Expected only Z, Y and X")
    # XML strides already put each channel in the correct plane, including
    # interleaved values where the channel byte offsets are out of sequence.
    labels = [c.findtext("ChannelProperty[Key='DyeName']/Value") for c in channels]
    if any(not label for label in labels):
        raise ValueError("Missing LIF dye name")
    units, scale, origin = [], [1], [0]
    reverse = False
    for name, dim in dims.items():
        count = int(dim.get("NumberOfElements"))
        start, extent = float(dim.get("Origin")), float(dim.get("Length"))
        if extent < 0:
            if name != "z":
                raise ValueError("Only depth may be reversed")
            reverse = True
            start += extent
            data = data[:, ::-1]
        units.append({"m": "meter", "um": "micrometer"}[dim.get("Unit")])
        scale.append(abs(extent) / (count - 1))
        origin.append(start)
    expected = data.astype(data.dtype.newbyteorder(">"), copy=False)
    return Reference(key, expected, units, scale, origin, [(label, "FFFFFF") for label in labels], reverse)


def object_bytes(root, key, limit):
    path = root
    for part in key.split("/"):
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Unexpected link for {key}")
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError(f"Missing or oversized object {key}")
    return path.read_bytes()


def read_metadata(root, reference):
    # Interpret the scale-then-translation profile independently of Zarr Python
    # and of the writer receipt. The upstream schema is checked separately.
    group, attrs, storage, array_attrs = [json.loads(object_bytes(root, key, 1 << 20))
        for key in (".zgroup", ".zattrs", "0/.zarray", "0/.zattrs")]
    image, = attrs["multiscales"]
    level, = image["datasets"]
    axes = [{"name": "c", "type": "channel"}] + [
        dict(name=name, type="space", unit=unit)
        for name, unit in zip(NAMES[1:], reference.units, strict=True)]
    transform = [dict(type="scale", scale=reference.scale),
                 dict(type="translation", translation=reference.origin)]
    if (group != {"zarr_format": 2} or image["version"] != "0.4" or image["axes"] != axes
            or level != {"path": "0", "coordinateTransformations": transform}
            or "coordinateTransformations" in image or array_attrs["_ARRAY_DIMENSIONS"] != NAMES):
        raise ValueError("NGFF axes, units, spacing or translation differ from the source")
    rendered = attrs["omero"]["channels"]
    if [(c["label"], c["color"]) for c in rendered] != reference.channels:
        raise ValueError("OMERO channel identities or colors differ from the source")
    bounds = {"|u1": (0, 255), ">u2": (0, 65535), ">f4": (0, 1), ">i2": (-32768, 32767)}
    low, high = bounds[reference.data.dtype.str]
    if any(c["window"] != dict(min=low, start=low, end=high, max=high) for c in rendered):
        raise ValueError("Unexpected display limits")
    one_c, one_z, height, width = storage["chunks"]
    if ((one_c, one_z) != (1, 1) or
            not all(type(n) is int and 1 <= n <= 1024 for n in (height, width)) or
            storage != dict(zarr_format=2, shape=list(reference.data.shape), dtype=reference.data.dtype.str,
                            chunks=[1, 1, height, width], dimension_separator="/", compressor=None,
                            filters=None, fill_value=0, order="C")):
        raise ValueError("Unexpected Zarr storage profile")
    return height, width

def read_chunks(root, data, height, width):
    # Zarr legitimately synthesizes missing fill chunks. This profile requires
    # every chunk, so check the actual bytes and the out-of-bounds padding too.
    channels, depth, rows, cols = data.shape
    shape = (channels, depth, (rows + height - 1) // height, (cols + width - 1) // width)
    count = int(np.prod(shape))
    if count > 65536:
        raise ValueError("Too many chunks")
    digests = hashlib.sha256()
    tile = np.empty((height, width), dtype=data.dtype)
    for c, z, by, bx in np.ndindex(shape):
        key = f"0/{c}/{z}/{by}/{bx}"
        y, x = by * height, bx * width
        region = data[c, z, y:y+height, x:x+width]
        tile.fill(0)
        tile[:region.shape[0], :region.shape[1]] = region
        raw = object_bytes(root, key, tile.nbytes)
        if raw != tile.tobytes():
            raise ValueError(f"Native values or edge padding disagree at {key}")
        digests.update(hashlib.sha256(raw).digest())
    return count, digests.hexdigest()


def verify_array(root, reference):
    data = reference.data
    height, width = read_metadata(root, reference)
    count, digest = read_chunks(root, data, height, width)
    image = zarr.open_group(str(root), mode="r", zarr_format=2, use_consolidated=False)["0"]
    if image.dtype.str != data.dtype.str or image.shape != data.shape or image.chunks != (1, 1, height, width):
        raise ValueError("Zarr Python reported unexpected dtype, shape or chunks")
    if image[:].tobytes() != data.tobytes():
        raise ValueError("Zarr Python and source samples disagree")
    channels, depth, rows, cols = data.shape
    probes = [(0, 0, 0, 0), (0, depth//2, rows//2, cols//2),
              (channels-1, depth-1, rows-1, cols-1)]
    if width < cols:
        probes.append((channels-1, 0, 0, width-1))
    if height < rows:
        probes.append((0, depth-1, height-1, 0))
    if height < rows and width < cols:
        probes.append((channels//2, depth//2, height-1, width-1))
    for c, z, y, x in probes:
        sl = (c, z, slice(y, y+2), slice(x, x+2))
        if image[sl].tobytes() != data[sl].tobytes():
            raise ValueError(f"Zarr rectangle mismatch at {(c, z, y, x)}")
    return dict(chunks=count, chunkShape=image.chunks, chunkTableSha256=digest, probes=len(probes),
                samples=int(data.size), shape=data.shape, dtype=data.dtype.str)


def query_digest(reference):
    """Pin the same six regions for every output layout, including full-width tiles."""
    data = reference.data
    channels, depth, rows, columns = data.shape
    side, edge = {None: (2, 2), "image": (2, 4), "Scan": (2, 2), "MemBlock_2642": (32, 256)}[reference.dataset]
    center = (edge - side) // 2
    across_x = min(columns - side, edge - side // 2)
    across_y = min(rows - side, edge - side // 2)
    rectangles = [
        (0, 0, 0, 0),
        (1, depth // 2, center, center),
        (2, 0, across_x, 0),
        (channels - 1, depth - 1, 0, across_y),
        (0, depth // 2, across_x, across_y),
        (channels - 1, depth - 1, columns - side, rows - side),
    ]
    digest = hashlib.sha256()
    for c, z, x, y in rectangles:
        digest.update(data[c, z, y:y + side, x:x + side].tobytes())
    return digest.hexdigest()


def check_plan(receipt, reference, report):
    """Check the claims about these five inputs after independently reading the array."""
    plan = receipt["plan"]
    data, count, chunks = reference.data, report["chunks"], report["chunkShape"]
    chunk_bytes = int(np.prod(chunks)) * data.dtype.itemsize
    control = reference.dataset == "image"
    native = reference.dataset is None
    channel = "c" if control or native else "channel"
    expected = dict(profile="ngff-0.4-zarr-v2-czyx", fidelity="report",
                    sampleType=data.dtype.name, dtype=data.dtype.str, shape=list(data.shape),
                    chunks=list(chunks), chunkBytes=chunk_bytes, chunkCount=count,
                    paddedBytes=chunk_bytes * count, digestTableBytes=32 * count,
                    scale=reference.scale, translation=reference.origin, spaceUnits=reference.units,
                    channelAxis=channel, reverseZ=reference.reverse_z,
                    channels=[dict(label=name, color=color) for name, color in reference.channels])
    if (any(plan.get(k) != v for k, v in expected.items()) or
            receipt["source"]["order"] != "czyx-padded-sha256"):
        raise ValueError("Writer receipt contradicts the output layout or channel metadata")

    axes = plan["source"]["axes"]
    if [a["id"] for a in axes] != (NAMES if control else ["x", "y", "z", channel]):
        raise ValueError("Writer receipt changed source axis order")
    by_id = {a["id"]: a for a in axes}
    entries = by_id[channel]["entries"]
    labels = [e["name"] for e in entries]
    if (by_id[channel]["kind"] != "channel" or by_id[channel]["length"] != data.shape[0] or
            labels != [name for name, _ in reference.channels]):
        raise ValueError("Writer receipt changed source channels")
    for i, name in enumerate(NAMES[1:], 1):
        axis, length = by_id[name], data.shape[i]
        origin, step = reference.origin[i], reference.scale[i]
        if name == "z" and reference.reverse_z:
            origin += (length - 1) * step
            step = -step
        unit = reference.units[i - 1]
        if not control:
            unit = {"meter": "m", "micrometer": "um", "nanometer": "nm"}[unit]
        if (axis["kind"] != "space" or axis["length"] != length or axis["unit"] != unit or
                axis["coordinates"] != dict(type="linear", origin=origin, step=step)):
            raise ValueError(f"Writer receipt changed the original {name} calibration")
    if control:
        if ([e["color"] for e in entries] != [int(color, 16) for _, color in reference.channels]
                or by_id[channel]["coordinates"] != dict(type="linear", origin=0, step=1)):
            raise ValueError("Writer receipt changed NGFF channel annotations")
        for i, axis in enumerate(axes):
            if axis["calibration"] != dict(kind="embedded", resourceId=".zattrs",
                                          locator=f"ome:multiscales/0/axes/{i}"):
                raise ValueError("Writer receipt changed NGFF calibration evidence")

    check_decisions(receipt["fields"], reference)


def check_decisions(fields, reference):
    native, control = reference.dataset is None, reference.dataset == "image"
    decisions = {row["field"]: row["disposition"] for row in fields}
    required = {"dtype": "retained", "endianness": "retained", "fill": "transformed",
                "calibration": "retained" if native else "sidecar-only",
                "channels": "retained" if control else "transformed",
                "axis order": "retained" if control else "transformed",
                "x": "retained", "y": "retained", "z": "transformed" if reference.reverse_z else "retained",
                "coordinate transforms": "retained", "display window": "transformed"}
    for name in "xyz":
        required[f"{name}.unit"] = "retained" if control else "transformed"
    if native:
        required.update({"noDataValue": "sidecar-only", "channel colors": "sidecar-only"})
    else:
        required.update({"missing data": "retained", "metadata": "dropped",
                         "axis names": "sidecar-only", "component annotations": "sidecar-only",
                         "channel annotations": "sidecar-only"})
    if control:
        required["display settings"] = "dropped"
    if (len(decisions) != len(fields) or decisions != required or
            any(not isinstance(row["reason"], str) or not row["reason"].strip() for row in fields)):
        raise ValueError("Writer receipt does not explain the expected field decisions")


def verify(root, reference):
    report = verify_array(root, reference)
    # Only compare the sidecar after the independent checks above.
    receipt = json.loads(object_bytes(root, "purejsimage.json", 1 << 20))
    plan, source = receipt["plan"], receipt["source"]
    # Each stored metadata object already has the writer's canonical JSON
    # spelling. Bind those exact bytes without rounding floats in Python.
    keys = (".zattrs", "0/.zarray", "0/.zattrs")
    metadata = b"{" + b",".join(
        json.dumps(key).encode() + b":" + object_bytes(root, key, 1 << 20) for key in keys) + b"}"
    if (receipt["schemaVersion"] != 1 or receipt["writer"] != "purejsimage/czyx-v1"
            or receipt["metadataSha256"] != hashlib.sha256(metadata).hexdigest()
            or source["chunkTableSha256"] != report["chunkTableSha256"]):
        raise ValueError("Writer receipt differs from checked source or stored bytes")
    check_plan(receipt, reference, report)
    if reference.dataset is None:
        check_native_annotations(receipt, reference)
    elif (not isinstance(source["selection"], dict) or source["selection"].get("datasetId") != reference.dataset
          or source["selection"]["reader"]["id"] != (
              "purejsimage/ome-zarr" if reference.dataset == "image" else "purejsimage/lif")
          or "noDataValue" in plan.get("source", {})):
        raise ValueError("Writer receipt differs from checked source or stored bytes")
    elif reference.dataset != "image":
        axes = {a["id"]: a for a in plan["source"]["axes"]}
        for index, name in enumerate("xyz", 1):
            evidence = axes[name]["calibration"]
            if (evidence["kind"] != "embedded" or
                    evidence["locator"] != f"{reference.dataset}/DimID={index}"):
                raise ValueError("Unexpected LIF calibration evidence")
        if reference.reverse_z and [item.get("unit") for item in axes["channel"]["entries"]] != ["V"] * 3:
            raise ValueError("Missing original voltage units")
    return dict(report, dataset=reference.dataset, numpy=np.__version__, zarr=zarr.__version__,
                querySha256=query_digest(reference))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--lif", type=Path)
    sources.add_argument("--control", action="store_true")
    sources.add_argument("--native", choices=["uint16", "float32"])
    args = parser.parse_args()
    if args.native:
        expected = native_reference(args.native)
    else:
        expected = control_reference() if args.control else lif_reference(args.lif)
    print(json.dumps(verify(args.directory, expected), sort_keys=True))
