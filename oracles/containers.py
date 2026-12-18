"""Array and HDF5 selections. Use file dimensions, dataset names and storage order."""
from contextlib import ExitStack
from zipfile import ZipFile

import numpy as np
from selection import indexed, samples


def hierarchy(path, family):
    import h5py
    with ExitStack() as stack:
        source = path
        if path.suffix.lower() == ".zip":
            archive = stack.enter_context(ZipFile(path))
            name = next(n for n in archive.namelist() if n.endswith(".emd"))
            source = stack.enter_context(archive.open(name))
        h = stack.enter_context(h5py.File(source, "r"))
        if family == "bdv":
            data = h["t00000/s00/0/cells"][...]
            result = samples(data, ["z", "y", "x"], dataset="t00000/s00")
        elif family == "ims":
            group = h["DataSet/ResolutionLevel 0/TimePoint 0/Channel 0"]
            data = group["Data"]
            width = int(group.attrs["ImageSizeX"])
            result = samples(data[:, :, :width], ["z", "y", "x"], dataset="TimePoint 0/Channel 0")
        elif family == "velox-emd":
            key = sorted(h["Data/Image"])[0]
            data = h["Data/Image"][key]["Data"][...]
            result = samples(data.T, ["frame", "y", "x"], dataset=key)
        elif family == "mat":
            result = samples(h["A"][...], ["column", "row"], dataset="A")
        elif family == "minc2":
            ds = h["minc-2.0/image/0/image"]
            axes = ds.attrs["dimorder"].decode().replace("space", "").split(",")
            # This time series is nearly uniform within a slice. Sample
            # across frames to expose a swapped time and spatial dimension.
            if axes[0] == "time":
                result = samples(np.moveaxis(ds[...], 0, -1), axes[1:] + ["time"], dataset="image")
            else:
                result = samples(ds[...], axes, dataset="image")
        elif family == "hspy":
            key = sorted(h["Experiments"])[0]
            result = indexed(h["Experiments"][key]["data"][...], dataset=key)
        elif family == "hdf5":
            result = indexed(h["f32"][...], dataset="/f32")
        elif family == "netcdf-4":
            key = next(k for k in ("air", "temp") if k in h)
            result = indexed(h[key][...], dataset="/" + key)
        elif family == "nexus":
            def signal(key, obj):
                if isinstance(obj, h5py.Group) and "data" in obj and obj.attrs.get("NX_class") in ("NXdata", b"NXdata"):
                    return obj.name
            group = h.visititems(signal)
            if not group and "entry1/testdata/nexustest_axistest1" in h:
                # This fixture intentionally omits NX_class. Select the array with named coordinate axes.
                group = "/entry1/testdata/nexustest_axistest1"
            if not group:
                raise ValueError("Missing NXdata group")
            result = indexed(h[group]["data"][...], dataset=group)
        elif family == "ncem-emd":
            def array(key, obj):
                if isinstance(obj, h5py.Dataset) and key.split("/")[-1] in ("data", "datacube", "realslice"):
                    return obj.name
            ds = h[h.visititems(array)]
            result = samples(ds[...], [f"dim{i+1}" for i in range(ds.ndim)], dataset=ds.parent.name)
        else:
            raise ValueError(f"No HDF5 profile for {family}")
    return "h5py", result


def legacy_records(root):
    """Unidata's ref_nc_test_netcdf4_4_0.nc has only root variables."""
    record = root.dimensions["Dr"]
    if (root.groups or not record.isunlimited() or len(record) != 2 or
            set(root.dimensions).intersection(root.variables)):
        raise ValueError("Expected two unregistered NetCDF-4 records")
    regions = []
    for key in ("br2", "sr23", "ir24", "f23", "dr32", "i22", "br22"):
        var = root.variables[key]
        dims = var.dimensions
        if var.size > 64 or var.ncattrs():
            raise ValueError(f"Unexpected legacy variable {key}")
        axes = [f"{name}#{i}" if dims.count(name) > 1 else name for i, name in enumerate(dims)]
        valid = ~np.ma.getmaskarray(var[:])
        var.set_auto_maskandscale(False)
        region = samples(var[:], axes, dataset=key)
        for axis in region["axes"]:
            axis["coordinateType"] = "index"
        selection = region["selection"]
        indices = tuple(item["index"] for item in selection["fixedIndices"])
        x, y = selection["x"], selection["y"]
        mask = valid[indices][y:y+selection["height"], x:x+selection["width"]]
        region.update(noData=var.get_fill_value().item(), validMask=mask.ravel().tolist())
        regions.append(region)
    return regions


