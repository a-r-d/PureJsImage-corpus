"""Instrument signals as returned by RosettaSciIO and surface metrology readers."""
import importlib
import re

import numpy as np
from selection import calibration, samples

PLUGINS = {
    "arina": "arina", "bcf": "bruker", "blockfile": "blockfile", "delmic": "delmic",
    "digital-surf": "digitalsurf", "dm3": "digitalmicrograph", "dm4": "digitalmicrograph",
    "elid": "phenom", "emsa": "msa", "hamamatsu-img": "hamamatsu", "jobin-yvon": "jobinyvon",
    "rpl": "ripple", "semper": "semper", "spx": "bruker", "tia-emi": "tia", "tia-ser": "tia",
    "trivista": "trivista", "tvips": "tvips", "wdf": "renishaw",
}

SURFACES = {"al3d", "bcrf", "datx", "frt", "gwy", "jpk", "lext", "mdt", "metropro", "mi",
            "nanoscope", "opd", "opdx", "plu", "plux", "sdf", "vk"}


def named_dimensions(signal):
    """Use the instrument's dimension labels where present, with stable unnamed axes."""
    labels = []
    for i, axis in enumerate(signal["axes"]):
        label = re.sub(r"[^a-z0-9]+", "-", (axis.get("name") or "").lower()).strip("-")
        labels.append(label if label and label not in labels else f"axis{i}")
    return labels


def signal_region(path, family):
    reader = importlib.import_module("rsciio." + PLUGINS[family])
    options = {"select_type": "image"} if family == "bcf" else {}
    # Phenom's first signal is a blank preview. Use its first EDS spectrum.
    signal = reader.file_reader(str(path), **options)[1 if family == "elid" else 0]
    data = signal["data"]
    axes = signal["axes"]
    labels = named_dimensions(signal)
    dataset = None
    if family == "elid":
        dataset = "spectrum-1"
    elif family in ("dm3", "dm4"):
        # Skip the RGB thumbnail. The first scientific image can be a spectrum.
        dataset = "image-1"
        labels = ["z", "y", "x"][-data.ndim:]
    elif family == "blockfile":
        labels = ["scanY", "scanX", "ky", "kx"]
    elif family == "bcf":
        labels = ["y", "x"]
    elif family == "digital-surf":
        if data.ndim <= 2 and labels[-1] in ("width", "x"):
            labels = ["y", "x"][-data.ndim:]
    elif family == "emsa":
        labels = ["spectral"]
    elif family == "wdf" and labels[-1] == "raman-shift":
        labels[-1] = "shift"
    elif family in ("rpl", "tia-emi", "tia-ser") and data.ndim == 2:
        labels = ["y", "x"]
    region = samples(data, labels, dataset=dataset)
    if family in ("emsa", "digital-surf", "blockfile", "dm3", "dm4", "elid"):
        for label, axis in zip(labels, axes, strict=True):
            if axis.get("units") and axis.get("scale") is not None:
                calibration(region, label, unit=axis["units"], step=axis["scale"], origin=axis.get("offset"))
    return "rosettasciio", region


def surface(path, family):
    import SurfaceTopography as st
    with st.open_topography(str(path)) as reader:
        topo = reader.topography(channel_index=0) if family == "jpk" else reader.topography()
        # SurfaceTopography stores heights as [x,y]. Keep the reported height unit.
        data = topo.heights().T
        dataset = None
        if family == "jpk":
            import tifffile
            # Select the same measured height retrace channel by name and
            # acquisition direction. Undo display orientation for TIFF row order.
            with tifffile.TiffFile(path) as doc:
                if reader.channels[0].name != "Height (measured, retrace)":
                    raise ValueError("Unexpected JPK default channel")
                page = next(p for p in doc.pages if p.tags[0x8050].value == "measuredHeight"
                            and p.tags[0x8051].value == 1)
                dataset = f"channel/{page.index}"
                if 0x8045 not in page.tags or not page.tags[0x8045].value:
                    data = data[::-1]
        region = samples(data, ["y", "x"][-topo.dim:], dataset=dataset)
        if family == "jpk":
            # Two float64 units in the last place allow for applying the physical
            # offset before or after the scale factor.
            region["tolerance"] = 2 * float(np.spacing(max(abs(v) for v in region["values"])))
            return "SurfaceTopography", region, f"Measured height retrace in {topo.unit}, in TIFF row order."
        return "SurfaceTopography", region, f"Default topography. Height unit {topo.unit}."


def sxm(path):
    header, payload = path.read_bytes().split(b"\x1a\x04", 1)
    text = header.decode("latin1")
    width, height = map(int, text.split(":SCAN_PIXELS:")[1].split()[:2])
    # Forward current avoids a flat Z channel on constant-height scans.
    if "MSBFIRST" not in text:
        raise ValueError("Expected big-endian SXM")
    channels = text.split(":DATA_INFO:")[1].strip().split("\n\n")[0].splitlines()[1:]
    if channels[0].split()[1:4] == ["Height", "m", "forward"]:
        data = np.frombuffer(payload, ">f4", count=width*height).reshape(height, width)
        return "numpy", samples(data, ["y", "x"]), "Forward height in metres."
    index = 0
    for channel in channels:
        _, name, unit, direction, *_ = channel.split()
        if name == "Current" and unit == "A" and direction in ("forward", "both"):
            break
        index += 2 if direction == "both" else 1
    else:
        raise ValueError("Missing forward current")
    data = np.frombuffer(payload, ">f4", count=width*height, offset=index*width*height*4)
    region = samples(data.reshape(height, width), ["y", "x"], dataset=f"current-forward-{index}")
    return "numpy", region, "Forward current in amperes. Big-endian floats in file order."


def igor(path):
    from igor2.binarywave import load
    data = load(str(path))["wave"]["wData"]
    return "igor2", samples(data.T, ["x", "y", "dim2", "dim3"][:data.ndim][::-1])
