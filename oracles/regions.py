"""Offline scientific oracle. Never imports the consumer or writes to the catalog."""
import argparse
import hashlib
import json
import math
import sys
import struct
import xml.etree.ElementTree as ET
from importlib.metadata import version
from pathlib import Path

import numpy as np


def crop(plane, ids, lengths, indices=(), **extra):
    height, width = plane.shape
    w, h = min(5, width), min(3, height)
    x, y = (width - w) * 2 // 5, (height - h) * 3 // 7
    samples = plane[y:y+h, x:x+w]
    if samples.dtype.kind not in "iuf" or np.isinf(samples).any():
        raise ValueError("Expected a scalar raster without infinities")
    axes = [dict(id=name, length=int(length)) for name, length in zip(ids, lengths, strict=True)]
    selection = dict(displayAxes=ids[:2], x=x, y=y, width=w, height=h,
                     fixedIndices=[dict(axisId=a, index=i) for a, i in zip(ids[2:], indices, strict=True)])
    values = [None if math.isnan(v) else v for v in samples.ravel().tolist()]
    return dict(axes=axes, selection=selection, sampleType=samples.dtype.name, values=values, **extra)


def stack(data, ids, **extra):
    # NumPy storage has the horizontal coordinate last.
    indices = [n // 2 for n in data.shape[:-2]]
    return crop(data[tuple(indices)], ids, data.shape[::-1], indices[::-1], **extra)


def column_major_wdf(path, data):
    """Recover stage positions for complete, increasing, column-major Raman scans."""
    # RosettaSciIO 0.16.0 reshapes the acquisition stream in C order regardless
    # of WMAP. Check every spectrum against the independent ORGN and DATA blocks
    # before placing it on the physical grid.
    height, width, bands = data.shape
    n = width * height
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("WDF exceeds the reference recipe limit")
    raw = path.read_bytes()
    blocks = {}
    offset = 0
    while offset < len(raw):
        name, _, size = struct.unpack_from("<4sIQ", raw, offset)
        if size < 16 or offset + size > len(raw):
            raise ValueError("Invalid WDF block")
        if name in (b"ORGN", b"DATA", b"XLST"):
            if name in blocks:
                raise ValueError("Ambiguous WDF block")
            blocks[name] = memoryview(raw)[offset + 16:offset + size]
        offset += size
    spectra = np.frombuffer(blocks[b"DATA"], dtype="<f4").reshape(n, bands)
    shifts = np.frombuffer(blocks[b"XLST"], dtype="<f4", offset=8)
    if len(shifts) != bands or not np.all(np.diff(shifts) > 0):
        raise ValueError("Expected increasing Raman shifts")
    if not np.array_equal(spectra, data.reshape(n, bands)):
        raise ValueError("WDF DATA disagrees with RosettaSciIO spectrum order")
    origins = blocks[b"ORGN"]
    count, = struct.unpack_from("<I", origins)
    if len(origins) != 4 + count * (24 + 8 * n):
        raise ValueError("Unexpected WDF origin layout")
    stage = {}
    for i in range(count):
        start = 4 + i * (24 + 8 * n)
        kind, unit = struct.unpack_from("<II", origins, start)
        kind &= 0x7fffffff
        if kind in (3, 4):
            if unit != 5 or kind in stage:
                raise ValueError("Ambiguous WDF stage coordinates")
            stage[kind] = np.frombuffer(origins, dtype="<f8", count=n, offset=start + 24)
    grid = np.empty_like(data)
    calibration = []
    indices = []
    for positions, length in ((stage[3], width), (stage[4], height)):
        levels, index = np.unique(positions, return_inverse=True)
        if len(levels) != length or length < 2 or not np.all(np.isfinite(levels)):
            raise ValueError("Unexpected number of WDF stage positions")
        step = (levels[-1] - levels[0]) / (length - 1)
        if not np.allclose(np.diff(levels), step, atol=1e-9, rtol=0):
            raise ValueError("Nonuniform WDF stage spacing")
        calibration.append(dict(origin=float(levels[0]), step=float(step), unit="µm", coordinateType="linear"))
        indices.append(index)
    x, y = indices
    if not np.array_equal(x * height + y, np.arange(n)):
        raise ValueError("WDF stage records disagree with column-major WMAP")
    grid[y, x] = spectra
    return grid, calibration


def iris_cappi(path, ds):
    """Verify GDAL's complete plane first, then apply IRIS product missing codes."""
    if (ds.driver != "IRIS" or ds.tags().get("PRODUCT") != "CAPPI" or
            ds.tags().get("DATA_TYPE_CODE") != "dBZ" or ds.dtypes != ("float32",) or
            ds.shape != (262, 260) or ds.nodata != -9999 or path.stat().st_size != 640 + 262 * 260):
        raise ValueError("Expected the pinned one-byte IRIS CAPPI product")
    # Vaisala M212927EN-C, 4.4.31. In product files 0 has no observation,
    # 254 is saturated and 255 is unscanned. GDAL 3.12.2 masks only 255.
    codes = np.fromfile(path, dtype=np.uint8, offset=640).reshape(ds.shape)[::-1]
    scaled = codes.astype(np.float32) / 2 - 32
    scaled[codes == 255] = ds.nodata
    if (not np.array_equal(ds.read(1), scaled) or
            not np.array_equal(ds.read_masks(1) != 0, codes != 255)):
        raise ValueError("IRIS sample or GDAL mask drift")
    valid = (codes != 0) & (codes != 255)
    scaled[~valid] = ds.nodata
    regions = []
    # Keep the original empty selection, then include the weakest and strongest echoes.
    for x, y in ((102, 111), (59, 194), (232, 85)):
        window = np.s_[y:y+3, x:x+5]
        reg = crop(scaled[window], ["x", "y"], [ds.width, ds.height],
                   noData=ds.nodata, validMask=valid[window].ravel().tolist(),
                   pixelToWorld=list(ds.transform)[:6])
        reg["selection"].update(x=x, y=y)
        regions.append(reg)
    return "rasterio", regions


def measure(path, family, domain):
    if family == "astro-zarr":
        import zarr
        group = zarr.open_group(str(path.parent), mode="r")
        name = "flux" if "flux" in group else "SKY"
        array = group[name]
        axes = getattr(array.metadata, "dimension_names", None) or array.attrs["_ARRAY_DIMENSIONS"]
        return "zarr", stack(array[:], list(reversed(axes)), dataset=name)
    if family == "hdf5":
        import h5py
        with h5py.File(path, "r") as f:
            def scalar(name, obj):
                if isinstance(obj, h5py.Dataset) and 2 <= obj.ndim <= 3 and obj.dtype.kind in "uif":
                    return obj.name
            key = f.visititems(scalar)
            if key is None:
                raise ValueError("No scalar dataset")
            data = f[key][...]
            return "h5py", stack(data, [f"axis{i}" for i in reversed(range(data.ndim))], dataset=key)
    if family == "npz":
        with np.load(path, allow_pickle=False) as archive:
            key = next(k for k in archive.files if archive[k].ndim > 1)
            data = archive[key]
            ids = [f"axis{i}" for i in range(data.ndim)]
            return "numpy", stack(data, ids[::-1], dataset=key)
    if family == "wdf":
        from rsciio.renishaw import file_reader
        image = file_reader(str(path))[0]
        data = image["data"]
        stage_axes = []
        if image["original_metadata"]["WMAP_0"]["flag"] == "column_major":
            data, stage_axes = column_major_wdf(path, data)
        region = stack(np.moveaxis(data, -1, 0), ["x", "y", "shift"], dataset="image")
        for axis, calibration in zip(region["axes"], stage_axes):
            axis.update(calibration)
        return "rosettasciio", region
    if family == "bcf":
        from rsciio.bruker import file_reader
        signal = next(s for s in file_reader(str(path)) if s["data"].ndim == 3)
        axis = signal["axes"][-1]
        energy = axis["offset"] + np.arange(axis["size"]) * axis["scale"]
        window = (energy >= 1.747) & (energy <= 1.758)
        counts = signal["data"][:, :, window].sum(axis=2, dtype=np.float64)
        return "rosettasciio", stack(counts, ["x", "y"], dataset="map/0",
            reduction={"spectralAxis":"energy", "from":1.747, "to":1.758, "reduction":"sum"})
    if family == "lif":
        # Project007 has a simple channel-interleaved stack and a stitched volume.
        # Parse the Leica XML strides and the binary memory block directory independently.
        with path.open("rb") as f:
            _, _, _, chars = struct.unpack("<IIBI", f.read(13))
            if chars > 1_000_000:
                raise ValueError("LIF metadata exceeds this recipe")
            root = ET.fromstring(f.read(chars * 2).decode("utf-16-le"))
            offsets = {}
            while f.tell() < path.stat().st_size:
                magic, _, _, size, _, chars = struct.unpack("<IIBQBI", f.read(22))
                if magic != 112 or chars > 1024:
                    raise ValueError("Unexpected LIF memory block")
                key = f.read(chars * 2).decode("utf-16-le")
                offsets[key] = (f.tell(), size)
                f.seek(size, 1)
            regions = []
            for key, x, y, z, channel in [("MemBlock_2642", 256, 256, 3, 1),
                                          ("MemBlock_2647", 488, 486, 6, 2)]:
                image = next(el for el in root.iter("Element")
                             if el.find("Memory") is not None and el.find("Memory").get("MemoryBlockID") == key)
                desc = image.find("./Data/Image/ImageDescription")
                dims = desc.findall("Dimensions/DimensionDescription")
                channels = desc.findall("Channels/ChannelDescription")
                axes = []
                pos = int(channels[channel].get("BytesInc"))
                for dim, name, index in zip(dims, "xyz", (x, y, z), strict=True):
                    length = int(dim.get("NumberOfElements"))
                    pos += index * int(dim.get("BytesInc"))
                    axes.append(dict(id=name, length=length, origin=float(dim.get("Origin")),
                                     step=float(dim.get("Length"))/(length-1), unit=dim.get("Unit")))
                axes.append(dict(id="channel", length=len(channels)))
                offset, size = offsets[key]
                if pos + 4 > size or dims[0].get("BytesInc") != "1" or channels[channel].get("Resolution") != "8":
                    raise ValueError("Unexpected LIF layout")
                f.seek(offset + pos)
                row = np.frombuffer(f.read(4), dtype=np.uint8)
                regions.append(dict(dataset=key, sampleType="uint8", axes=axes, values=row.tolist(),
                    selection=dict(x=x, y=y, width=4, height=1, displayAxes=["x","y"],
                                   fixedIndices=[dict(axisId="z",index=z),dict(axisId="channel",index=channel)])))
            return "numpy", regions
    if family == "mib":
        from rsciio.quantumdetector import file_reader
        # Detector coordinates are reversed vertically relative to raw frame storage.
        frames = file_reader(str(path), navigation_shape=(4, 2))[0]["data"]
        reg = stack(frames, ["kx", "ky", "scanX", "scanY"], dataset="diffraction")
        reg["selection"].update(x=50, y=87)
        reg["values"] = frames[1, 2, 87:90, 50:55].ravel().tolist()
        return "rosettasciio", reg
    if family == "gaussian-cube":
        lines = path.read_text().splitlines()
        atoms = int(lines[2].split()[0])
        grid = tuple(int(line.split()[0]) for line in lines[3:6])
        volume = np.fromstring(" ".join(lines[6+atoms:]), sep=" ").reshape(grid)
        return "numpy", stack(volume.T, ["x", "y", "z"])
    if family == "ebsd-text":
        rows = np.loadtxt(path).reshape(3, 4, 8)
        reg = crop(rows[:, :, 0], ["x", "y"], [4, 3])
        reg["values"] = rows.ravel().tolist()
        return "numpy", reg
    if domain == "geo" or family == "vicar":
        import rasterio
        from rasterio.windows import Window
        with rasterio.open(path, "r") as ds:
            if family == "iris":
                return iris_cappi(path, ds)
            if family == "nitf" and ds.subdatasets:
                # Test the compressed image independently of the blank first image.
                regions = []
                for index in range(len(ds.subdatasets)):
                    with rasterio.open(f"NITF_IM:{index}:{path}") as image:
                        if (image.count != 1 or not image.transform.is_identity or
                                image.nodata is not None or image.dtypes != ("uint8",)):
                            raise ValueError("Expected unregistered NITF byte images")
                        width, height = image.width, image.height
                        w, h = min(5, width), min(3, height)
                        x, y = (width - w) * 2 // 5, (height - h) * 3 // 7
                        window = Window(x, y, w, h)
                        if not image.read_masks(1, window=window).all():
                            raise ValueError("Unexpected invalid NITF pixels")
                        region = crop(image.read(1, window=window), ["x", "y"],
                                      [width, height], dataset=f"image-{index + 1}")
                        region["selection"].update(x=x, y=y)
                        regions.append(region)
                return "rasterio", regions
            width, height = ds.width, ds.height
            w, h = min(5, width), min(3, height)
            x, y = (width - w) * 2 // 5, (height - h) * 3 // 7
            ids, sizes, indices = ["x", "y"], [width, height], []
            if family in ("vicar", "geo-envi") and (ds.count > 1 or family == "geo-envi"):
                ids.append("channel" if family == "geo-envi" else "band")
                sizes.append(ds.count)
                indices.append(ds.count - 1)
            # Read the samples, mask and no-data sentinel at the same precision.
            window = Window(x, y, w, h)
            band = 1 + sum(indices)
            if family == "nwt-grd":
                if (ds.driver != "NWT_GRD" or ds.dtypes != ("uint8", "uint8", "uint8", "float32")
                        or ds.nodatavals[3] is None or ds.transform.is_identity):
                    raise ValueError("Expected three display bands and a registered numeric grid")
                # Keep the original red selection. Only band 4 holds measurements.
                regions = []
                for index, selected in ((1, window), (4, window), (4, Window(0, 0, w, h))):
                    samples = ds.read(index, window=selected)
                    reg = crop(samples, ids, sizes, dataset="display" if index == 1 else "grid")
                    reg["selection"].update(x=selected.col_off, y=selected.row_off)
                    reg["pixelToWorld"] = list(ds.transform)[:6]
                    if index == 4:
                        reg["noData"] = ds.nodatavals[3]
                        reg["validMask"] = (ds.read_masks(index, window=selected) != 0).ravel().tolist()
                        reg["pixelRegistration"] = "pixel-is-area"
                    regions.append(reg)
                return "rasterio", regions
            # Text grids have no declared storage type. Use the same lossless
            # binary64 interpretation for integer and decimal spellings.
            if ds.driver == "AAIGrid":
                with rasterio.Env(AAIGRID_DATATYPE="Float64"), rasterio.open(path) as precise:
                    data = precise.read(band, window=window)
                    nodata = precise.nodata
                    valid = precise.read_masks(band, window=window) != 0
                if ds.dtypes[0].startswith("int") and (
                        not np.array_equal(data, ds.read(band, window=window))
                        or nodata != ds.nodata
                        or not np.array_equal(valid, ds.read_masks(band, window=window) != 0)):
                    raise ValueError("Float64 changed integer ASCII Grid samples or validity")
            else:
                data = ds.read(band, window=window)
                nodata = ds.nodata
                if domain == "geo" and nodata is not None:
                    valid = ds.read_masks(band, window=window) != 0
            reg = crop(data, ids, sizes, indices)
            reg["selection"].update(x=x, y=y)
            if domain == "geo" and nodata is not None:
                reg["validMask"] = valid.ravel().tolist()
                reg["noData"] = None if math.isnan(nodata) else nodata
            if domain == "geo" and not ds.transform.is_identity:
                reg["pixelToWorld"] = list(ds.transform)[:6]
                # Shift grids store nodes. GDAL does not label them with AREA_OR_POINT.
                # In BYN the final header fields distinguish point and mean samples.
                point = ds.driver in ("GTX", "NTv2")
                if ds.driver == "BYN":
                    with path.open("rb") as stream:
                        stream.seek(76)
                        point = stream.read(2) == b"\x00\x00"
                if point or ds.tags().get("AREA_OR_POINT") == "Point":
                    # GDAL supplies the outer corner even for point grids.
                    reg["pixelToWorld"][2], reg["pixelToWorld"][5] = map(float, ds.xy(0, 0))
                    reg["pixelRegistration"] = "pixel-is-point"
            return "rasterio", reg
    if family == "fits":
        from astropy.io import fits
        with fits.open(path, memmap=False, do_not_scale_image_data=True) as hdus:
            for i, hdu in enumerate(hdus):
                if not hdu.is_image or hdu.data is None or hdu.data.ndim < 2:
                    continue
                data = hdu.data
                hdr = hdu.header
                scale, zero = hdr.get("BSCALE", 1), hdr.get("BZERO", 0)
                # Preserve pseudo-unsigned images. Apply nontrivial physical calibration
                # in double precision, without the default float32 intermediate.
                if data.dtype == np.dtype(">i2") and scale == 1 and zero == 32768:
                    data = (data.astype(np.int32) + zero).astype(np.uint16)
                elif scale != 1 or zero != 0:
                    data = data.astype(np.float64) * scale + zero
                if "BLANK" in hdr and isinstance(hdr["BLANK"], int):
                    data = np.where(hdu.data == hdr["BLANK"], np.nan, data.astype(np.float64))
                ids = ["x", "y"] + [f"axis-{j+1}" for j in range(2, data.ndim)]
                reg = stack(data, ids, dataset=f"hdu-{i}")
                if data.ndim == 3 and all(k in hdr for k in ("CRVAL3", "CRPIX3", "CDELT3", "CUNIT3")):
                    step = hdr["CDELT3"]
                    reg["axes"][2].update(step=step, origin=hdr["CRVAL3"] + (1-hdr["CRPIX3"])*step,
                                          unit=hdr["CUNIT3"])
                return "astropy", reg
    if family == "nifti":
        import nibabel as nib
        image = nib.load(path)
        # ArrayProxy applies the header slope and intercept at native precision.
        data = np.asanyarray(image.dataobj)
        matrix = image.affine[:3, :3]
        aligned = np.array_equal(matrix, np.diag(np.diag(matrix)))
        ids = ["x", "y", "z"] if aligned else ["voxel-x", "voxel-y", "voxel-z"]
        reg = stack(data.T, (ids + ["time"])[:data.ndim])
        if aligned:
            for i, axis in enumerate(reg["axes"][:3]):
                axis.update(unit=image.header.get_xyzt_units()[0], step=matrix[i, i], origin=image.affine[i, 3])
        return "nibabel", reg
    if family == "npy":
        data = np.load(path, allow_pickle=False)
        ids = [f"axis{i}" for i in range(data.ndim)]
        return "numpy", stack(data.T if data.flags.f_contiguous else data,
                              ids if data.flags.f_contiguous else ids[::-1])
    if family == "nrrd":
        import nrrd
        data, header = nrrd.read(str(path), index_order="C")
        reg = stack(data, [f"axis{i}" for i in range(data.ndim)])
        if "spacings" in header and "units" in header:
            for i, axis in enumerate(reg["axes"]):
                axis.update(step=header["spacings"][i], unit=header["units"][i])
        return "pynrrd", reg
    if family == "mrc":
        import mrcfile
        with mrcfile.open(path) as m:
            return "mrcfile", stack(np.atleast_3d(m.data) if m.data.ndim == 3 else m.data[None],
                                    ["x", "y", "z"])
    if family in ("dm3", "dm4"):
        from rsciio.digitalmicrograph import file_reader
        image = file_reader(str(path), lazy=False)[0]
        data = image["data"]
        axes = image["axes"][::-1]
        ids = [a["name"] for a in axes]
        if ids == ["x", "y", "Energy loss"]:
            ids[2] = "energy"
        elif ids == ["x", "y", "Wavelength"]:
            ids = ["dimension-0", "dimension-1", "dimension-2"]
        reg = stack(data, ids, dataset="image-1")
        image_data = image["original_metadata"]["ImageList"]["TagGroup0"]["ImageData"]
        dimension_tags = image_data["Calibrations"]["Dimension"]
        for i, (axis, a) in enumerate(zip(reg["axes"], axes, strict=True)):
            # StackBuilder may omit calibration for the slice index. The default
            # offset and step returned by RosettaSciIO are not physical evidence.
            if f"TagGroup{i}" not in dimension_tags:
                if a.get("units") or a["offset"] != 0 or a["scale"] != 1:
                    raise ValueError("Missing DM calibration tags for a calibrated axis")
                axis["coordinateType"] = "index"
                continue
            axis.update(origin=float(a["offset"]), step=float(a["scale"]))
            if a.get("units"):
                axis["unit"] = a["units"]
        return "rosettasciio", reg
    if family in ("edf", "cbf", "mar345", "marccd", "fit2d", "fit2d-mask", "kcd", "mpa", "ge-detector"):
        import fabio
        with fabio.open(str(path)) as image:
            return "fabio", stack(image.data, ["x", "y"])
    if family == "ndpi":
        import openslide
        with openslide.open_slide(path) as slide:
            data = np.asarray(slide.read_region((3841, 101370), 0, (3, 1)).convert("RGB"))
            reg = crop(data[:, :, 0], ["x", "y"], slide.dimensions)
            reg["selection"].update(x=3841, y=101370)
            reg.update(values=data.ravel().tolist(), tolerance=2)
            return "openslide-python", reg
    raise ValueError(f"No scalar selection for {path.name}")


def unpack_c1(payload, width, height):
    """Decode a checked MSB-first block with libtiff via Pillow. No re-encoding."""
    from io import BytesIO
    from PIL import Image
    if not (0 < width <= 1024 and 0 < height <= 1024 and 0 < len(payload) <= 8388608):
        raise ValueError("C1 block out of range")
    # TIFF Group 3, BlackIsZero, normal bit order, T4Options bit 0 selects 2D.
    tags = [(256, 4, width), (257, 4, height), (258, 3, 1), (259, 3, 3), (262, 3, 1),
            (266, 3, 1), (273, 4, 256), (277, 3, 1), (278, 4, height),
            (279, 4, len(payload)), (292, 4, 1)]
    header = struct.pack("<2sHIH", b"II", 42, 8, len(tags))
    header += b"".join(struct.pack("<HHII", tag, kind, 1, value)
                       for tag, kind, value in tags)
    with Image.open(BytesIO(header.ljust(256, b"\0") + payload)) as im:
        if im.mode != "1" or im.size != (width, height):
            raise ValueError("Expected a bilevel plane")
        return np.asarray(im, dtype=np.uint8)


def c1_reference(path):
    """Cross-check the single bilevel 2DH run-length target, including its exact pattern."""
    import rasterio
    from PIL import features
    from rasterio.enums import MaskFlags
    from rasterio.windows import Window

    data = path.read_bytes()
    if (data[:9] != b"NITF02.00" or data[354:369] != b"000404001000443" or
            data[777:783] != b"C12DH " or int(data[342:354]) != len(data) or
            int(data[369:379]) != len(data) - 847):
        raise ValueError("Unexpected C1 image segment")
    image = unpack_c1(data[847:], 1024, 1024)
    y, x = np.ogrid[:1024, :1024]
    pattern = (x + y >= 1024).astype(np.uint8)
    if not np.array_equal(image, pattern):
        raise ValueError("C1 diagonal run-length pattern changed")
    digest = hashlib.sha256(image.tobytes()).hexdigest()
    regions = []
    with rasterio.open(path) as ds:
        if (ds.tags().get("NITF_IC") != "C1" or ds.tags().get("NITF_ABPP") != "01" or
                ds.dtypes != ("uint8",) or ds.block_shapes != [(1024, 1024)] or
                ds.crs or ds.gcps[0] or ds.rpcs or not ds.transform.is_identity or
                ds.nodata is not None or ds.mask_flag_enums != ([MaskFlags.all_valid],) or
                not np.all(ds.read_masks(1) == 255)):
            raise ValueError("Unexpected NITF 2DH image metadata or mask")
        windows = [(407, 437, 5, 3), (584, 437, 5, 3), (1019, 0, 5, 5),
                   (0, 1020, 5, 4), (0, 0, 1024, 1024)]
        for x, y, w, h in windows:
            samples = ds.read(1, window=Window(x, y, w, h))
            if not np.array_equal(samples, image[y:y+h, x:x+w]):
                raise ValueError("GDAL and libtiff disagree on C1 pixels")
            region = dict(axes=[dict(id=a, length=1024, coordinateType="index") for a in ("x", "y")],
                          selection=dict(displayAxes=["x", "y"], x=x, y=y, width=w, height=h,
                                         fixedIndices=[]), sampleType="uint8", dataset="image-1")
            if samples.shape == image.shape:
                region["sha256"] = digest
            else:
                region["values"] = samples.ravel().tolist()
            regions.append(region)
    return dict(regions=regions, metadata=dict(pixelSpace=True),
                evidence=dict(implementation="rasterio", version=version("rasterio"),
                              operation="regions.py", result="success", canonicalOutputSha256=digest),
                pattern=dict(implementation="numpy", version=version("numpy"),
                             operation="regions.c1_reference: x + y >= 1024", result="success",
                             canonicalOutputSha256=hashlib.sha256(pattern.tobytes()).hexdigest()),
                cross_check=dict(implementation="libtiff", version=features.version("libtiff"),
                                 operation="regions.unpack_c1", result="success",
                                 canonicalOutputSha256=digest))


def rpc_reference(path):
    """Compare native bytes and RPC metadata without applying a camera model."""
    import rasterio
    import tifffile
    from rasterio.enums import MaskFlags
    from rasterio.windows import Window

    with rasterio.open(path) as ds, tifffile.TiffFile(path) as tf:
        page = tf.pages[0]
        tag = page.tags.get(50844)
        if (len(tf.pages) != 1 or tag is None or tag.dtype != 12 or tag.count != 92 or
                any(t in page.tags for t in (33550, 33922, 34264)) or
                not ds.transform.is_identity or ds.crs or ds.gcps[0]):
            raise ValueError("Expected a single RPC-only TIFF")
        # GDAL serializes the RPC domain as decimal text. Use the original
        # binary64 values for the exact digest, including both -1 errors.
        fields = ("ERR_BIAS ERR_RAND LINE_OFF SAMP_OFF LAT_OFF LONG_OFF HEIGHT_OFF "
                  "LINE_SCALE SAMP_SCALE LAT_SCALE LONG_SCALE HEIGHT_SCALE "
                  "LINE_NUM_COEFF LINE_DEN_COEFF SAMP_NUM_COEFF SAMP_DEN_COEFF").split()
        rpc = ds.tags(ns="RPC")
        numbers = [float(n) for key in fields for n in rpc[key].split()]
        if (len(numbers) != 92 or not np.isfinite(tag.value).all() or
                not np.allclose(numbers, tag.value, rtol=1e-14, atol=0)):
            raise ValueError("RPC metadata disagrees with GDAL")
        image = page.asarray()
        if (image.ndim != 2 or image.dtype not in (np.uint8, np.uint16) or ds.count != 1 or
                ds.nodata is not None or ds.mask_flag_enums != ([MaskFlags.all_valid],) or
                not np.all(ds.read_masks(1) == 255)):
            raise ValueError("Expected one all-valid unsigned band")
        regions = []
        h, w = image.shape
        for x, y, width, height in [(6, 7, 5, 3), (w-3, h-2, 3, 2), (0, 0, w, h)]:
            window = ds.read(1, window=Window(x, y, width, height))
            if not np.array_equal(window, image[y:y+height, x:x+width]):
                raise ValueError("TIFF pixels disagree with GDAL")
            axes = [dict(id=name, length=n, coordinateType="index")
                    for name, n in zip(["x", "y"], image.shape[::-1], strict=True)]
            selection = dict(displayAxes=["x", "y"], x=x, y=y, width=width,
                             height=height, fixedIndices=[])
            region = dict(axes=axes, selection=selection, sampleType=image.dtype.name)
            if window.shape == image.shape:
                region["sha256"] = hashlib.sha256(image.astype(image.dtype.newbyteorder(">")).tobytes()).hexdigest()
            else:
                region["values"] = window.ravel().tolist()
            regions.append(region)
        return dict(regions=regions, metadata=dict(pixelSpace=True,
                    rpcTagSha256=hashlib.sha256(struct.pack(">92d", *tag.value)).hexdigest()),
                    evidence=dict(implementation="rasterio", version=version("rasterio"),
                                  operation="regions.py", result="success",
                                  canonicalOutputSha256=regions[-1]["sha256"]))


def reference(path, family, domain, *, rpc_only=False, c1=False):
    if c1:
        if domain != "geo" or family != "nitf":
            raise ValueError("2DH checks require NITF")
        return c1_reference(path)
    if rpc_only:
        if domain != "geo" or family != "geotiff":
            raise ValueError("RPC-only checks require GeoTIFF")
        return rpc_reference(path)
    package, region = measure(path, family, domain)
    if family == "geotiff" and path.name == "wc2.1_10m_elev.tif":
        import rasterio
        windows = [region]
        with rasterio.open(path) as ds:
            for x in (ds.width-6, 0):
                location = ((636, 642), (x, x+6))
                values = ds.read(1, window=location)
                valid = ds.read_masks(1, window=location) != 0
                assert values.shape == (6, 6) and valid.any()
                windows.append(dict(region, selection=dict(region["selection"], x=x, y=636,
                    width=6, height=6), values=values.ravel().tolist(), validMask=valid.ravel().tolist()))
        region = windows
    evidence = dict(implementation=package, version=version(package), result="success",
                    operation="regions.py")
    return dict(evidence=evidence, regions=region if isinstance(region, list) else [region])


def verify(case, root):
    assets = case["assets"]
    for a in assets:
        path = root / a["path"]
        with path.open("rb") as stream:
            if path.stat().st_size != a["bytes"] or hashlib.file_digest(stream, "sha256").hexdigest() != a["sha256"]:
                raise ValueError(f"Input mismatch for {path}")
    options = {}
    if any(e["operation"] == "ome_stack.py" for e in case["certification"]["evidence"]):
        from ome_stack import reference as measure_case
    elif any(e["operation"] == "stac_control.py" for e in case["certification"]["evidence"]):
        from stac_control import reference as measure_case
    elif {e["operation"] for e in case["certification"]["evidence"]
          if not e["version"].startswith("reference-")} == {"hdf5_windows.py"}:
        from hdf5_windows import reference as measure_case
    elif any(e["operation"] == "instrument_maps.py" for e in case["certification"]["evidence"]):
        from instrument_maps import reference as measure_case
    elif any(e["operation"] == "cloud_zarr.py" for e in case["certification"]["evidence"]):
        from cloud_zarr import measure as measure_case
    elif any(e["operation"] == "weather.py" for e in case["certification"]["evidence"]):
        from weather import measure as measure_case
    elif any(e["operation"] == "mission_products.py" for e in case["certification"]["evidence"]):
        from mission_products import measure as measure_case
    elif any(e["operation"] == "satellites.py" for e in case["certification"]["evidence"]):
        from satellites import reference as measure_case
    elif any(e["operation"] == "additional.py" for e in case["certification"]["evidence"]):
        from additional import reference as measure_case
        options["pixel_space"] = "geo.pixel-space" in case["coverage"]["features"]
    else:
        measure_case = reference
        options["rpc_only"] = "geo.rpc-only" in case["coverage"]["features"]
        options["c1"] = "compression.ccitt-2dh" in case["coverage"]["features"]
    result = measure_case(root / case["layout"]["entrypoint"], case["format"]["family"], case["domain"], **options)
    for item in case["certification"]["evidence"]:
        if item["operation"] == result["evidence"]["operation"]:
            continue
        if item["operation"] == "measurements.py":
            from measurements import reference as supplemental
        elif item["operation"] == "hdf5_windows.py":
            from hdf5_windows import reference as supplemental
        elif item["operation"] == "bcf_measurements.py":
            from bcf_measurements import reference as supplemental
        else:
            continue
        extra = supplemental(root / case["layout"]["entrypoint"], case["format"]["family"], case["domain"])
        if extra["evidence"] != item:
            raise ValueError("Measurement digest or independent package version changed")
        if item["operation"] == "bcf_measurements.py":
            if extra["metadata"] != case["expected"]["metadata"]:
                raise ValueError("BCF stored spectrum or spatial counts changed")
            if any(e not in case["certification"]["evidence"] for e in extra["maps"]):
                raise ValueError("BCF map digest or independent package version changed")
        result["regions"].extend(extra["regions"])
    expected = case["expected"]["comparison"]["regions"]
    if result["evidence"]["operation"] in ("weather.py", "cloud_zarr.py") and result.get("metadata", {}) != case["expected"]["metadata"]:
        raise ValueError("Climate field metadata drift")
    if result["evidence"]["operation"] == "mission_products.py" and result["metadata"] != case["expected"]["metadata"]:
        raise ValueError("Changed satellite packing or unit")
    if result["evidence"]["operation"] == "ome_stack.py" and result["metadata"] != case["expected"]["metadata"]:
        raise ValueError("Changed NGFF axis order, image version or channels")
    if result["evidence"]["operation"] == "stac_control.py":
        if (result["metadata"] != case["expected"]["metadata"] or
                result["analysis"] != case["expected"]["comparison"].get("satellite") or
                any(e not in case["certification"]["evidence"] for e in result["outputs"])):
            raise ValueError("STAC control metadata, NDVI or mask changed")
    if result["evidence"]["operation"] == "satellites.py":
        if case["domain"] == "geo":
            from optical_analysis import measure
            analysis, evidence = measure(root / case["layout"]["entrypoint"], case["format"]["family"])
            if (analysis != case["expected"]["comparison"].get("satellite") or
                    any(e not in case["certification"]["evidence"] for e in evidence)):
                raise ValueError("Satellite analysis values, display digest or evidence changed")
        if result["metadata"] != case["expected"]["metadata"]:
            raise ValueError("Satellite calibration or acquisition metadata changed")
        if result.get("cross_check") and result["cross_check"] not in case["certification"]["evidence"]:
            raise ValueError("Missing independent TIFF strip measurement")
    if "compression.ccitt-2dh" in case["coverage"]["features"]:
        if (result.get("cross_check") not in case["certification"]["evidence"] or
                result.get("metadata") != case["expected"]["metadata"]):
            raise ValueError("NITF 2DH metadata or libtiff version drift")
        if result.get("pattern") not in case["certification"]["evidence"]:
            raise ValueError("Missing NITF 2DH pattern or NumPy version drift")
    if "geo.rpc-only" in case["coverage"]["features"] or "rpcTagSha256" in case["expected"]["metadata"]:
        if "geo.rpc-only" not in case["coverage"]["features"] or "metadata" not in result:
            raise ValueError("Missing RPC reference or coverage tag")
        evidence = dict(implementation="tifffile", version=version("tifffile"),
                        operation="regions.rpc_reference", result="success",
                        canonicalOutputSha256=result["evidence"]["canonicalOutputSha256"])
        if (evidence not in case["certification"]["evidence"] or
                result.get("metadata") != case["expected"]["metadata"]):
            raise ValueError("RPC tag or tifffile version drift")
    if "geo.unverified-registration" in case["coverage"]["features"]:
        cross_check = dict(implementation="zarr", version=version("zarr"),
                           operation="containers.unregistered_zarr", result="success")
        if cross_check not in case["certification"]["evidence"]:
            raise ValueError("Zarr cross-check version drift")
        attrs = json.loads((root / case["layout"]["entrypoint"]).read_text())["attributes"]
        raw = case["expected"]["metadata"]
        if (raw["unverifiedCrs"] != attrs["crs"] or
                json.loads(raw["unverifiedTransform"]) != attrs["transform"]):
            raise ValueError("Raw georeferencing attributes changed")
    # JSON.stringify can spell a large float as an integer literal (e.g. a
    # float32 netCDF fill value near 1e20). Compare the same binary64 numbers.
    for region in expected:
        if "values" in region and region["sampleType"].startswith("float"):
            region["values"] = [float(v) if v is not None else None for v in region["values"]]
    if (result["evidence"] not in case["certification"]["evidence"] or
            result["regions"] != expected):
        raise ValueError(f"Measurement or version drift for {case['id']}")


def selected_cases(catalog, case_id=None, collection=None):
    if collection is None:
        return [c for c in catalog["cases"] if case_id is None or case_id == c["id"]]
    definition = next((c for c in catalog["collections"] if c["id"] == collection), None)
    if definition is None:
        raise ValueError(f"Unknown collection {collection}")
    if definition["selectors"]:
        raise ValueError("Oracle replay by collection needs explicit case IDs")
    ids = set(definition["caseIds"]) - set(definition["exclusions"])
    cases = [c for c in catalog["cases"] if c["id"] in ids]
    if {c["id"] for c in cases} != ids:
        raise ValueError("Collection references missing cases")
    return cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--case", help="Check one case ID")
    selection.add_argument("--collection", help="Replay a collection with explicit case IDs")
    parser.add_argument("--local", action="store_true", help="Read only vendored and generated cases")
    args = parser.parse_args()
    total = 0
    catalog = json.loads(Path("generated/catalog.json").read_text())
    scripts = {"regions.py", "additional.py", "satellites.py", "mission_products.py",
               "weather.py", "cloud_zarr.py", "instrument_maps.py", "hdf5_windows.py", "stac_control.py", "ome_stack.py"}
    for case in selected_cases(catalog, args.case, args.collection):
        if args.local and any(a["storage"] == "external" for a in case["assets"]):
            continue
        if not any(e["operation"] in scripts for e in case["certification"]["evidence"]):
            if args.collection:
                sys.exit(f"No local oracle recipe for {case['id']}")
            continue
        verify(case, Path(".cache/materialized") / case["id"])
        total += 1
    if not total:
        sys.exit("No matching oracle cases")
    print(f"Verified {total} independent measurements")
