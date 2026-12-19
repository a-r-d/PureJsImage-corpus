"""Independent checks of native WDF stage order and Velox detector streams."""
import hashlib
import json
import struct
from importlib.metadata import version

import numpy as np


def xy_selection(x, y, width, height, **fixed):
    return dict(displayAxes=["x", "y"], x=x, y=y, width=width, height=height,
                fixedIndices=[dict(axisId=k, index=v) for k, v in fixed.items()])


def series(axis, start, length, **fixed):
    return dict(displayAxes=[axis], x=start, y=0, width=length, height=1,
                fixedIndices=[dict(axisId=k, index=v) for k, v in fixed.items()])


def linear(axis, length, origin, step, unit):
    return dict(id=axis, length=length, coordinateType="linear",
                origin=float(origin), step=float(step), unit=unit)


def wdf_grid(path):
    """Place storage offsets by ORGN alone, then check the WMAP prediction."""
    size = path.stat().st_size
    if size > 128 * 1024**2:
        raise ValueError("WDF exceeds the reference recipe limit")
    blocks = {}
    with path.open("rb") as f:
        while f.tell() < size:
            start = f.tell()
            name, _, length = struct.unpack("<4sIQ", f.read(16))
            if length < 16 or start + length > size:
                raise ValueError("Unexpected WDF block extent")
            if name in (b"WDF1", b"DATA", b"WMAP", b"ORGN", b"XLST"):
                if name in blocks:
                    raise ValueError("Ambiguous WDF block")
                blocks[name] = (f.tell(), length - 16)
            f.seek(start + length)
        if blocks[b"WDF1"] != (16, 496):
            raise ValueError("Expected a WDF1 header")
        f.seek(60)
        bands, capacity, points = struct.unpack("<IQQ", f.read(20))
        if (not 1 <= bands <= 65536 or not 1 <= points <= 4194304 or capacity != points
                or blocks[b"DATA"][1] != 4 * points * bands):
            raise ValueError("Unexpected WDF dimensions")
        f.seek(blocks[b"WMAP"][0])
        flag, _, x0, y0, _, dx, dy, _, w, h, depth, _ = struct.unpack("<II6f4I", f.read(48))
        if flag not in (0, 2) or w * h != points or depth != 1 or min(w, h) < 2:
            raise ValueError("Expected a complete XY acquisition")
        f.seek(blocks[b"XLST"][0])
        axis, unit = struct.unpack("<II", f.read(8))
        if axis != 1 or unit not in (1, 3) or blocks[b"XLST"][1] != 8 + 4 * bands:
            raise ValueError("Expected Raman shifts or wavelengths")
        shifts = np.fromfile(f, dtype="<f4", count=bands).astype(np.float64)
        if unit == 3:
            f.seek(156)
            laser, = struct.unpack("<f", f.read(4))
            if not np.isfinite(laser) or laser <= 0 or np.any(shifts <= 0):
                raise ValueError("Invalid wavelength calibration")
            # Incident wavenumber less the detected wavenumber in cm^-1.
            shifts = laser - 1e7 / shifts
        if not np.isfinite(shifts).all() or not (np.all(np.diff(shifts) > 0) or np.all(np.diff(shifts) < 0)):
            raise ValueError("Expected strictly monotone finite Raman shifts")
        f.seek(blocks[b"ORGN"][0])
        count, = struct.unpack("<I", f.read(4))
        if blocks[b"ORGN"][1] != 4 + count * (24 + 8 * points):
            raise ValueError("Unexpected WDF stage table")
        stage = {}
        for _ in range(count):
            kind, unit = struct.unpack("<II16x", f.read(24))
            kind &= 0x7fffffff
            if kind in (3, 4):
                if kind in stage or unit != 5:
                    raise ValueError("Expected one stage coordinate per axis in micrometres")
                stage[kind] = np.fromfile(f, dtype="<f8", count=points)
            else:
                f.seek(points * 8, 1)
    axes, grid_indices = [], []
    for key, label, length, origin, step in [(3, "x", w, x0, dx), (4, "y", h, y0, dy)]:
        coords, indices = np.unique(stage[key], return_inverse=True)
        if step < 0:
            coords, indices = coords[::-1], length - 1 - indices
        if coords.size != length or not np.isfinite(coords).all():
            raise ValueError("WDF stage coordinate count mismatch")
        delta = (coords[-1] - coords[0]) / (length - 1)
        if np.float32(coords[0]) != origin or np.float32(delta) != step:
            raise ValueError("WMAP disagrees with measured stage positions")
        np.testing.assert_allclose(np.diff(coords), delta, rtol=1e-6, atol=0)
        grid_indices.append(indices)
        axes.append(linear(label, length, coords[0], delta, "µm"))
    storage = np.full((h, w), -1, dtype=np.int64)
    storage[grid_indices[1], grid_indices[0]] = np.arange(points)
    np.testing.assert_array_equal(storage, np.arange(points).reshape(h, w, order="F" if flag == 2 else "C"))
    data = np.memmap(path, mode="r", dtype="<f4", shape=(points, bands), offset=blocks[b"DATA"][0])
    return axes, shifts, storage, data


