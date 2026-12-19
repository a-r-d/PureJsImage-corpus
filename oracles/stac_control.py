"""Generate and verify a tiny offline, offset-corrected STAC response."""
import hashlib
import json
from importlib.metadata import version

import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from optical_analysis import finish, pack_layers, ratio
from satellites import optical

ORIGIN = "https://scene.invalid"
BANDS = {"red": "B04", "nir": "B08", "scl": "SCL_20m"}


def generate():
    # Simulate the operation done by the provider before writing the files.
    y, x = np.indices((18, 18))
    red = (2200 + 3*x + 5*y - 1000).astype("uint16")
    nir = (3800 + 7*x + 2*y - 1000).astype("uint16")
    red[13, 13] = nir[16, 17] = 0
    scl = np.full((9, 9), 4, dtype="uint8")
    scl[6:, 6:] = [[4, 8, 5], [3, 1, 7], [6, 10, 11]]
    payloads, assets = {}, {}
    for key, array in (("red", red), ("nir", nir), ("scl", scl)):
        step = 20 if key == "scl" else 10
        transform = from_origin(499980, 4200000, step, step)
        with MemoryFile() as mem:
            with mem.open(driver="GTiff", width=array.shape[1], height=array.shape[0],
                          dtype=array.dtype, count=1, crs="EPSG:32610", transform=transform,
                          tiled=True, blockxsize=16, blockysize=16, nodata=0) as ds:
                ds.write(array, 1)
            data = mem.read()
        name = key + ".tif"
        payloads[name] = data
        band = dict(data_type=array.dtype.name, nodata=0, spatial_resolution=step)
        if key != "scl":
            band.update(scale=0.0001, offset=-0.1)
        assets[key] = {"href": ORIGIN + "/" + name, "type": "image/tiff", "roles": ["data"],
                       "raster:bands": [band], "file:size": len(data)}
    feature = dict(type="Feature", stac_version="1.0.0", id="generated-offset-applied",
                   geometry=None, collection="sentinel-2-l2a", links=[], assets=assets,
                   properties={"datetime": "2000-01-01T00:00:00Z", "proj:epsg": 32610,
                               "earthsearch:boa_offset_applied": True})
    collection = dict(type="FeatureCollection", features=[feature], links=[])
    payloads["page.json"] = (json.dumps(collection, sort_keys=True, separators=(",", ":")) + "\n").encode()
    return payloads


def reference(path, family, domain):
    if (family, domain, path.name) != ("sentinel2", "geo", "page.json"):
        raise ValueError("Expected the generated Sentinel-2 STAC control")
    for name, data in generate().items():
        if (path.parent / name).read_bytes() != data:
            raise ValueError(f"Offset control changed: {name}")
    item, = json.loads(path.read_bytes())["features"]
    if (item["collection"] != "sentinel-2-l2a" or
            item["properties"]["earthsearch:boa_offset_applied"] is not True):
        raise ValueError("The control must record the original offset as already applied")
    metadata = dict(calibrationApplied=False, productId=item["id"], datasetCount=3)
    regions = []
    values = {}
    grids = {}
    for key, name in BANDS.items():
        asset = item["assets"][key]
        band, = asset["raster:bands"]
        with rasterio.open(path.parent / (key + ".tif")) as ds:
            if ds.nodata != band["nodata"] or ds.crs.to_epsg() != item["properties"]["proj:epsg"]:
                raise ValueError("File disagrees with STAC page")
            grids[key] = ds.transform
            mask = key == "scl"
            regions.append(optical(ds, 1, name, 4 if mask else 13, 6 if mask else 13))
            raw = ds.read(1)
            metadata[name + ".color"] = "mask" if mask else key
            metadata[name + ".categorical"] = mask
            metadata[name + ".epsg"] = ds.crs.to_epsg()
            metadata[name + ".noData"] = "scalar"
            if mask:
                values[key] = raw
            else:
                if band["offset"] != -0.1 or band["scale"] != 0.0001:
                    raise ValueError("The original coefficients must remain declared")
                # Subtracting the declared 0.1 again would change the denominator.
                metadata[name + ".scale"] = band["scale"]
                metadata[name + ".offset"] = 0
                values[key] = np.where(raw == 0, np.nan, raw.astype(np.float64))
    region = dict(x=13, y=13, width=5, height=5)
    if grids["red"] != grids["nir"]:
        raise ValueError("Misregistered detector grids")
    rows, cols = np.indices((5, 5)) + 13
    world = rasterio.transform.xy(grids["red"], rows, cols)
    iy, ix = rasterio.transform.rowcol(grids["scl"], *world)
    codes = values["scl"][iy, ix].reshape(5, 5)
    quality = np.where(codes < 2, 255, np.isin(codes, (3, 8, 9, 10))).astype("uint8")
    crop = rasterio.windows.Window(region["x"], region["y"], region["width"], region["height"])
    transform = list(rasterio.windows.transform(crop, grids["red"]))[:6]
    ndvi = ratio(values["nir"][rows, cols], values["red"][rows, cols])
    samples, display = hashlib.sha256(), hashlib.sha256()
    windows = []
    for screened in (False, True):
        data = np.where(quality == 0, ndvi, np.nan) if screened else ndvi
        layers = pack_layers({"ndvi": ("ratio", data), "cloud-mask": ("code", quality)}, samples, display)
        windows.append(dict(region=region, maskClouds=screened, epsg=32610,
                            pixelToWorld=transform, pixelRegistration="pixel-is-area", layers=layers))
    analysis, outputs = finish(windows, samples, display)
    evidence = dict(implementation="rasterio", version=version("rasterio"), result="success",
                    operation="stac_control.py", notes=f"GDAL {rasterio.__gdal_version__}. Generated tiled GeoTIFFs.")
    return dict(regions=regions, metadata=metadata, evidence=evidence, analysis=analysis, outputs=outputs)
