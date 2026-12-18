"""Generate coordinate checks from pinned source files using GDAL and NumPy."""
import hashlib
import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import GCPTransformer, RPCTransformer


def polynomial(source, target, order):
    center = source.mean(axis=0)
    scale = np.ptp(source, axis=0)

    def matrix(pts):
        x, y = ((pts-center)/scale).T
        return np.column_stack([x**i*y**(k-i) for k in range(order+1) for i in range(k+1)])

    design = matrix(source)
    solution, _, rank, _ = np.linalg.lstsq(design, target, rcond=None)
    assert rank == design.shape[1]
    return lambda pts: matrix(pts) @ solution


def controls(ds):
    points, crs = ds.gcps
    assert len(points) == 147 and crs.is_geographic
    xy = np.array([[p.col, p.row] for p in points])
    ll = np.array([[p.x, p.y] for p in points])
    tests = np.array([[0, 0], [325.4, 987.2], [5201.5, 1701.5], [10518, 2684]])
    out = []
    for order in (1, 2, 3):
        project = polynomial(xy, ll, order)
        reverse = polynomial(ll, xy, order)
        coords = project(tests)
        pixels = reverse(coords)
        # GDAL picks second order automatically on this dense lattice.
        if order == 2:
            with GCPTransformer(points) as tr:
                x, y = tr.xy(tests[:, 1], tests[:, 0], offset="ul")
                np.testing.assert_allclose(np.column_stack((x, y)), coords, atol=1e-8, rtol=0)
                row, col = tr.rowcol(*coords.T, op=lambda t: t)
                np.testing.assert_allclose(np.column_stack((col, row)), pixels, atol=1e-5, rtol=0)
        out.append(dict(order=order, worldResidual=np.linalg.norm(project(xy)-ll, axis=1).max(),
                        pixelResidual=np.linalg.norm(reverse(ll)-xy, axis=1).max(),
                        points=np.column_stack((tests, coords, pixels)).tolist()))
    return dict(gcps=out, count=len(points))


def stereo(ds):
    tests = []
    with RPCTransformer(ds.rpcs, RPC_PIXEL_ERROR_THRESHOLD=1e-8, RPC_MAX_ITERATIONS=100) as tr:
        for z in (0, 500, 1295, 2200):
            for col, row in [(0.5, 0.5), (350.125, 527.875),
                             (ds.width-0.5, ds.height-0.5), (ds.width/2, ds.height/2)]:
                lon, lat = tr.xy(row, col, zs=z, offset="ul")
                y, x = tr.rowcol(lon, lat, zs=z, op=lambda t: t)
                np.testing.assert_allclose([x, y], [col, row], atol=1e-7, rtol=0)
                tests.append([col, row, z, lon, lat])
    return dict(rpc=tests)


def fiji(ds):
    assert ds.crs.to_epsg() == 4326 and ds.bounds.left == -180 and ds.bounds.right == 180
    # Select by geographic pixel centers on each side independently.
    rr = [ds.index(179, -17+(5.5-i)/6)[0] for i in range(6)]
    cc = [ds.index(lon+(i+.5)/6, -16)[1] for lon in (179, -180) for i in range(6)]
    block = np.ix_(rr, cc)
    values = ds.read(1)[block]
    mask = ds.read_masks(1)[block] != 0
    assert mask.any() and not mask.all()
    return dict(wrapped=values.ravel().tolist(), valid=mask.ravel().tolist(), fill=ds.nodata)


def reference():
    result = []
    ids = json.loads(Path("catalog/collections/geo-positioning.json").read_text())["caseIds"]
    catalog = json.loads(Path("generated/catalog.json").read_text())
    for case in catalog["cases"]:
        if case["id"] not in ids:
            continue
        for file in case["assets"]:
            if not file["path"].endswith((".tif", ".tiff")):
                continue
            sha = file["sha256"]
            path = Path(".cache/blobs/sha256") / sha[:2] / sha
            with path.open("rb") as f:
                assert hashlib.file_digest(f, "sha256").hexdigest() == sha
            with rasterio.open(path) as ds:
                checks = stereo(ds) if ds.rpcs else controls(ds) if ds.gcps[0] else fiji(ds)
                result.append(dict(case=case["id"], path=file["path"], sha256=sha, **checks))
    assert len(result) == 5
    return dict(gdal=rasterio.__gdal_version__, rasterio=rasterio.__version__, numpy=np.__version__,
                images=result)


if __name__ == "__main__":
    print(json.dumps(reference(), allow_nan=False, indent=2))
