import { gzipSync } from 'fflate';
import type { GeneratedFile } from './fixtures.js';

// Non-cubic dimensions and unequal increments expose transposition and stride bugs.
export function volume(parameters: Record<string, unknown>): GeneratedFile[] {
  const { container, sample, order, little } = parameters;
  if (
    typeof little !== 'boolean' ||
    (container !== 'npy' && container !== 'nrrd') ||
    (container === 'npy'
      ? order !== 'c' && order !== 'fortran'
      : order !== 'raw' && order !== 'gzip')
  )
    throw new Error('Invalid volume parameters');
  const data = new Uint8Array(7 * 5 * 3 * 8);
  const view = new DataView(data.buffer);
  let offset = 0;
  let dtype = '';
  for (let i = 0; i < 105; i++) {
    const x = order === 'fortran' ? Math.floor(i / 15) : i % 7;
    const y = order === 'fortran' ? Math.floor(i / 3) % 5 : Math.floor(i / 7) % 5;
    const z = order === 'fortran' ? i % 3 : Math.floor(i / 35);
    const value = z * 100 + y * 10 + x;
    switch (sample) {
      case 'int16':
        dtype = 'i2';
        view.setInt16(offset, value - 120, little);
        offset += 2;
        break;
      case 'uint32':
        dtype = 'u4';
        view.setUint32(offset, 0x80000000 + value, little);
        offset += 4;
        break;
      case 'float32':
        dtype = 'f4';
        view.setFloat32(offset, value / 8 - 7.25, little);
        offset += 4;
        break;
      case 'float64':
        dtype = 'f8';
        view.setFloat64(offset, 1 + value * 2 ** -36, little);
        offset += 8;
        break;
      default:
        throw new Error('Unexpected volume sample type');
    }
  }
  const payload = data.subarray(0, offset);
  if (container === 'npy') {
    if (!dtype) throw new Error('Missing dtype');
    const header = `{'descr': '${little ? '<' : '>'}${dtype}', 'fortran_order': ${order === 'c' ? 'False' : 'True'}, 'shape': (3, 5, 7), }`;
    const prefix = Buffer.alloc(128, 32);
    prefix.set([0x93, 78, 85, 77, 80, 89, 1, 0, 118, 0]);
    prefix.write(header, 10, 'ascii');
    prefix[127] = 10;
    return [{ path: 'volume.npy', bytes: Buffer.concat([prefix, payload]) }];
  }
  const type = sample === 'float32' ? 'float' : sample === 'float64' ? 'double' : sample;
  const header = Buffer.from(`NRRD0005
type: ${type}
dimension: 3
sizes: 7 5 3
spacings: 0.25 1.5 4
units: "mm" "mm" "mm"
endian: ${little ? 'little' : 'big'}
encoding: ${order}

`);
  return [
    {
      path: 'volume.nrrd',
      bytes: Buffer.concat([header, order === 'gzip' ? gzipSync(payload, { mtime: 0 }) : payload]),
    },
  ];
}

export function orientationMap(): GeneratedFile[] {
  const lines = [
    '# GRID: SqrGrid',
    '# XSTEP: 0.5',
    '# YSTEP: 2',
    '# NCOLS_ODD: 4',
    '# NCOLS_EVEN: 4',
    '# NROWS: 3',
  ];
  for (let y = 0; y < 3; y++)
    for (let x = 0; x < 4; x++)
      lines.push(
        [x / 8, y / 8, (x + y) / 16, x / 2, 2 * y, 100 + 4 * y + x, 0.875, x < 2 ? 1 : 2].join(' '),
      );
  return [{ path: 'orientation.ang', bytes: Buffer.from(`${lines.join('\n')}\n`) }];
}
