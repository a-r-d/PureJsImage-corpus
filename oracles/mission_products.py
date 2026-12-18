"""Independent packed and physical values from the selected Earth observation products."""
from importlib.metadata import version

import netCDF4
import numpy as np
import rasterio


def measure(path, family, domain):
    regions = []
    metadata = {}
    modis = family == "geotiff"

    def capture(product, array, mask, scale, offset, unit, points, affine=None):
        h, w = array.shape
        for key, value in dict(scale=scale, offset=offset, unit=unit).items():
            metadata[f"{product}.{key}"] = value
        for x, y in [*points, (w-7, h-3)]:
            a = array[y:y+3, x:x+7]
            ok = mask[y:y+3, x:x+7]
            physical = (a.astype(np.float64)*scale+offset).astype(np.float32)
            for kind, samples in [("raw", a), ("values", physical)]:
                values = [float(v) if valid else None for v, valid in zip(samples.flat, ok.flat)]
                region = dict(dataset=f"{product}.{kind}", sampleType=samples.dtype.name,
                              selection=dict(x=x, y=y, width=7, height=3,
                                             displayAxes=["x", "y"], fixedIndices=[]),
                              axes=[dict(id="x", length=w), dict(id="y", length=h)],
                              values=a.ravel().tolist() if kind == "raw" else values,
                              validMask=ok.ravel().tolist(),
                              noData=(-3000 if modis else -1 if product == "goes-abi-c13" else -32768) if kind == "raw" else None)
                if affine:
                    region.update(pixelToWorld=list(affine)[:6], pixelRegistration="pixel-is-area")
                regions.append(region)

    if modis:
        for index, corner in [("NDVI", (1415, 2018)), ("EVI", (664, 2244))]:
            with rasterio.open(path.with_name(path.name.replace("_NDVI.tif", f"_{index}.tif"))) as ds:
                if ds.units != (index,) or ds.nodata != -3000 or ds.tags().get("AREA_OR_POINT") != "Area":
                    raise ValueError("Unexpected MOD13Q1 metadata")
                raw = ds.read(1)
                valid = (ds.read_masks(1) != 0) & (raw >= -2000) & (raw <= 10000)
                capture(index, raw, valid, .0001, 0, "ratio", [corner, (3069, 2559)], ds.transform)
    else:
        with netCDF4.Dataset(path) as ds:
            if "CMI" in ds.variables:
                product, variable, dims, corner = "goes-abi-c13", "CMI", ("y", "x"), (162, 136)
            elif getattr(ds, "instrument", "") == "VIIRS":
                product, variable, dims, corner = "viirs-lst", "LST", ("Rows", "Columns"), (1096, 131)
            else:
                product, variable, dims, corner = "sentinel3-slstr-lst", "LST", ("rows", "columns"), (891, 452)
            v = ds.variables[variable]
            if v.dimensions != dims or v.units not in ("K", "Kelvin"):
                raise ValueError("Unexpected temperature axes or unit")
            automatic = v[:]
            scale, offset = float(v.scale_factor), float(v.add_offset)
            v.set_auto_maskandscale(False)
            raw = v[:]
            valid = ~np.ma.getmaskarray(automatic)
            np.testing.assert_allclose(raw[valid]*scale + offset, automatic[valid], atol=.00005, rtol=0)
            capture(product, raw, valid, scale, offset, "K", [corner, (997, 499)])
    tool = "rasterio" if modis else "netCDF4"
    return dict(regions=regions, metadata=metadata, evidence=dict(
        implementation=tool, version=version(tool), result="success", operation="mission_products.py",
        notes=f"Stored int16, validity and unpacked float32 windows with NumPy {version('numpy')}."))
