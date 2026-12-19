"""Independent vendor metadata and pixel selections for pinned microscope acquisitions."""
from io import BytesIO
import struct
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import numpy as np
from selection import samples, calibration


def x3p(path):
    # ISO 5436-2 point data, optional little-bit-order validity flags and CZ scaling.
    with ZipFile(path) as archive:
        root = ET.fromstring(archive.read("main.xml"))
        for element in root.iter():
            element.tag = element.tag.split("}")[-1]
        w, h = (int(root.findtext(".//" + k)) for k in ("SizeX", "SizeY"))
        if root.findtext(".//SizeZ") != "1":
            raise ValueError("Expected one surface")
        z = root.find(".//CZ")
        dtype = {"F": "<f4", "D": "<f8", "I": "<i2", "L": "<i4"}[z.findtext("DataType")]
        values = np.frombuffer(archive.read(root.findtext(".//PointDataLink")), dtype).astype(float)
        values *= float(z.findtext("Increment", "1"))
        values += float(z.findtext("Offset", "0"))
        mask = root.findtext(".//ValidPointsLink")
        if mask:
            packed = np.frombuffer(archive.read(mask), np.uint8)
            valid = np.unpackbits(packed, bitorder="little")[:values.size]
            values[valid == 0] = np.nan
        region = samples(values.reshape(h, w), ["y", "x"])
        for name in ("x", "y"):
            axis = root.find(".//C" + name.upper())
            calibration(region, name, step=axis.findtext("Increment"), origin=axis.findtext("Offset", "0"), unit="m")
        return "numpy", region


def lif_stack(path, max_block_bytes):
    # LIF v2. Channel order follows the XML, including non-monotone byte offsets.
    with path.open("rb") as f:
        _, _, _, chars = struct.unpack("<IIBI", f.read(13))
        if chars > 1_000_000:
            raise ValueError("Unexpected LIF header")
        root = ET.fromstring(f.read(2*chars).decode("utf-16-le"))
        image = next(e for e in root.iter("Element") if e.find("Data/Image/ImageDescription") is not None)
        memory = image.find("Memory").get("MemoryBlockID")
        desc = image.find("Data/Image/ImageDescription")
        dims = desc.findall("Dimensions/DimensionDescription")
        channels = desc.findall("Channels/ChannelDescription")
        while True:
            magic, _, _, size, _, count = struct.unpack("<IIBQBI", f.read(22))
            if magic != 112 or count > 1024:
                raise ValueError("Unexpected memory record")
            if f.read(count*2).decode("utf-16-le") == memory:
                break
            f.seek(size, 1)
        if size > max_block_bytes:
            raise ValueError("LIF stack exceeds the recipe budget")
        payload = f.read(size)
    lengths = tuple(int(d.get("NumberOfElements")) for d in dims)
    strides = tuple(int(d.get("BytesInc")) for d in dims)
    names = [{"1": "x", "2": "y", "3": "z", "4": "time", "10": "dim10"}[d.get("DimID")] for d in dims]
    dtype = {"8": "u1", "32": "<f4"}[channels[0].get("Resolution")]
    planes = [np.ndarray(lengths, dtype=dtype, buffer=payload, strides=strides,
                         offset=int(ch.get("BytesInc"))) for ch in channels]
    order = [i for i, name in enumerate(names) if name not in ("x", "y")] + [names.index("y"), names.index("x")]
    data = np.stack([plane.transpose(order) for plane in planes])
    return memory, data, {names[i]: dims[i] for i in order}, channels


def lif(path):
    memory, data, dims, _ = lif_stack(path, 1_000_000)
    result = samples(data, ["channel", *dims], dataset=memory)
    for name, dim in dims.items():
        length = int(dim.get("NumberOfElements"))
        if dim.get("Unit") and length > 1 and float(dim.get("Length", 0)):
            calibration(result, name, unit=dim.get("Unit"), origin=dim.get("Origin"),
                        step=float(dim.get("Length"))/(length-1))
    return "numpy", result


def czi(path):
    from aicspylibczi import CziFile
    image = CziFile(path)
    if image.is_mosaic():
        # Use the second scene, whose single tile has no ambiguous overlap.
        data = image.read_image(S=1, M=0)[0].squeeze()
        region = samples(data, ["y", "x"], dataset="scene-1")
    else:
        data, dims = image.read_image()
        labels = {"T": "time", "C": "channel", "Z": "z", "Y": "y", "X": "x"}
        region = samples(data.squeeze(), [labels[axis] for axis, n in dims if n > 1])
    return "aicspylibczi", region


