"""Hash every native block of the pinned T10SEG NDVI inputs in row-major order."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

import numpy as np
import rasterio

from ndvi_measurement import pinned_sources


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("product", type=Path, help="T10SEG MTD_MSIL2A.xml")
    paths = pinned_sources(parser.parse_args().product, True)
    with rasterio.Env(GDAL_NUM_THREADS="1", GDAL_CACHEMAX=33554432):
        for band in ("B04", "B08", "SCL_20m"):
            quality = band == "SCL_20m"
            size, tile, dtype = (5490, 640, "uint8") if quality else (10980, 1024, "uint16")
            with rasterio.open(paths[band][0]) as ds:
                if ds.shape != (size, size) or ds.block_shapes != [(tile, tile)] or ds.dtypes != (dtype,):
                    raise ValueError(f"Unexpected {band} grid, block shape or depth")
                for _, window in ds.block_windows(1):
                    # Reading a reduced overview can invent non-categorical SCL values.
                    data = ds.read(1, window=window)
                    if data.shape != (window.height, window.width) or (quality and np.any(data > 11)):
                        raise ValueError(f"Invalid {band} tile at {window}")
                    canonical = data.astype(data.dtype.newbyteorder("<"), copy=False)
                    print(band, window.col_off, window.row_off, window.width, window.height,
                          sha256(canonical.tobytes()).hexdigest(), sep="\t")


if __name__ == "__main__":
    main()
