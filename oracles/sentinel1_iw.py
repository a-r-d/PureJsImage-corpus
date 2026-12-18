"""Independent seam windows for original Sentinel-1 IW SLC, using Rasterio and NumPy.

Run on an extracted SAFE directory. See docs/ORACLES.md for the acquisition.
No geocoding, resampling of I/Q or thermal noise subtraction.
"""
from datetime import datetime
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import numpy as np
import rasterio


def measure(file):
    annotation = file.parents[1] / "annotation"
    product = ET.parse(annotation / (file.stem + ".xml"))
    lut = ET.parse(annotation / "calibration" / ("calibration-" + file.stem + ".xml"))
    vectors = lut.findall(".//calibrationVector")
    bursts = product.findall(".//burst")
    n = int(product.findtext(".//linesPerBurst"))
    dt = float(product.findtext(".//azimuthTimeInterval"))
    epoch = datetime.fromisoformat(product.findtext("adsHeader/startTime"))

    def seconds(element):
        return (datetime.fromisoformat(element.findtext("azimuthTime")) - epoch).total_seconds()

    starts = np.array([seconds(b) for b in bursts])
    times = [seconds(v) for v in vectors]
    offsets = np.rint(starts / dt).astype(int)
    # Each common azimuth tick goes to the closest burst center, earlier on ties.
    centers = offsets + (n - 1) / 2
    seams = np.floor((centers[:-1] + centers[1:]) / 2).astype(int) + 1
    names = dict(sigma0="sigmaNought", beta0="betaNought", gamma0="gamma")
    with rasterio.open(file) as src:
        if src.dtypes != ("complex_int16",) or src.height != len(bursts) * n:
            raise ValueError("Expected the original CInt16 strips")
        for seam in seams:
            y = int(seam) - 3
            x = src.width // 2
            pixels = np.arange(x, x+5)
            samples = dict(iq=[], valid=[], sourceLines=[], sigma0=[], beta0=[], gamma0=[])
            for tick in range(y, y+7):
                i = int(np.argmin(np.abs(centers - tick)))
                j = tick - offsets[i]
                line = int(i*n+j)
                t = starts[i]+dt*j
                left, right = [int(bursts[i].findtext(k).split()[j])
                               for k in ("firstValidSample", "lastValidSample")]
                ok = (pixels >= left) & (pixels <= right)
                z = src.read(1, window=((line, line+1), (x, x+5)))[0].astype(np.complex128)
                z[~ok] = 0
                samples["iq"].extend(z.view(np.float64).astype(int).tolist())
                samples["valid"].extend(ok.astype(int).tolist())
                samples["sourceLines"].append(line)
                for key, name in names.items():
                    gains = [np.interp(pixels, np.fromstring(v.findtext("pixel"), sep=" "),
                                       np.fromstring(v.findtext(name), sep=" ")) for v in vectors]
                    g = np.array([np.interp(t, times, col) for col in np.transpose(gains)])
                    power = (np.abs(z/g)**2).astype("f4")
                    samples[key].extend(float(v) if valid else None for v, valid in zip(power, ok))
            yield dict(dataset="-".join(file.stem.upper().split("-")[1:4:2]),
                       region=dict(x=x, y=y, width=5, height=7), expected=samples)


if __name__ == "__main__":
    files = sorted((Path(sys.argv[1]) / "measurement").glob("*-iw?-slc-*.tiff"))
    if not files:
        raise ValueError("No IW measurements")
    print(json.dumps([w for file in files for w in measure(file)], allow_nan=False))
