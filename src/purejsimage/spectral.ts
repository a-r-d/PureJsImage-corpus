import type { PeakRatio, Region } from '../catalog/types.js';
import { arrayValue, callable, record } from './guards.js';

type Fields = Record<string, unknown>;

function prepare(scientific: Fields | undefined) {
  if (scientific?.prepareSpectralWindows === undefined)
    throw new Error('UNSUPPORTED_OPERATION: No named spectral window API');
  return callable(scientific.prepareSpectralWindows, 'prepareSpectralWindows');
}

function compareNumbers(actual: unknown, expected: number[], label: string, issues: string[]) {
  const values = arrayValue(actual, label);
  if (expected.length !== values.length || expected.some((n, i) => n !== values[i]))
    issues.push(`Unexpected ${label}`);
}

function samePlane(
  value: unknown,
  selection: Region['selection'],
  descriptor: Fields,
  spectralAxis: string,
) {
  const plane = record(value, 'spectral selection');
  const display = arrayValue(plane.displayAxes, 'display axes');
  if (
    display.length !== 2 ||
    selection.displayAxes.some((axis, i) => display[i] !== axis) ||
    plane.resolutionLevel !== (selection.resolutionLevel ?? 0) ||
    plane.x !== selection.x ||
    plane.y !== selection.y ||
    plane.width !== selection.width ||
    plane.height !== selection.height
  )
    return false;
  // A normalized request fixes omitted singleton axes at zero, in descriptor order.
  const fixed = new Map(selection.fixedIndices.map(({ axisId, index }) => [axisId, index]));
  for (const item of arrayValue(descriptor.axes, 'axes')) {
    const { id, length } = record(item, 'axis');
    if (typeof id === 'string' && length === 1 && id !== spectralAxis && !display.includes(id))
      fixed.set(id, 0);
  }
  for (const item of arrayValue(plane.fixedIndices, 'fixed indices')) {
    const { axisId, index } = record(item, 'fixed index');
    if (typeof axisId !== 'string' || !fixed.has(axisId) || fixed.get(axisId) !== index)
      return false;
    fixed.delete(axisId);
  }
  return fixed.size === 0;
}

/** Compare the physical selection separately from the resulting values. */
export function readPeakRatio(
  scientific: Fields | undefined,
  source: Fields,
  selection: Region['selection'],
  expected: PeakRatio,
  issues: string[],
): unknown {
  const { spectralAxis, unit, sampleUnit } = expected;
  const names = ['peakA', 'backgroundA', 'peakB', 'backgroundB'] as const;
  const windows = names.map((name, i) => ({
    name,
    from: expected[name].from,
    to: expected[name].to,
    reduction: i % 2 ? 'mean' : 'sum',
  }));
  const corrections = [
    { name: 'netA', peak: 'peakA', background: 'backgroundA' },
    { name: 'netB', peak: 'peakB', background: 'backgroundB' },
  ];
  const ratio = { name: 'ratio', numerator: 'netA', denominator: 'netB' };
  const prepared = record(
    prepare(scientific)(source, {
      spectralAxis,
      unit,
      windows,
      corrections,
      ratios: [ratio],
      selection: structuredClone(selection),
    }),
    'prepared spectral measurement',
  );
  const plan = record(prepared.plan, 'spectral plan');
  const descriptor = record(source.descriptor, 'descriptor');
  if (!samePlane(plan.selection, selection, descriptor, spectralAxis))
    issues.push('Spectral plane selection mismatch');
  if (
    plan.sampleType !== descriptor.sampleType ||
    plan.invalid !== 'propagate-nodata-nonfinite-zero-divisor'
  )
    issues.push('Spectral sample type or invalid-sample policy mismatch');
  if (
    plan.spectralAxis !== spectralAxis ||
    plan.unit !== unit ||
    plan.sampleUnit !== sampleUnit ||
    plan.inclusion !== 'inclusive-centers'
  )
    issues.push('Spectral axis, unit or endpoint policy mismatch');
  const outputs = arrayValue(plan.outputs, 'spectral outputs');
  const selected = new Map<number, number>();
  if (outputs.length !== 7) throw new Error('Expected seven spectral outputs');
  for (const [i, name] of names.entries()) {
    const output = record(outputs[i], 'window');
    const interval = expected[name];
    if (
      output.kind !== 'window' ||
      output.name !== name ||
      output.unit !== sampleUnit ||
      output.reduction !== windows[i]?.reduction ||
      output.from !== interval.from ||
      output.to !== interval.to
    )
      issues.push(`Unexpected window ${name}`);
    compareNumbers(output.indices, interval.indices, `${name} indices`, issues);
    for (const [j, k] of interval.indices.entries())
      selected.set(k, interval.centers[j] ?? Number.NaN);
  }
  const indices = [...selected.keys()].sort((a, b) => a - b);
  compareNumbers(plan.selectedIndices, indices, 'spectral union', issues);
  compareNumbers(
    plan.centers,
    indices.map((k) => selected.get(k) ?? Number.NaN),
    'spectral centers',
    issues,
  );
  for (const [i, c] of corrections.entries()) {
    const output = record(outputs[4 + i], 'correction');
    if (
      output.kind !== 'correction' ||
      output.name !== c.name ||
      output.peak !== c.peak ||
      output.background !== c.background ||
      output.unit !== sampleUnit ||
      output.peakChannels !== (i === 0 ? expected.peakA : expected.peakB).indices.length
    )
      issues.push(`Unexpected correction ${c.name}`);
  }
  const last = record(outputs[6], 'ratio');
  if (
    last.kind !== 'ratio' ||
    last.name !== ratio.name ||
    last.unit !== '1' ||
    last.numerator !== ratio.numerator ||
    last.denominator !== ratio.denominator
  )
    issues.push('Unexpected ratio');
  return callable(prepared.read, 'read').call(prepared);
}

/** A successful raw read must remain possible even if physical selection is refused. */
export function checkUnavailableWindow(
  scientific: Fields | undefined,
  dataset: Fields,
  selection: Region['selection'],
  window: NonNullable<Region['unavailableWindow']>,
  issues: string[],
) {
  const plan = prepare(scientific);
  const { spectralAxis, unit, from, to } = window;
  const fixedIndices = selection.fixedIndices.filter((a) => a.axisId !== spectralAxis);
  try {
    plan(dataset, {
      spectralAxis,
      unit,
      selection: { ...selection, fixedIndices },
      windows: [{ name: 'peak', from, to, reduction: 'sum' }],
    });
    issues.push('Accepted a physical window without calibration');
  } catch (error) {
    if (
      !(error instanceof Error) ||
      !('code' in error) ||
      error.code !== 'UNSUPPORTED_OPERATION' ||
      !error.message.includes(spectralAxis) ||
      !/calibrat/i.test(error.message)
    )
      throw error;
  }
}
