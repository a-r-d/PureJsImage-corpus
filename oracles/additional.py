"""Independent numerical checks for datasets originally admitted for compatibility only."""
from importlib.metadata import version

import numpy as np

import containers
import signals
import microscopy
from selection import calibration, indexed, samples


def measure(path, family, domain, *, pixel_space=False):
    if family in signals.PLUGINS:
        return signals.signal_region(path, family)
    if family in signals.SURFACES:
        return signals.surface(path, family)
    if family == "nanonis-sxm":
        return signals.sxm(path)
    if family == "igor-binary-wave":
        return signals.igor(path)
    if family in ("netcdf-classic", "netcdf-cf", "minc1") or (domain == "geo" and family == "netcdf-4"):
        return containers.netcdf(path, family, pixel_space=pixel_space)
    if domain == "geo" and family == "geozarr" and pixel_space:
        return containers.unregistered_zarr(path)
    if domain == "geo" or family in ("envi", "vicar"):
        return containers.geo(path, family)
    if family in ("grib1", "grib2"):
        return containers.grib(path)
    if family == "asdf":
        return containers.asdf_image(path)
    if family in ("zspy", "ome-zarr"):
        return containers.zarr_store(path, family)
    if family in ("bdv", "ims", "mat", "nexus", "velox-emd", "ncem-emd", "hspy", "netcdf-4", "minc2", "hdf5"):
        return containers.hierarchy(path, family)
    if family == "panta-rhei":
        # Ignore pickled instrument metadata. Read only the numeric member.
        with np.load(path, allow_pickle=False) as archive:
            return "numpy", indexed(archive["data"])
    if family in ("nifti", "mgh", "par-rec"):
        import nibabel as nib
        data = nib.load(path).dataobj.get_unscaled()
        axes = ["x", "y"] if data.ndim == 2 else ["voxel-x", "voxel-y", "voxel-z", "frame" if family == "mgh" else "dynamic"]
        return "nibabel", samples(data.T, axes[::-1])
    if family == "dicom":
        import pydicom
        doc = pydicom.dcmread(path)
        data = doc.pixel_array
        if doc.get("DimensionOrganizationType") == "TILED_FULL":
            # In a full tiled pyramid the column index varies fastest, followed
            # by row, focal plane and optical path. Drop rectangular edge padding.
            w, h = int(doc.TotalPixelMatrixColumns), int(doc.TotalPixelMatrixRows)
            cols, rows = (w+doc.Columns-1)//doc.Columns, (h+doc.Rows-1)//doc.Rows
            frames = data.reshape(int(doc.NumberOfOpticalPaths), int(doc.TotalPixelMatrixFocalPlanes),
                                  rows, cols, doc.Rows, doc.Columns, doc.SamplesPerPixel)
            image = frames.transpose(0, 1, 2, 4, 3, 5, 6).reshape(*frames.shape[:2], rows*doc.Rows, cols*doc.Columns, -1)
            return "pydicom", samples(image[:, :, :h, :w], ["optical-path", "z", "y", "x"], components=True, dataset="slide")
        return "pydicom", samples(data, ["y", "x"])
    if family == "xisf":
        from xisf import XISF
        data = XISF(str(path)).read_image(0)
        return "xisf", samples(data, ["y", "x"], components=True)
    if family == "cbf":
        header, payload = path.read_bytes().split(b"\x0c\x1a\x04\xd5", 1)
        width, height = (int(header.split(key)[1].split()[0]) for key in
                         (b"X-Binary-Size-Fastest-Dimension:", b"X-Binary-Size-Second-Dimension:"))
        deltas = np.frombuffer(payload, np.int8, width*height)
        if b"x-CBF_BYTE_OFFSET" not in header or -128 in deltas:
            raise ValueError("Expected short byte-offset deltas")
        data = deltas.cumsum().reshape(height, width)
        if data.min() < 0 or data.max() > 255:
            raise ValueError("Invalid unsigned detector samples")
        return "numpy", samples(data.astype(np.uint8), ["y", "x"])
    if family == "gsf":
        header, _ = path.read_bytes().split(b"\0", 1)
        meta = dict(s.split(" = ") for s in header.decode().splitlines()[1:])
        data = np.fromfile(path, "<f4", offset=(len(header)//4+1)*4)
        region = samples(data.reshape(int(meta["YRes"]), int(meta["XRes"])), ["y", "x"])
        for dim in ("X", "Y"):
            calibration(region, dim.lower(), step=float(meta[dim+"Real"])/int(meta[dim+"Res"]),
                        unit=meta["XYUnits"])
        return "numpy", region
    if family == "meta-image":
        meta = dict(s.split(" = ") for s in path.read_text().splitlines())
        if meta["ElementType"] != "MET_SHORT" or meta["ElementDataFile"] != "tiny.raw":
            raise ValueError("Expected detached signed short volume")
        w, h = map(int, meta["DimSize"].split())
        raw = np.fromfile(path.with_name("tiny.raw"), ">i2" if meta["ElementByteOrderMSB"] == "True" else "<i2")
        return "numpy", samples(raw.reshape(h, w), ["y", "x"])
    if family in ("fits", "npy", "nrrd", "mrc"):
        from regions import measure as existing
        return existing(path, family, domain)
    return microscopy.measure(path, family)


def reference(path, family, domain, *, pixel_space=False):
    package, region, *notes = measure(path, family, domain, pixel_space=pixel_space)
    evidence = dict(implementation=package, version=version(package), operation="additional.py", result="success")
    if notes:
        evidence["notes"], = notes
    if isinstance(region, list):
        return dict(evidence=evidence, regions=region)
    if "sha256" in region:
        evidence["canonicalOutputSha256"] = region["sha256"]
    return dict(evidence=evidence, regions=[region])