def wood(path):
    axes, shifts, positions, data = wdf_grid(path)
    h, w = positions.shape
    start, end = 100, 164
    if (w, h, len(shifts)) != (150, 150, 1015) or shifts[0] <= shifts[-1]:
        raise ValueError("Expected the descending wood acquisition")
    # One binary64 addition per native channel. Do not let a tree sum or
    # a calibration-based reversal change the order of addition.
    sums = np.zeros(w * h, dtype=np.float64)
    for channel in range(start, end):
        sums += data[:, channel]
    if not np.isfinite(sums).all():
        raise ValueError("Expected finite sums")
    ordered = sums[positions].astype(">f8")
    reduction = dict(spectralAxis="shift", reduction="sum", **{
        "from": float(shifts[end - 1]), "to": float(shifts[start])})
    raw = data[positions[31, 149], 1008:1015]
    return [
        dict(dataset="image", axes=axes + [dict(id="shift", length=len(shifts), unit="cm⁻¹")],
             selection=series("shift", 1008, len(raw), x=149, y=31),
             sampleType="float32", values=raw.tolist()),
        dict(dataset="image", axes=axes, selection=xy_selection(0, 0, w, h),
             reduction=reduction, sampleType="float64", sha256=hashlib.sha256(ordered.tobytes()).hexdigest()),
    ]


def metadata(group):
    return json.loads(group["Metadata"][:, 0].tobytes().split(b"\0", 1)[0])


def detector(group):
    return metadata(group)["BinaryResult"]["Detector"]


