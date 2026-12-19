"""Reproducible HyperSpy control and independent window checks using HDF5."""
from importlib.metadata import version
from io import BytesIO

import h5py
import numpy as np

from instrument_maps import linear, xy_selection
from measurements import peak_ratio


def generate():
    """Create two storage layouts of a single scan, with one unallocated chunk."""
    stream = BytesIO()
    y, x, k = np.indices((5, 7, 11))
    signal = (100*y + 10*x - 7 + k*k*(x + 1) + y*k).astype(">i2")
    signal[3:, 4:, 4:8] = -23
    with h5py.File(stream, "w", libver="earliest") as f:
        f.attrs["file_format"] = np.bytes_("HyperSpy")
        f.attrs["file_format_version"] = np.bytes_("3.1")
        for name in ("contiguous", "compressed"):
            group = f.create_group("Experiments/" + name)
            for i, (label, unit, step, origin) in enumerate([
                    ("row", "um", 2.0, -3.0), ("column", "um", 0.5, 0.25),
                    ("energy", "eV", 0.25, 10.0)]):
                axis = group.create_group(f"axis-{i}")
                axis.attrs.update(name=np.bytes_(label), units=np.bytes_(unit),
                                  size=signal.shape[i], scale=step, offset=origin,
                                  navigate=(i < 2), _type=np.bytes_("UniformDataAxis"))
            if name == "contiguous":
                group.create_dataset("data", data=signal, track_times=False)
                continue
            data = group.create_dataset("data", signal.shape, dtype=signal.dtype, fillvalue=-23,
                                        chunks=(3, 4, 4), compression="gzip", compression_opts=4,
                                        shuffle=True, fletcher32=True, track_times=False)
            for block in data.iter_chunks():
                if tuple(s.start for s in block) != (3, 4, 4):
                    data[block] = signal[block]
    return stream.getvalue()


def spatial(x, y, width, height, **fixed):
    return dict(xy_selection(x, y, width, height, **fixed), displayAxes=["axis1", "axis0"])


def check_layout(data, shape, dtype, chunks, filters):
    properties = data.id.get_create_plist()
    pipeline = [properties.get_filter(i)[0] for i in range(properties.get_nfilters())]
    if (data.shape != shape or data.dtype != np.dtype(dtype) or data.chunks != chunks or
            pipeline != filters):
        raise ValueError(f"Changed HDF5 layout or filter order at {data.name}")


def control(f):
    source = f["Experiments/compressed/data"]
    contiguous = f["Experiments/contiguous/data"]
    check_layout(source, (5, 7, 11), ">i2", (3, 4, 4), [2, 1, 3])
    check_layout(contiguous, (5, 7, 11), ">i2", None, [])
    if source.id.get_num_chunks() != 11 or source.fillvalue != -23:
        raise ValueError("Expected 11 allocated chunks and a storage fill of -23")
    np.testing.assert_array_equal(source[:], contiguous[:])
    np.testing.assert_array_equal(source[3:, 4:, 4:8], -23)
    axes = [linear("axis1", 7, 0.25, 0.5, "um"), linear("axis0", 5, -3, 2, "um")]
    regions = []
    for experiment in ("compressed", "contiguous"):
        group = f["Experiments/" + experiment]
        energy = group["axis-2"].attrs
        if energy["units"] != b"eV" or energy["navigate"]:
            raise ValueError("Expected a calibrated energy axis")
        centers = energy["offset"] + np.arange(energy["size"]) * energy["scale"]
        cube = group["data"][2:5, 3:7, :]
        regions.append(peak_ratio(experiment, axes, spatial(3, 2, 4, 3), "axis2", "eV", None,
                                  centers, cube, [(10.5, 11.25), (10, 10.5),
                                                  (11.75, 12.5), (11.25, 11.75)]))
    for k in (5, 10):
        regions.append(dict(dataset="compressed", sampleType="int16",
                            axes=axes + [linear("axis2", 11, 10, 0.25, "eV")],
                            selection=spatial(3, 2, 4, 3, axis2=k),
                            values=source[2:, 3:, k].ravel().tolist()))
    return regions


def wavelengths(f):
    group = f["Acquisition2/ImageData"]
    data = group["Image"]
    check_layout(data, (512, 1, 1, 4, 4), "<u2", (256, 1, 1, 4, 4), [1])
    scale = group["DimensionScaleC"]
    centers = scale[:]
    if scale.attrs["UNIT"] != "m" or len(centers) != 512 or not (np.diff(centers) > 0).all():
        raise ValueError("Expected ascending Delmic wavelengths in metres")
    axes = [dict(id="x", length=4), dict(id="y", length=4)]
    # A spans both wavelength chunks. Background A overlaps A by two centers.
    bounds = [(centers[a], centers[b]) for a, b in [(252, 259), (250, 253), (504, 511), (300, 303)]]
    cube = np.moveaxis(data[:, 0, 0, 1:4, 0:3], 0, -1)
    return [peak_ratio("/Acquisition2", axes, xy_selection(0, 1, 3, 3), "wavelength", "m",
                       None, centers, cube, bounds),
            dict(dataset="/Acquisition2", sampleType="uint16",
                 axes=axes + [dict(id="wavelength", length=512, unit="m")],
                 selection=xy_selection(1, 0, 3, 2, wavelength=511),
                 values=data[511, 0, 0, :2, 1:].ravel().tolist())]


