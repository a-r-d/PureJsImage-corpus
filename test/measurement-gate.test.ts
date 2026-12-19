import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { describe, expect, it } from 'vitest';
import { loadCatalog } from '../src/catalog/load.js';
import { fromRoot } from '../src/catalog/paths.js';
import {
  evaluationCount,
  full,
  measurementCases,
  smoke,
} from '../src/purejsimage/measurement-gate.js';

const catalog = await loadCatalog();

describe('companion measurement checks', () => {
  it('runs the eight local cases and keeps all of them in the 29-case comparison', () => {
    const local = measurementCases(catalog, smoke);
    const all = measurementCases(catalog, full);
    expect(local).toHaveLength(8);
    expect(all).toHaveLength(29);
    for (const item of local) {
      expect(all).toContain(item);
      expect(item.assets.every((asset) => asset.storage !== 'external')).toBe(true);
    }
  });

  it('refuses to silently narrow a comparison or download an input for a smoke test', () => {
    const local = measurementCases(catalog, smoke);
    const item = local[0];
    assert(item);
    const cases = catalog.cases.filter((entry) => entry.id !== item.id);
    expect(() => measurementCases({ ...catalog, cases }, smoke)).toThrow();
    const changed = structuredClone(item);
    const asset = changed.assets[0];
    assert(asset);
    asset.storage = 'external';
    expect(() => measurementCases({ ...catalog, cases: [...cases, changed] }, smoke)).toThrow(
      'Smoke cases must be self-contained',
    );
  });

  it('checks privacy, redistribution and byte limits before sync', () => {
    const original = measurementCases(catalog, full).find(
      (entry) => entry.assets[0]?.storage === 'external',
    );
    assert(original);
    const edited = structuredClone(original);
    const cases = catalog.cases.map((item) => (item === original ? edited : item));
    const select = () => measurementCases({ ...catalog, cases }, full);
    edited.privacy.reviewStatus = 'pending';
    expect(select).toThrow();
    edited.privacy.reviewStatus = original.privacy.reviewStatus;
    edited.rights.redistribution = 'forbidden';
    expect(select).toThrow();
    edited.rights.redistribution = original.rights.redistribution;
    expect(select).not.toThrow();
    const asset = edited.assets[0];
    assert(asset);
    asset.bytes = 2 ** 30;
    expect(select).toThrow();
  });

  it('requires the gated evaluation tests and refuses a skip even in a successful run', () => {
    const complete = { success: true, numTotalTests: 3, numPassedTests: 3 };
    expect(evaluationCount(complete)).toBe(3);
    for (const invalid of [
      null,
      { ...complete, success: false },
      { ...complete, numTotalTests: 1, numPassedTests: 1 },
      { ...complete, numTotalTests: 4, numPendingTests: 1 },
    ])
      expect(() => evaluationCount(invalid)).toThrow();
  });

  it('exits unsuccessfully before starting any comparison without a library checkout', () => {
    const run = spawnSync(
      process.execPath,
      [
        '--import',
        'tsx',
        'src/purejsimage/check-measurements.ts',
        '--library',
        fromRoot('oracles'),
      ],
      { encoding: 'utf8', timeout: 15_000 },
    );
    expect(run.error).toBeUndefined();
    expect(run.status).toBe(1);
    expect(run.stderr).toContain('ENOENT');
    expect(run.stderr).toContain('vitest.mjs');
    expect(run.stdout).not.toContain('Passed');
  });

  it('rejects a request to sync outside inputs from a pull request', () => {
    const run = spawnSync(
      process.execPath,
      [
        '--import',
        'tsx',
        'src/purejsimage/check-measurements.ts',
        '--library',
        fromRoot('oracles'),
        '--full',
        '--sync',
      ],
      {
        encoding: 'utf8',
        timeout: 15_000,
        env: { ...process.env, GITHUB_EVENT_NAME: 'pull_request' },
      },
    );
    expect(run.error).toBeUndefined();
    expect(run.status).toBe(1);
    expect(run.stderr).toContain('Only scheduled and manual workflows');
    expect(run.stdout).not.toContain('Passed');
  });
});