def netcdf(path, family, *, pixel_space=False):
    from netCDF4 import Dataset
    with Dataset(path, "r") as root:
        if family == "netcdf-4" and pixel_space and "Dr" in root.dimensions and "br2" in root.variables:
            return "netCDF4", legacy_records(root)

        def variables(group):
            for var in group.variables.values():
                if var.ndim >= 2 and var.size and var.dtype.kind in "iuf" and "bounds" not in var.name:
                    yield var
            for child in group.groups.values():
                yield from variables(child)
        v = root["image"] if family == "minc1" else next(variables(root))
        v.set_auto_maskandscale(False)
        data = v[:]
        dimensions = list(v.dimensions)
        if family == "minc1":
            if getattr(v, "signtype", "") == "unsigned":
                data = data.view("u1")
            return "netCDF4", samples(data, [d.removesuffix("space") for d in dimensions], dataset="image")
        # Preserve file row order and encoded values, without GDAL's latitude flip.
        if dimensions[:2] == ["x", "y"]:
            data = np.moveaxis(data, (0, 1), (-1, -2))
            dimensions = dimensions[2:] + ["y", "x"]
        key = v.name if v.group().path == "/" else v.group().path + "/" + v.name
        region = samples(data, dimensions[:-2] + ["y", "x"], dataset=key)
        # Uniform CF coordinate vectors locate the sample nodes. Never infer
        # a global affine from just the endpoints of a nonuniform vector.
        xy = []
        vectors = []
        for dim in reversed(dimensions[-2:]):
            coord = v.group().variables.get(dim)
            if coord is None or coord.dimensions != (dim,) or coord.size < 2:
                break
            vector = coord[:].astype(float)
            if np.ma.is_masked(vector) or not np.isfinite(vector).all():
                break
            vectors.append((dim, vector, getattr(coord, "units", None)))
            if np.allclose(np.diff(vector), vector[1]-vector[0], atol=1e-12, rtol=1e-10):
                xy.append((float(vector[0]), float(vector[1]-vector[0])))
        if len(xy) == 2:
            (x, dx), (y, dy) = xy
            region.update(pixelRegistration="pixel-is-point", pixelToWorld=[dx, 0, x, 0, dy, y])
        elif (pixel_space and family == "netcdf-classic" and dimensions[-2:] == ["y", "x"]
              and not any(dim in v.group().variables for dim in ("x", "y"))
              and not getattr(v, "coordinates", "")):
            # Named dimensions allow index reads without a geographic origin.
            # Never replace a partial or malformed coordinate vector with indices.
            region = samples(data, dimensions, dataset=key)
            for axis in region["axes"]:
                name = axis["id"]
                coordinate = v.group().variables.get(name)
                if coordinate is None:
                    axis["coordinateType"] = "index"
                elif coordinate.dimensions == (name,) and coordinate.size <= 4096:
                    coordinate.set_auto_maskandscale(False)
                    axis.update(coordinateType="lookup", lookup=coordinate[:].tolist())
        elif pixel_space:
            if len(vectors) != 2 or any(len(v) > 4096 for _, v, _ in vectors):
                raise ValueError("Pixel-space CF checks require two bounded coordinate vectors")
            # Preserve the native coordinate names and every sample location.
            region = samples(data, dimensions, dataset=key)
            for axis, (dim, vector, unit) in zip(region["axes"][:2], vectors, strict=True):
                if axis["id"] != dim:
                    raise ValueError("Unexpected CF coordinate order")
                axis.update(coordinateType="lookup", lookup=vector.tolist())
                if unit:
                    axis["unit"] = unit
        return "netCDF4", region


def zarr_store(path, family):
    import zarr
    from zarr.storage import ZipStore
    if path.name == "zarr.json":
        group = zarr.open_group(str(path.parent), mode="r")
        ome = group.attrs["ome"]
        image, = ome["multiscales"]
        level, = image["datasets"]
        array = group[level["path"]]
        names = [axis["name"] for axis in image["axes"]]
        if (ome["version"] != "0.5" or list(array.metadata.dimension_names) != names
                or names != ["y", "x"] or any(a["type"] != "space" for a in image["axes"])):
            raise ValueError("Inconsistent NGFF 0.5 spatial axes")
        scale, translation = level["coordinateTransformations"]
        if scale["type"] != "scale" or translation["type"] != "translation":
            raise ValueError("Expected scale followed by translation")
        region = samples(array[:], names)
        for axis, meta, step, origin in zip(reversed(region["axes"]), image["axes"],
                                          scale["scale"], translation["translation"], strict=True):
            axis.update(unit=meta["unit"], step=step, origin=origin, coordinateType="linear")
        return "zarr", region
    with ZipStore(path, mode="r") as store:
        if family == "zspy":
            array = zarr.open_array(store=store, path="Experiments/__unnamed__/data", mode="r")
            return "zarr", indexed(array[:], dataset="__unnamed__")
        array = zarr.open_array(store=store, path="left/0", mode="r")
        return "zarr", samples(array[:], ["y", "x"], dataset="left")