def ultrax(source):
    spectra = source["Data/Spectrum"]
    totals = {detector(g): g["Data"][:, 0] for g in spectra.values()}
    streams = source["Data/SpectrumStream"]
    seen = set()
    regions = []
    for name, g in streams.items():
        identity = detector(g)
        if identity in seen:
            raise ValueError("Ambiguous Velox stream")
        seen.add(identity)
        setup = json.loads(g["AcquisitionSettings"][0])
        bins = int(setup["bincount"])
        if bins != 4096 or setup["StreamEncoding"] != "uint16" or g["FrameLocationTable"][...].tolist() != [[0]]:
            raise ValueError("Expected a single frame of uint16 events")
        meta = metadata(g)
        signal = meta["BinaryResult"]
        calibration = meta["Detectors"]["Detector-" + signal["DetectorIndex"]]
        if identity != calibration["DetectorName"]:
            raise ValueError("Detector mismatch")
        offset, step = float(calibration["OffsetEnergy"]), float(calibration["Dispersion"])
        scan = meta["Scan"]
        area = {k: float(v) for k, v in scan["ScanArea"].items()}
        w = (area["right"] - area["left"]) * int(scan["ScanSize"]["width"])
        h = (area["bottom"] - area["top"]) * int(scan["ScanSize"]["height"])
        if (w, h) != (20, 16):
            raise ValueError("Unexpected Velox partial raster")
        w, h = int(w), int(h)
        events = g["Data"][:, 0]
        separators = events == 65535
        if separators.sum() != w * h - 1 or np.any(events[~separators] >= bins):
            raise ValueError("Invalid Velox event sequence")
        counts = np.bincount(events[~separators], minlength=bins)
        # Match the same detector. Checking the sum alone would miss a bin shift.
        np.testing.assert_array_equal(counts, totals[identity])
        if identity != "UltraX2":
            continue
        axes = [
            linear("x", w, signal["Offset"]["x"], signal["PixelSize"]["width"], "m"),
            linear("y", h, signal["Offset"]["y"], signal["PixelSize"]["height"], "m"),
            linear("frame", 1, 0, scan["FrameTime"], "s"),
        ]
        pixels = np.cumsum(separators)
        energy = events.astype(np.float64) * step + offset
        selected = (~separators) & (energy >= 0) & (energy <= 30)
        image = np.bincount(pixels[selected], minlength=w*h).reshape(h, w)
        point = np.bincount(events[(pixels == 13*w+17) & ~separators], minlength=bins)
        dataset = "SpectrumStream/" + name
        regions.extend([
            dict(dataset=dataset, axes=axes + [linear("energy", bins, offset, step, "eV")],
                 selection=series("energy", 8, 21, x=17, y=13, frame=0),
                 sampleType="uint32", values=point[8:29].tolist()),
            dict(dataset=dataset, axes=axes, selection=xy_selection(4, 6, 6, 3, frame=0),
                 reduction={"spectralAxis": "energy", "from": 0, "to": 30, "reduction": "sum"},
                 sampleType="float64", values=image[6:9, 4:10].ravel().tolist()),
        ])
    if len(seen) != 6 or seen != set(totals) or len(totals) != len(spectra) or not regions:
        raise ValueError("Expected six independently matched acquisitions")
    return regions


def unbound_spectrum(source):
    (name,) = source["Data/Spectrum"]
    spectrum = source["Data/Spectrum"][name]
    meta = metadata(spectrum)
    signal = meta["BinaryResult"]
    if ("DetectorIndex" in signal or any(d.get("DetectorName") == signal["Detector"]
                                         for d in meta["Detectors"].values())):
        raise ValueError("Expected an aggregate with no exact detector binding")
    counts = spectrum["Data"][:, 0]
    (stream,) = source["Data/SpectrumStream"].values()
    events = stream["Data"][:, 0]
    np.testing.assert_array_equal(counts, np.bincount(events[events != 65535], minlength=4096))
    return [dict(dataset="Spectrum/" + name, axes=[
        dict(id="energy", length=len(counts), coordinateType="index"),
        dict(id="series", length=1, coordinateType="index")],
        selection=series("energy", 96, 12, series=0), sampleType="uint32", values=counts[96:108].tolist())]


def reference(path, family, domain):
    if domain != "scientific":
        raise ValueError("Expected an instrument file")
    if family == "wdf" and path.name == "Delignified_SE-acetylated_map.wdf":
        regions = wood(path)
        package = "numpy"
    elif family == "velox-emd":
        import h5py

        package = "h5py"
        with h5py.File(path, "r") as source:
            if path.name == "example_velox_EELS_EDS.emd":
                regions = ultrax(source)
            elif path.name == "fei_emd_spectrum.emd":
                regions = unbound_spectrum(source)
            else:
                raise ValueError("No recipe for this Velox acquisition")
    else:
        raise ValueError("No instrument recipe for this file")
    evidence = dict(implementation=package, version=version(package),
                    operation="instrument_maps.py", result="success")
    for region in regions:
        if "sha256" in region:
            evidence["canonicalOutputSha256"] = region["sha256"]
    return dict(evidence=evidence, regions=regions)
