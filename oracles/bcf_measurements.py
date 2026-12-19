"""BCF energy windows and counts. Do not substitute XML totals for map events."""
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
import struct

import numpy as np

from instrument_maps import linear, series, xy_selection
from measurements import digest, peak_ratio


# Number of different channels between the header and the pixel sum, followed
# by the number of short rows and omitted pixels. These are distinct checks.
EXPECTED = {
    "16x16_12bit_packed_8bit.bcf": (4, 0, 0),
    "30x30_instructively_packed_16bit_compressed.bcf": (188, 0, 0),
    "bcf_v2_50x50px.bcf": (0, 0, 0),
    "test_TEM.bcf": (0, 10, 13),
}
WINDOWS = [(0.42, 0.69), (0.8, 1), (1.6, 1.85), (1.9, 2)]


def occupancy(data, shape):
    """Inspect stored coordinates before a dense reader can fill absent cells."""
    height, width = shape
    if struct.unpack_from("<II", data) != (height, width):
        raise ValueError("Map and reference image shapes differ")
    cursor = 416
    short = omitted = 0
    for _ in range(height):
        count, = struct.unpack_from("<I", data, cursor)
        cursor += 4
        if count > width:
            raise ValueError("Too many spectra in row")
        seen = set()
        for _ in range(count):
            x, mode, events, length = struct.unpack_from("<I8xH2xHI", data, cursor)
            if x >= width or x in seen or mode not in (1, 2, 3):
                raise ValueError("Unexpected spectrum coordinate or packing")
            seen.add(x)
            cursor += 22 + length + (0 if mode == 1 else 2 * events)
        if count < width:
            short += 1
            omitted += width - count
    if cursor != len(data):
        raise ValueError("Map framing changed")
    return short, omitted


def read_map(path, filename):
    from rsciio.bruker._api import BCF_reader
    if filename not in EXPECTED:
        raise ValueError("Unpinned BCF measurement")
    reader = BCF_reader(str(path))
    header = reader.header
    if (reader.available_indexes != [0] or header.mapping_count != 1 or
            len(header.spectra_data) != 1 or header.units != "µm"):
        raise ValueError("Expected one indexed hypermap and one detector spectrum")
    spectrum = header.spectra_data[0]
    stored = spectrum.data
    if stored.dtype.kind != "u" or stored.max() > 0xffffffff or stored.shape != (2048,):
        raise ValueError("Unexpected aggregate count type or shape")
    height, width = header.image.height, header.image.width
    payload = reader.get_file("EDSDatabase/SpectrumData0").get_as_BytesIO_string()
    short, omitted = occupancy(payload.getbuffer(), (height, width))
    cube = reader.parse_hypermap(index=0)
    if cube.dtype.kind != "u" or cube.shape != (height, width, len(stored)):
        raise ValueError("Inconsistent hypermap geometry")
    summed = cube.sum(axis=(0, 1), dtype=np.uint64)
    if (np.count_nonzero(summed != stored), short, omitted) != EXPECTED[filename]:
        raise ValueError("Channel agreement or stored occupancy changed")
    return header, spectrum, cube, summed, omitted


