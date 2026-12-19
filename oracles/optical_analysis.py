"""Independent reference for calibrated satellite measurements and their default display."""

import hashlib
import re
from importlib.metadata import version
from xml.etree import ElementTree as ET

import numpy as np
import rasterio
from rasterio.windows import Window

# Display choices, not sensor properties. Interpolate evenly spaced RGB stops.
RAMPS = {
    "ndvi": [(90, 50, 25), (243, 232, 195), (4, 101, 49)],
    "ndwi": [(128, 87, 46), (243, 239, 215), (7, 92, 165)],
    "surface-temperature": [(29, 53, 133), (74, 191, 204), (255, 232, 125), (201, 42, 32)],
}


def display(name, values):
    data = values.astype(np.float64)
    if name == "cloud-mask":
        valid = data != 255
        rgb = np.repeat(data[..., None] * 255, 3, axis=2)
    elif data.ndim == 3:
        valid = np.isfinite(data).all(axis=2)
        rgb = np.clip(data / 0.3, 0, 1) * 255
    else:
        valid = np.isfinite(data)
        lo, hi = (270, 330) if name == "surface-temperature" else (-1, 1)
        colors = np.asarray(RAMPS[name])
        positions = np.linspace(lo, hi, len(colors))
        rgb = np.stack([np.interp(data, positions, channel) for channel in colors.T], axis=2)
    rgba = np.zeros((*valid.shape, 4), dtype=np.uint8)
    rgba[valid, :3] = np.floor(rgb[valid] + 0.5).astype(np.uint8)
    rgba[valid, 3] = 255
    return rgba.tobytes()


def ratio(a, b):
    # Integer reflectance numerators share a denominator within each acquisition.
    return np.divide(a-b, a+b, out=np.full(a.shape, np.nan), where=(a+b != 0))


def pack_layers(arrays, samples, digest):
    layers = []
    for name, (unit, data) in arrays.items():
        if name != "cloud-mask":
            data = data.astype("<f4")
            data[data == 0] = 0
            data.view("<u4")[np.isnan(data)] = 0x7FC00000
        samples.update(data.tobytes())
        digest.update(display(name, data))
        layer = dict(product=name, unit=unit)
        if data.shape[0] * data.shape[1] <= 1024:
            layer["values"] = [v if np.isfinite(v) else None for v in data.ravel().tolist()]
        layers.append(layer)
    return layers


def finish(windows, samples, digest):
    evidence = [dict(implementation="numpy", version=version("numpy"), result="success",
                     operation="optical_analysis.py", canonicalOutputSha256=h.hexdigest(),
                     notes=f"Rasterio native samples. {label} in window and layer order.")
                for h, label in [(samples, "Little-endian float32 measurements and uint8 masks"),
                                 (digest, "Concatenated RGBA8 display pixels")]]
    return dict(windows=windows, samplesSha256=samples.hexdigest(), rgbaSha256=digest.hexdigest()), evidence