def asdf_image(path):
    import asdf
    with asdf.open(path) as doc:
        name = "image" if "image" in doc.tree else "arr"
        return "asdf", samples(np.asarray(doc.tree[name]), ["y", "x"], dataset=name)


def unregistered_zarr(path):
    """Check legacy labels and numeric access separately from registration."""
    import rasterio
    import zarr
    from rasterio.windows import Window

    array = zarr.open_array(str(path.parent), mode="r")
    labels = array.attrs["_ARRAY_DIMENSIONS"]
    if (array.metadata.dimension_names is not None or labels != ["y", "x"] or
            array.shape != (2, 3) or array.dtype != np.dtype("<i2")):
        raise ValueError("Unexpected legacy Zarr dimensions or type")
    regions = []
    with rasterio.open(path) as ds:
        if (ds.driver != "Zarr" or ds.count != 1 or ds.crs or ds.gcps[0] or ds.rpcs or
                not ds.transform.is_identity or ds.nodata != array.fill_value):
            raise ValueError("Review Zarr registration and fill metadata")
        for x, y, width, height in [(0, 0, 3, 2), (1, 1, 2, 1), (2, 0, 1, 2)]:
            window = Window(x, y, width, height)
            data = ds.read(1, window=window)
            valid = ds.read_masks(1, window=window) != 0
            raw = array[y:y+height, x:x+width]
            if (data.dtype != raw.dtype or not np.array_equal(data, raw) or
                    not np.array_equal(valid, raw != array.fill_value)):
                raise ValueError("Zarr window disagrees with GDAL")
            region = samples(data, labels, dataset="pixels")
            region["selection"].update(x=x, y=y)
            for axis in region["axes"]:
                axis.update(length=array.shape[labels.index(axis["id"])], coordinateType="index")
            region.update(noData=ds.nodata, validMask=valid.ravel().tolist())
            regions.append(region)
    return "rasterio", regions


def geo(path, family):
    import rasterio
    if path.suffix == ".hdr":
        path = path.with_suffix(".bin")
    # ASCII grids have no integer type declaration. Preserve decimal precision.
    with rasterio.Env(AAIGRID_DATATYPE="Float64"), rasterio.open(path) as ds:
        if family in ("geo-envi", "envi"):
            region = samples(ds.read(), ["channel", "y", "x"])
        elif family == "geotiff" and ds.dtypes[0] in ("complex_int16", "complex64"):
            if ds.count != 1 or ds.nodata is not None or not np.all(ds.read_masks(1) == 255):
                raise ValueError("Expected one unmasked complex GeoTIFF band")
            data = ds.read(1)
            pairs = np.stack((data.real, data.imag), axis=-1)
            # Rasterio exposes CInt16 as complex64. Only restore the stored
            # component type after proving every value survives the conversion.
            if ds.dtypes[0] == "complex_int16":
                integers = pairs.astype(np.int16)
                if not np.array_equal(pairs, integers):
                    raise ValueError("CInt16 samples must be exact signed 16-bit integers")
                pairs = integers
            region = samples(pairs, ["y", "x"], components=True)
            region["selection"]["sourceBands"] = [0, 1]
            if ds.tags().get("AREA_OR_POINT") != "Area" or ds.transform.is_identity:
                raise ValueError("Expected an area-registered complex GeoTIFF")
            region["pixelRegistration"] = "pixel-is-area"
        else:
            region = samples(ds.read(1), ["y", "x"])
        if family != "envi" and not ds.transform.is_identity:
            affine = list(ds.transform)[:6]
            if family == "srtm-hgt":
                # HGT nodes are at sample centers, including the tile boundary.
                affine[2], affine[5] = map(float, ds.xy(0, 0))
                region["pixelRegistration"] = "pixel-is-point"
            region["pixelToWorld"] = affine
        if family not in ("envi", "geo-envi") and ds.nodata is not None and not ds.dtypes[0].startswith("complex"):
            s = region["selection"]
            mask = ds.read_masks(1, window=rasterio.windows.Window(s["x"], s["y"], s["width"], s["height"]))
            region.update(noData=None if np.isnan(ds.nodata) else ds.nodata,
                          validMask=(mask != 0).ravel().tolist())
        return "rasterio", region


def grib(path):
    import eccodes as ec
    with path.open("rb") as stream:
        handle = ec.codes_grib_new_from_file(stream)
        try:
            width, height = (ec.codes_get_long(handle, k) for k in ("Ni", "Nj"))
            data = ec.codes_get_values(handle)
            if width * height != data.size:
                raise ValueError("Non-rectangular GRIB field")
            if ec.codes_get_long(handle, "jPointsAreConsecutive"):
                field = data.reshape(width, height).T
            else:
                field = data.reshape(height, width)
            axes = ["latitude", "longitude"] if ec.codes_get(handle, "gridType") == "regular_ll" else ["y", "x"]
            return "eccodes", samples(field, axes)
        finally:
            ec.codes_release(handle)
