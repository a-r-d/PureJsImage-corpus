import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import reference from '../../expectations/geolocation.json' with { type: 'json' };
import { blobPath } from '../cache/paths.js';
import { loadCatalog } from '../catalog/load.js';
import { arrayValue, callable, numberValue, record } from './guards.js';

function iterable(value: unknown): value is AsyncIterable<unknown> {
  return (
    !!value &&
    typeof value === 'object' &&
    Symbol.asyncIterator in value &&
    typeof value[Symbol.asyncIterator] === 'function'
  );
}
const root = process.argv[2];
if (!root) throw Error('Pass a built PureJsImage checkout');
async function api(path: string) {
  return record(await import(pathToFileURL(resolve(root ?? '', 'dist', path)).href), path);
}
const geo = await api('geo/index.js');
const reader = record((await api('geo/readers/geotiff.js')).geoTiffReader, 'GeoTIFF');
const context = callable((await api('scientific/node.js')).createScientificPathContext, 'context');
const catalog = await loadCatalog();

function close(value: unknown, expected: unknown, tol: number) {
  const a = numberValue(value, 'actual'),
    b = numberValue(expected, 'expected');
  assert(Math.abs(a - b) <= tol, `Expected ${b} ± ${tol}, observed ${a}`);
}
function pair(value: unknown, x: unknown, y: unknown, tol: number) {
  const xy = arrayValue(value, 'coordinate');
  assert.equal(xy.length, 2);
  close(xy[0], x, tol);
  close(xy[1], y, tol);
}

assert.equal(reference.images.length, 5);
for (const image of reference.images) {
  const asset = catalog.cases
    .find((c) => c.id === image.case)
    ?.assets.find((a) => a.path === image.path);
  assert.equal(asset?.sha256, image.sha256);
  const path = blobPath(image.sha256);
  assert.equal(
    createHash('sha256')
      .update(await readFile(path))
      .digest('hex'),
    image.sha256,
  );
  const doc = record(await callable(reader.open, 'open')(await context(path)), 'document');
  try {
    const meta = record(await callable(doc.inspectStructure, 'inspect')(), 'structure');
    const profile = record(arrayValue(meta.geospatialMetadata, 'profiles')[0], 'profile');
    if (image.rpc) {
      const cam = record(callable(geo.createGeoRpcTransform, 'rpc')(profile.rpcTag), 'camera');
      assert.equal(image.rpc.length, 16);
      for (const [x, y, z, lon, lat] of image.rpc) {
        pair(callable(cam.pixelToGround, 'locate')(x, y, z), lon, lat, 1e-9);
        pair(callable(cam.groundToPixel, 'project')(lon, lat, z), x, y, 1e-6);
      }
    } else if (image.gcps) {
      const points = arrayValue(profile.tiepoints, 'GCPs');
      assert.equal(points.length, image.count);
      for (const ref of image.gcps) {
        const transform = record(
          callable(geo.createGeoGcpTransform, 'fit')(points, ref.order),
          'transform',
        );
        close(transform.maxPixelResidual, ref.pixelResidual, 1e-6);
        close(transform.maxWorldResidual, ref.worldResidual, 1e-9);
        for (const [x, y, u, v, i, j] of ref.points) {
          pair(callable(transform.pixelToWorld, 'forward')(x, y), u, v, 1e-9);
          pair(callable(transform.worldToPixel, 'reverse')(u, v), i, j, 1e-6);
        }
      }
    } else {
      assert(image.wrapped && image.valid);
      const first = record(arrayValue(doc.datasets, 'datasets')[0], 'grid');
      const dataset = record(await callable(doc.openDataset, 'open grid')(first.id), 'dataset');
      const desc = record(dataset.descriptor, 'descriptor');
      const view = callable(dataset.createView, 'view').call(dataset, {
        levelId: desc.primaryLevelId,
        spatialDimensions: ['x', 'y'],
        nonSpatial: [],
        sourceBands: [0],
      });
      const targetGrid = callable(
        geo.proposeGeoTargetGrid,
        'target',
      )({
        crs: desc.spatialReference,
        bounds: { minX: 179, minY: -17, maxX: 181, maxY: -16 },
        width: 12,
        height: 6,
        origin: 'upper-left',
        pixelRegistration: 'pixel-is-area',
        sampleType: 'int16',
        noData: { kind: 'value', value: image.fill },
        bandLayout: { componentCount: 1, layout: 'interleaved' },
        geographicBounds: {
          west: 179,
          east: -179,
          north: -16,
          south: -17,
          crossesAntimeridian: true,
        },
      });
      const tiles = callable(geo.readReprojectedGeoRegion, 'wrap')(view, {
        targetGrid,
        targetRegion: { x: 0, y: 0, width: 12, height: 6 },
        sourceBands: [0],
        resampling: 'nearest',
        limits: { maxSourcePixels: 72 },
      });
      assert(iterable(tiles));
      let seen = 0;
      for await (const value of tiles) {
        const tile = record(value, 'tile');
        try {
          assert(tile.data instanceof Int16Array);
          assert.deepEqual([...tile.data], image.wrapped);
          assert.deepEqual(
            [...tile.data].map((v): boolean => v !== image.fill),
            image.valid,
          );
          seen++;
        } finally {
          callable(tile.release, 'release').call(tile);
        }
      }
      assert.equal(seen, 1);
    }
    console.log('Verified', image.case, image.path);
  } finally {
    if (doc.close !== undefined) await callable(doc.close, 'close').call(doc);
  }
}