def measure(path, family):
    s2 = family == "sentinel2"
    if s2:
        doc = ET.parse(path)
        q = int(doc.findtext(".//BOA_QUANTIFICATION_VALUE"))
        offsets = {int(el.attrib["band_id"]): int(el.text) for el in doc.findall(".//BOA_ADD_OFFSET")}
        if q != 10000:
            raise ValueError("Unexpected quantification")
        bands = ["B02", "B03", "B04", "B08"]
        paths = [next(path.parent.rglob(f"*_{b}_10m.jp2")) for b in bands]
        quality, = path.parent.rglob("*_SCL_20m.jp2")
        locations = [(13, 21, False), (13, 21, True), (2469, 71, False), (2403, 5490, False)]
    else:
        mtl = path.read_text()
        def params(key):
            group = mtl.split(f"GROUP = LEVEL2_SURFACE_{key}_PARAMETERS\n")[1].split("END_GROUP")[0]
            return dict(re.findall(r"(\w+) = ([^\s]+)", group))
        sr = params("REFLECTANCE")
        temp = params("TEMPERATURE")
        legacy = path.name.startswith(("LE07_", "LT04_", "LT05_"))
        bands = ["SR_B1", "SR_B2", "SR_B3", "SR_B4"] if legacy else ["SR_B2", "SR_B3", "SR_B4", "SR_B5"]
        paths = [next(path.parent.glob(f"*_{b}.TIF")) for b in bands]
        quality, = path.parent.glob("*_QA_PIXEL.TIF")
        locations = [(3500, 3200, False), (6600, 1198, True), (2363, 263, True),
                     (1294, 1024, False), (5901, 1419, False)]
    crops = [(2048, 0)] if s2 else [(3700, 1860), (5380, 1410)]
    digest = hashlib.sha256()
    samples = hashlib.sha256()
    windows = []
    selections = [(x, y, 7, 3, screened) for x, y, screened in locations]
    selections.extend((x, y, 600, 420, False) for x, y in crops)
    if s2:
        # Two views of a cirrus boundary and a separate data/fill edge.
        # The latter spans the 5120 tile seam on the 10 m grid.
        selections.extend([(2061, 233, 9, 5, False), (2061, 233, 9, 5, True),
                           (2499, 5117, 9, 5, False)])
    for x, y, width, height, screened in selections:
        window = Window(x, y, width, height)
        with rasterio.open(paths[0]) as ds:
            crs, affine = ds.crs, ds.transform
            transform = list(ds.window_transform(window))[:6]
            if not s2:
                transform[2], transform[5] = map(float, ds.xy(y, x))
            rows, cols = np.indices((height, width))
            centers = rasterio.transform.xy(affine, rows+y, cols+x)
        with rasterio.open(quality) as qa:
            if qa.crs != crs:
                raise ValueError("Mismatched quality CRS")
            # Locate class pixels via world coordinates, including odd crop origins.
            rows, cols = rasterio.transform.rowcol(qa.transform, *centers)
            top, left = rows.min(), cols.min()
            quality_window = Window(left, top, int(np.ptp(cols))+1, int(np.ptp(rows))+1)
            raw = qa.read(1, window=quality_window)[rows-top, cols-left].reshape(height, width)
            if s2:
                mask = np.where(raw < 2, 255, np.isin(raw, [3, 8, 9, 10]))
            else:
                bits = np.unpackbits((raw & 255).astype(np.uint8)[..., None], axis=-1, bitorder="little")
                mask = np.where(bits[..., 0], 255, bits[..., [1, 3, 4] if legacy else [1, 2, 3, 4]].any(axis=-1))
            mask = mask.astype(np.uint8)
        def read(file):
            with rasterio.open(file) as src:
                if src.crs != crs or src.transform != affine:
                    raise ValueError("Mismatched input grid")
                a = src.read(1, window=window).astype(np.float64)
                a[a == 0] = np.nan
                if screened:
                    a[mask != 0] = np.nan
                return a
        reflectances = []
        for name, file in zip(bands, paths):
            number = int(name[-1])
            a = read(file)
            if s2:
                reflectances.append(a + offsets[number-1])
            else:
                if (float(sr[f"REFLECTANCE_MULT_BAND_{number}"]) != .0000275 or
                        float(sr[f"REFLECTANCE_ADD_BAND_{number}"]) != -.2):
                    raise ValueError("Unexpected Landsat calibration")
                reflectances.append(11*a - 80000)
        blue, green, red, nir = reflectances
        def rgb(*channels):
            data = np.stack(channels, axis=2) / (q if s2 else 400000)
            data[~np.isfinite(data).all(axis=2)] = np.nan
            return data
        arrays = {"ndvi": ("ratio", ratio(nir, red)), "ndwi": ("ratio", ratio(green, nir)),
                  "true-color": ("reflectance", rgb(red, green, blue)),
                  "false-color": ("reflectance", rgb(nir, red, green)),
                  "cloud-mask": ("code", mask)}
        if not s2:
            thermal = "ST_B6" if legacy else "ST_B10"
            dn = read(next(path.parent.glob(f"*_{thermal}.TIF")))
            arrays["surface-temperature"] = ("K", dn * float(temp[f"TEMPERATURE_MULT_BAND_{thermal}"])
                                              + float(temp[f"TEMPERATURE_ADD_BAND_{thermal}"]))
        layers = pack_layers(arrays, samples, digest)
        windows.append(dict(region=dict(x=x, y=y, width=width, height=height), maskClouds=screened,
                            pixelToWorld=transform, epsg=crs.to_epsg(),
                            pixelRegistration="pixel-is-area" if s2 else "pixel-is-point", layers=layers))
    return finish(windows, samples, digest)