def nd2(path):
    if path.name == "positions.nd2":
        # Minimal ND2 XML fixture without ImageMetadataSeq. Timestamp precedes
        # each uncompressed interleaved frame. Position varies fastest.
        raw = path.read_bytes()
        def xml(start):
            offset = raw.index(b"<?xml", start)
            return ET.fromstring(raw[offset:raw.index(b"</variant>", offset)+10])
        def value(node, name):
            return node.find(name).get("value")

        attrs = xml(raw.index(b"ImageAttributes!"))
        w, h, channels, count = (int(value(attrs, ".//" + name))
                                  for name in ("uiWidth", "uiHeight", "uiComp", "uiSequenceCount"))
        loops = xml(raw.index(b"ImageMetadata!")).find("no_name")
        inner = loops.find("ppNextLevelEx/no_name")
        if value(loops, "eType") != "8" or value(inner, "eType") != "2":
            raise ValueError("Expected time and XY position loops")
        params = loops.find("uLoopPars/no_name")
        times = sum(int(value(period, "uiCount")) for period in params.find("pPeriod")
                    if value(params, "pPeriodValid/" + period.tag) == "true")
        positions = int(value(inner, "uLoopPars/no_name/uiCount"))
        if (count != times * positions or int(value(attrs, ".//uiBpcInMemory")) != 8
                or int(value(attrs, ".//uiWidthBytes")) != w * channels):
            raise ValueError("Inconsistent ND2 frame layout")
        frames = []
        for frame in range(count):
            name = f"ImageDataSeq|{frame}!".encode()
            frames.append(np.frombuffer(raw, "u1", w*h*channels, raw.index(name)+len(name)+8))
        data = np.stack(frames).reshape(times, positions, h, w, channels).transpose(0, 1, 4, 2, 3)
        region = samples(data, ["time", "position", "channel", "y", "x"])
        scale = xml(raw.rindex(b"<?xml", 0, raw.index(b"dCalibration")))
        step = float(value(scale, ".//dCalibration"))
        calibration(region, "x", step=step, unit="µm")
        calibration(region, "y", step=step * float(value(scale, ".//dAspect")), unit="µm")
        return "numpy", region
    import nd2 as nikon
    with nikon.ND2File(path) as image:
        names = {"T": "time", "C": "channel", "Z": "z", "Y": "y", "X": "x"}
        return "nd2", samples(image.asarray(), [names[key] for key in image.sizes])


def slide(path, family):
    import openslide
    with openslide.open_slide(path) as image:
        w, h = image.dimensions
        x, y = (w-5)*2//5, (h-3)*3//7
        data = image.read_region((x, y), 0, (5, 3))
        if family == "aperio-svs":
            data = data.convert("RGB")
        region = samples(np.asarray(data), ["y", "x"], components=True, tolerance=2)
        region["selection"].update(x=x, y=y)
        region["axes"][0]["length"] = w
        region["axes"][1]["length"] = h
        return "openslide-python", region


def tiff(path, family):
    import tifffile
    with tifffile.TiffFile(path) as image:
        if family == "ome-tiff":
            root = ET.fromstring(image.ome_metadata)
            pixels = root.find(".//{*}Pixels")
            axes = pixels.get("DimensionOrder")[::-1]
            shape = tuple(int(pixels.get("Size"+axis)) for axis in axes)
            data = image.asarray().reshape(shape)
            names = {"T": "time", "C": "channel", "Z": "z", "Y": "y", "X": "x"}
            return "tifffile", samples(data, [names[axis] for axis in axes], dataset="image-0")
        if family == "ndpi":
            from PIL import Image
            page = image.pages[0]
            start, = page.dataoffsets
            length, = page.databytecounts
            data = Image.open(BytesIO(path.read_bytes()[start:start+length])).convert("RGB")
            return "pillow", samples(np.asarray(data), ["y", "x"], components=True, tolerance=2)
        import imagecodecs
        raw = path.read_bytes()
        frames = []
        for page in image.pages:
            if page.compression != 65001:
                raise ValueError("Expected EER v1")
            strips = [imagecodecs.eer_decode(raw[offset:offset+size], (page.rowsperstrip, page.imagewidth), 7, 2, 2)
                      for offset, size in zip(page.dataoffsets, page.databytecounts, strict=True)]
            frames.append(np.concatenate(strips))
        data = np.stack(frames).astype(np.uint16)
        return "imagecodecs", samples(data, ["group", "y", "x"], origin=(0, 0))


def measure(path, family):
    if family == "empad":
        root = ET.parse(path).getroot()
        w, h = int(root.findtext("pix_x")), int(root.findtext("pix_y"))
        # Sensor records have two trailing metadata rows after 128 detector rows.
        data = np.fromfile(path.with_name(root.find("raw_file").get("filename")), "<f4")
        frames = data.reshape(h, w, 130, 128)[:, :, :128]
        return "numpy", samples(frames, ["scanY", "scanX", "ky", "kx"])
    if family in ("mirax", "aperio-svs"):
        return slide(path, family)
    if family in ("ndpi", "ome-tiff", "eer"):
        return tiff(path, family)
    if family == "lif":
        return lif(path)
    if family == "nd2":
        return nd2(path)
    if family == "czi":
        return czi(path)
    if family == "x3p":
        return x3p(path)
    raise ValueError("No measurement for " + family)
