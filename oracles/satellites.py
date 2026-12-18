"""Read the three pinned acquisitions without calling a PureJsImage reader."""

import hashlib
import json
import re
from importlib.metadata import version
from xml.etree import ElementTree as ET

import numpy as np
import rasterio
import tifffile
from rasterio.windows import Window


def window(ds, band, x, y, width=5, height=3):
    selection = dict(displayAxes=["x", "y"], fixedIndices=[], x=x, y=y, width=width, height=height)
    a = ds.read(band, window=Window(x, y, width, height))
    if a.shape != (height, width):
        raise ValueError("Truncated window")
    return selection, a


def optical(ds, i, name, x, y, *, point=False, jp2=None):
    selection, a = window(ds, i, x, y)
    if not ds.crs.to_epsg():
        raise ValueError("Expected registered imagery")
    if jp2:
        with rasterio.open(jp2) as image:
            direct = window(image, 1, x, y)[1]
            if (image.shape, image.transform, image.crs) != (ds.shape, ds.transform, ds.crs):
                raise ValueError("JP2 and SAFE grids disagree")
            np.testing.assert_array_equal(direct, a)
            # GDAL promotes byte masks in the mixed-depth SAFE subdataset.
            a = direct
    transform = list(ds.transform)[:6]
    if point:
        if ds.tags().get("AREA_OR_POINT") != "Point":
            raise ValueError("Expected a point-registered Landsat acquisition")
        transform[2], transform[5] = map(float, ds.xy(0, 0))
    region = dict(dataset=name, sampleType=a.dtype.name, selection=selection,
                  axes=[dict(id="x", length=ds.width), dict(id="y", length=ds.height)],
                  values=a.ravel().tolist(), pixelToWorld=transform,
                  pixelRegistration="pixel-is-point" if point else "pixel-is-area")
    if point:
        fill = ds.nodata
        mask = ds.read_masks(i, window=Window(x, y, 5, 3))
        np.testing.assert_array_equal(mask != 0, a != fill)
    else:
        # The SAFE image fill code does not apply to QI probability masks.
        fill = None if name.startswith("MSK_") else 0
    if fill is not None:
        region.update(noData=int(fill), validMask=(a != fill).ravel().tolist())
    return region


def sentinel2(path):
    root = ET.parse(path)
    if not any(e.findtext("SPECIAL_VALUE_TEXT") == "NODATA" and
               e.findtext("SPECIAL_VALUE_INDEX") == "0" for e in root.findall(".//Special_Values")):
        raise ValueError("Missing SAFE fill declaration")
    q = float(root.findtext(".//BOA_QUANTIFICATION_VALUE"))
    offsets = {int(e.attrib["band_id"]): int(e.text) for e in root.findall(".//BOA_ADD_OFFSET")}
    names = "B01 B02 B03 B04 B05 B06 B07 B08 B8A B09 B10 B11 B12".split()
    classes = sorted((int(c.findtext("SCENE_CLASSIFICATION_INDEX")), c.findtext("SCENE_CLASSIFICATION_TEXT"))
                     for c in root.findall(".//Scene_Classification_ID"))
    metadata = dict(datasetCount=24, productId=root.findtext(".//PRODUCT_URI"), calibrationApplied=False)
    regions = []
    with rasterio.open(path) as product:
        grids = product.subdatasets
    for grid in grids:
        if not re.search(r":(10|20|60)m:EPSG_32610$", grid):
            continue
        resolution = grid.split(":")[-2]
        with rasterio.open(grid) as ds:
            for i in ds.indexes:
                raw = ds.tags(i).get("BANDNAME", "")
                locations = [(13, 21)]
                if raw in ("CLD", "SNW"):
                    name = f"MSK_{raw}PRB_{resolution}"
                    file, = path.parent.glob(f"GRANULE/*/QI_DATA/{name}.jp2")
                    metadata[name + ".scale"] = 1
                    metadata[name + ".offset"] = 0
                    metadata[name + ".unit"] = "%"
                    metadata[name + ".noData"] = "none"
                    if raw == "SNW":
                        locations = [(1754, 354)] if resolution == "20m" else [(582, 117)]
                else:
                    if raw in ("AOT", "WVP", "SCL"):
                        name = f"{raw}_{resolution}"
                        if raw == "SCL":
                            metadata[name + ".classes"] = json.dumps(classes, separators=(",", ":"))
                            metadata[name + ".categorical"] = True
                        else:
                            quantification = root.find(f".//{raw}_QUANTIFICATION_VALUE")
                            metadata[name + ".scale"] = 1 / float(quantification.text)
                            metadata[name + ".offset"] = 0
                            if quantification.attrib["unit"] != "none":
                                metadata[name + ".unit"] = quantification.attrib["unit"]
                    elif re.fullmatch(r"B[1-9]|B8A|B1[12]", raw):
                        name = "B" + raw[1:].zfill(2)
                        metadata[name + ".scale"] = 1 / q
                        metadata[name + ".offset"] = offsets[names.index(name)] / q
                    else:
                        raise ValueError(f"Unexpected GDAL band {raw}")
                    stem = name if name.endswith("m") else f"{name}_{resolution}"
                    file, = path.parent.glob(f"GRANULE/*/IMG_DATA/R{resolution}/*_{stem}.jp2")
                metadata[name + ".epsg"] = ds.crs.to_epsg()
                if name == "B08":
                    locations += [(1022, 1023), (2403, 5490), (ds.width - 5, ds.height - 3)]
                if name == "B11":
                    locations += [(638, 639), (1200, 2745)]
                if name == "B01":
                    locations += [(190, 191), (398, 915)]
                if name == "SCL_20m":
                    locations.append((1200, 2745))
                for x, y in locations:
                    regions.append(optical(ds, i, name, x, y, jp2=file))
    if (len({r["dataset"] for r in regions}) != metadata["datasetCount"] or
            {r["dataset"] for r in regions if r["dataset"].startswith("B")} != set(names) - {"B10"}):
        raise ValueError("Incomplete SAFE native band set")
    return regions, metadata