def patches(f, family):
    if family == "hdf5":
        data = f["Band1"]
        check_layout(data, (20, 20), "u1", (1, 2), [2, 1])
        name, side = "/Band1", 20
        starts = [(11, 16), (15, 17)]
    else:
        name, side = "test_diffraction_pattern", 16
        data = f["Experiments/" + name + "/data"]
        check_layout(data, (16, 16), "<i4", (16, 16), [2, 1])
        starts = [(11, 13)]
    return [dict(dataset=name, sampleType=data.dtype.name,
                 axes=[dict(id="axis1", length=side), dict(id="axis0", length=side)],
                 selection=spatial(x, y, 5, 3), values=data[y:y+3, x:x+5].ravel().tolist())
            for x, y in starts]


def eiger_master(path):
    """Read only the first numbered companion. Never follow a file-supplied path."""
    import hdf5plugin  # Registers the pinned Bitshuffle decoder for h5py.
    import hashlib

    name = "200Hz_0.1dpf_1_data_000001.h5"
    signal = "/entry/data/data"
    with h5py.File(path) as f:
        group = f["entry/data"]
        link = group.get("data_000001", getlink=True)
        if (len(group) != 900 or not isinstance(link, h5py.ExternalLink) or
                (link.filename, link.path) != (name, signal)):
            raise ValueError("Unexpected EIGER segment link")
        axes = []
        for axis, length in (("x", 3110), ("y", 3269)):
            size = f["entry/instrument/detector/" + axis + "_pixel_size"]
            if size.attrs["units"] != b"m" or not np.isclose(float(size[()]), 75e-6, atol=1e-11, rtol=0):
                raise ValueError("Unexpected EIGER pitch")
            axes.append(linear(axis, length, 0, size[()], "m"))
        axes.append(dict(id="frame", length=50, coordinateType="index"))

    with h5py.File(path.with_name(name)) as f:
        data = f[signal]
        check_layout(data, (50, 3269, 3110), "<u2", (1, 3269, 3110), [32008])
        params = data.id.get_create_plist().get_filter(0)[2]
        if params[-1] != 2 or (data.attrs["image_nr_low"], data.attrs["image_nr_high"]) != (1, 50):
            raise ValueError("Expected Bitshuffle with LZ4 on detector images 1 through 50")
        for frame in (0, 49):
            chunk = data.id.get_chunk_info_by_coord((frame, 0, 0))
            if chunk.filter_mask or not chunk.size:
                raise ValueError("Missing or unfiltered EIGER frame")
        regions = []
        digest = hashlib.sha256()
        for k, x, y, w, h in [(49, 1510, 1550, 5, 3), (49, 1512, 1551, 6, 4),
                               (0, 1510, 1550, 5, 3), (0, 1028, 1254, 6, 3),
                               (49, 3105, 3266, 5, 3)]:
            values = data[k, y:y+h, x:x+w]
            digest.update(values.astype(">u2").tobytes())
            reg = dict(dataset="data_000001", sampleType="uint16",
                       selection=xy_selection(x, y, w, h, frame=k),
                       values=values.ravel().tolist())
            if regions:  # Keep the published first selection unchanged.
                reg["axes"] = axes
            regions.append(reg)
    return dict(evidence=dict(implementation="h5py", version=version("h5py"),
                              operation="hdf5_windows.py", result="success",
                              canonicalOutputSha256=digest.hexdigest(),
                              notes=f"hdf5plugin {version('hdf5plugin')}. Hash the five uint16 crops in selection order, rows first, big-endian."),
                regions=regions)


def reference(path, family, domain):
    if domain != "scientific":
        raise ValueError("Expected scientific HDF5 data")
    if family == "eiger" and path.name == "200Hz_0.1dpf_1_master.h5":
        return eiger_master(path)
    if path.name == "signal.hspy" and path.read_bytes() != generate():
        raise ValueError("Regenerated HSpy control differs")
    with h5py.File(path, "r") as f:
        if path.name == "signal.hspy" and family == "hspy":
            regions = control(f)
        elif family == "delmic" and path.name == "test_hyperspectral.h5":
            regions = wavelengths(f)
        elif (family, path.name) in (("hdf5", "deflate.h5"), ("hspy", "example2_v3.1.hspy")):
            regions = patches(f, family)
        else:
            raise ValueError("Unknown HDF5 measurement recipe")
    return dict(evidence=dict(implementation="h5py", version=version("h5py"),
                              operation="hdf5_windows.py", result="success"), regions=regions)