def reference(path, family, domain):
    if (domain, family) != ("scientific", "bcf"):
        raise ValueError("Expected a BCF measurement")
    header, spectrum, cube, summed, omitted = read_map(path, path.name)
    height, width = cube.shape[:2]
    stored = spectrum.data
    energy = linear("energy", len(stored), spectrum.offset, spectrum.scale, "keV")
    digest = hashlib.sha256(stored.astype(">u4").tobytes()).hexdigest()
    regions = [dict(dataset="SpectrumData0", axes=[energy], sampleType="uint32",
                    selection=series("energy", 0, len(stored)), sha256=digest)]
    metadata = {}
    if not omitted:
        metadata.update(bcfSpatialCounts=int(summed.sum()), bcfSummedCounts=int(stored.sum()))
        centers = spectrum.offset + np.arange(len(stored)) * spectrum.scale
        spatial = [linear("x", width, 0, header.x_res, header.units),
                   linear("y", height, 0, header.y_res, header.units)]
        for lo, hi in (WINDOWS[0], WINDOWS[2]):
            selected = (centers >= lo) & (centers <= hi)
            counts = cube[:, :, selected].sum(axis=-1, dtype=np.float64)
            regions.append(dict(dataset="map/0", axes=spatial, sampleType="float64",
                                selection=xy_selection(0, 0, width, height),
                                reduction={"spectralAxis": "energy", "from": lo, "to": hi,
                                           "reduction": "sum"},
                                sha256=hashlib.sha256(counts.astype(">f8").tobytes()).hexdigest()))
        regions.append(peak_ratio("map/0", spatial, xy_selection(1, 2, 3, 2), "energy",
                                  "keV", "counts", centers, cube[2:4, 1:4], WINDOWS))
    evidence = dict(implementation="rosettasciio", version=version("rosettasciio"),
                    operation="bcf_measurements.py", result="success", canonicalOutputSha256=digest)
    maps = [dict(evidence, operation=f"bcf_measurements.{name}", canonicalOutputSha256=r["sha256"])
            for name, r in zip(("sumA", "sumB"), regions[1:3])]
    return dict(regions=regions, metadata=metadata, evidence=evidence, maps=maps)


def map_digests(centers, cube):
    """Independent numeric controls for a single traversal of each packed pixel."""
    height, width, bands = cube.shape
    if bands != len(centers) or not np.isfinite(centers).all() or not (np.diff(centers) > 0).all():
        raise ValueError("Expected increasing channel centers")
    results = {}

    def sums(name, intervals):
        planes = [cube[:, :, a:b].sum(axis=2, dtype=np.float64) for a, b in intervals]
        values = np.stack(planes, axis=-1).ravel()
        results[name] = digest({"values": values, "validMask": np.ones(values.size, dtype=bool)})

    sums("single", [(100, 101)])
    sums("pair", [(100, 102)])
    sums("distant", [(100, 101), (bands-1, bands)])
    for name, (x, y, w, h) in {"map": (0, 0, width, height),
                               "crop": (1, 2, 3, 2),
                               "point": (width-1, height-1, 1, 1)}.items():
        samples = cube[y:y+h, x:x+w]
        product = peak_ratio("map/0", [], xy_selection(x, y, w, h), "energy",
                             "keV", "counts", centers, samples, WINDOWS)
        results[name] = digest(product)
        if name == "map":
            indices = sorted({k for key in ("peakA", "peakB", "backgroundA", "backgroundB")
                              for k in product["peakRatio"][key]["indices"]})
            raw = samples[:, :, indices].astype(">u4").tobytes()
            results["samples"] = hashlib.sha256(raw).hexdigest()
            results["invalidRatios"] = product["validMask"][6::7].count(False)
            results["channels"] = len(indices)
    return results


if __name__ == "__main__":
    cases = json.loads(Path("generated/catalog.json").read_text())["cases"]
    results = {}
    for filename, (_, _, missing) in EXPECTED.items():
        if missing:
            continue
        case, = (c for c in cases if c["id"].startswith("scientific/bcf/")
                 and len(c["assets"]) == 1 and c["assets"][0]["path"] == filename)
        asset, = case["assets"]
        path = Path(".cache/materialized") / case["id"] / filename
        with path.open("rb") as stream:
            if (path.stat().st_size != asset["bytes"] or
                    hashlib.file_digest(stream, "sha256").hexdigest() != asset["sha256"]):
                raise ValueError("BCF input mismatch")
        _, spectrum, cube, _sum, _omitted = read_map(path, filename)
        centers = spectrum.offset + spectrum.scale * np.arange(cube.shape[2])
        results[filename] = dict(input=asset["sha256"], shape=list(cube.shape),
                                **map_digests(centers, cube))
    print(json.dumps({"numpy": np.__version__, "rosettasciio": version("rosettasciio"),
                      "maps": results}, indent=2))