def landsat(path):
    text = path.read_text()
    def group(name):
        body = text.split(f"GROUP = {name}\n", 1)[1].split("END_GROUP", 1)[0]
        return dict(re.findall(r'^\s*(\w+) = "?([^"\s]+)', body, re.M))
    files = group("PRODUCT_CONTENTS")
    factors = group("LEVEL2_SURFACE_REFLECTANCE_PARAMETERS")
    grid = group("PROJECTION_ATTRIBUTES")
    thermal = group("LEVEL2_SURFACE_TEMPERATURE_PARAMETERS")
    # USGS Collection 2 Level-2 Science Product Guide, intermediate bands.
    ancillaries = {"ST_ATRAN": (.0001, None), "ST_EMIS": (.0001, None), "ST_EMSD": (.0001, None),
                   "ST_QA": (.01, "K"), "ST_CDIST": (.01, "km"),
                   **{n: (.001, "W/(m² sr µm)") for n in ("ST_TRAD", "ST_DRAD", "ST_URAD")}}
    legacy = path.name.startswith(("LE07_", "LT04_", "LT05_"))
    metadata = dict(datasetCount=8 if legacy else 19, productId=files["LANDSAT_PRODUCT_ID"], calibrationApplied=False)
    regions = []
    filenames = [f for f in files.values() if f.endswith(".TIF")]
    if legacy:
        selected = {"SR_B1", "SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B7", "ST_B6", "QA_PIXEL"}
        filenames = [f for f in filenames if f.removeprefix(files["LANDSAT_PRODUCT_ID"] + "_")[:-4] in selected]
    if len(set(filenames)) != metadata["datasetCount"]:
        raise ValueError("Expected all 19 Landsat bands")
    for file in filenames:
        name = file.removeprefix(files["LANDSAT_PRODUCT_ID"] + "_")[:-4]
        with rasterio.open(path.with_name(file)) as ds:
            metadata[name + ".epsg"] = ds.crs.to_epsg()
            for key, x, y in [("UL", 0, 0), ("UR", ds.width-1, 0),
                              ("LL", 0, ds.height-1), ("LR", ds.width-1, ds.height-1)]:
                corner = [float(grid[f"CORNER_{key}_PROJECTION_{axis}_PRODUCT"]) for axis in "XY"]
                np.testing.assert_array_equal(ds.xy(y, x), corner)
            locations = [(1294, 1024)]
            if name in ("QA_PIXEL", "QA_RADSAT", "SR_QA_AEROSOL"):
                metadata[name + ".categorical"] = True
                metadata[name + ".color"] = "mask"
                metadata[name + ".noData"] = "none"
                if name == "QA_PIXEL":
                    locations += [(3500, 3200), (1251, 1280), (ds.width-5, ds.height-3)]
                if name == "QA_RADSAT":
                    locations = [(3572, 709)]
            elif name in ("ST_B10", "ST_B6"):
                metadata[name + ".scale"] = float(thermal[f"TEMPERATURE_MULT_BAND_{name}"])
                metadata[name + ".offset"] = float(thermal[f"TEMPERATURE_ADD_BAND_{name}"])
                metadata[name + ".unit"] = "K"
                locations = [(6600, 1198), (3500, 3200)]
            elif name in ancillaries:
                if name == "ST_QA":
                    locations = [(6600, 1198)]
                scale, unit = ancillaries[name]
                metadata[name + ".scale"] = scale
                metadata[name + ".offset"] = 0
                if unit:
                    metadata[name + ".unit"] = unit
            elif re.fullmatch(r"SR_B[1-7]", name):
                i = int(name[-1])
                locations.append((3500, 3200))
                metadata[name + ".scale"] = float(factors[f"REFLECTANCE_MULT_BAND_{i}"])
                metadata[name + ".offset"] = float(factors[f"REFLECTANCE_ADD_BAND_{i}"])
                if i == 4:
                    locations.append((6600, 1198))
                if i == 5:
                    locations.append((3582, 3327))
            else:
                raise ValueError(f"Unexpected band {name}")
            for x, y in locations:
                regions.append(optical(ds, 1, name, x, y, point=True))
    if legacy:
        for x, y in [(1294, 1024), (3500, 3200)]:
            windows = [r for r in regions if r["selection"]["x"] == x and r["selection"]["y"] == y]
            words, = [r["values"] for r in windows if r["dataset"] == "QA_PIXEL"]
            for region in windows:
                if region["dataset"].startswith("SR_B"):
                    np.testing.assert_array_equal(region["validMask"], (np.asarray(words) & 1) == 0)
        return regions, metadata
    masks = [r["validMask"] for r in regions if r["dataset"].startswith("SR_B") and r["selection"]["x"] == 1294]
    valid = [not (word & 1) for word in next(r["values"] for r in regions
             if r["dataset"] == "QA_PIXEL" and r["selection"]["x"] == 1294)]
    if not any(valid) or all(valid) or not all(m == valid for m in masks):
        raise ValueError("QA_PIXEL fill disagrees with reflectance")
    # The gap in the thermal product must not mask the valid red band here.
    gap = {r["dataset"]: r["validMask"] for r in regions if r["selection"]["x"] == 6600}
    if (not all(gap["SR_B4"]) or all(gap["ST_B10"]) or not any(gap["ST_B10"])
            or gap["ST_B10"] != gap["ST_QA"]):
        raise ValueError("Unexpected Landsat thermal coverage")
    return regions, metadata


def sentinel1(path):
    root = ET.parse(path)
    rows = int(root.findtext(".//linesPerBurst"))
    bursts = []
    for i, b in enumerate(root.findall(".//burst")):
        bounds = [[int(x) for x in b.findtext(k).split()] for k in ("firstValidSample", "lastValidSample")]
        if any(len(v) != rows for v in bounds):
            raise ValueError("Incomplete validity vectors")
        bursts.append([b.findtext("azimuthTime"), i * rows, *bounds])
    metadata = dict(datasetCount=1, calibrationApplied=False, swath=root.findtext(".//swath"),
                    linesPerBurst=rows, burstCount=len(bursts), componentOrder="real,imaginary",
                    azimuthTimeInterval=float(root.findtext(".//azimuthTimeInterval")),
                    azimuthPixelSpacing=float(root.findtext(".//azimuthPixelSpacing")),
                    burstLayoutSha256=hashlib.sha256(json.dumps(bursts, separators=(",", ":")).encode()).hexdigest())
    regions = []
    image = path.with_suffix(".tiff")
    with rasterio.open(image) as ds, tifffile.TiffFile(image) as tf:
        if (ds.dtypes != ("complex64",) or ds.width != int(root.findtext(".//numberOfSamples"))
                or ds.height != rows * len(bursts) or ds.crs or ds.nodata is not None):
            raise ValueError("Unexpected burst storage")
        page = tf.pages[0]
        if page.rowsperstrip != 1:
            raise ValueError("Expected one stored line per strip")
        for x, y in [(12000, 8294), (125, 8294), (24568, 8294), (12000, 7539),
                     (12000, 9047), (0, 0), (ds.width - 5, ds.height - 3)]:
            selection, a = window(ds, 1, x, y)
            # Decode the same strips independently with tifffile/imagecodecs.
            for j, line in enumerate(a):
                tf.filehandle.seek(page.dataoffsets[y+j])
                strip = page.decode(tf.filehandle.read(page.databytecounts[y+j]), y+j)[0]
                np.testing.assert_array_equal(strip.ravel()[x:x+len(line)], line)
            values = np.stack([a.real, a.imag], axis=-1).ravel().tolist()
            regions.append(dict(dataset=root.findtext(".//polarisation"), selection=selection,
                        sampleType="float32", values=values, axes=[
                            dict(id="x", length=ds.width, origin=0, unit="m", coordinateType="linear",
                                 step=float(root.findtext(".//rangePixelSpacing"))),
                            dict(id="y", length=ds.height, coordinateType="index")]))
    return regions, metadata


def reference(path, family, domain):
    measure = {("geo", "sentinel2"): sentinel2, ("geo", "landsat"): landsat,
               ("scientific", "sentinel1"): sentinel1}[domain, family]
    regions, metadata = measure(path)
    result = dict(regions=regions, metadata=metadata, evidence=dict(
        implementation="rasterio", version=version("rasterio"), result="success",
        operation="satellites.py", notes=f"GDAL {rasterio.__gdal_version__}. {family} native windows and metadata."))
    if family == "sentinel1":
        result["cross_check"] = dict(implementation="tifffile", version=version("tifffile"),
                                     operation="satellites.sentinel1", result="success",
                                     notes=f"Independent strip reads with imagecodecs {version('imagecodecs')}.")
    return result
