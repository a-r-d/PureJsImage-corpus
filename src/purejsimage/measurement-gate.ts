import assert from 'node:assert/strict';
import { selectCollection } from '../catalog/load.js';
import type { Catalog } from '../catalog/types.js';

export const smoke = 'verified-measurements-smoke';
export const full = 'verified-measurements';

// A collection change needs a review of its network, privacy and storage budgets.
export function measurementCases(catalog: Catalog, name: typeof smoke | typeof full) {
  const definition = catalog.collections.find((item) => item.id === name);
  const expected = name === smoke ? 8 : 29;
  assert(definition && !definition.selectors.length && !definition.exclusions.length);
  assert.equal(definition.networkPolicy, name === smoke ? 'offline' : 'optional');
  const cases = selectCollection(catalog, name);
  assert.equal(definition.caseIds.length, expected);
  assert.equal(cases.length, expected);
  let paths = 0;
  let members = 0;
  let downloads = 0;
  for (const item of cases) {
    const { privacy, rights } = item;
    assert(privacy.reviewStatus === 'not-required' || privacy.reviewStatus === 'passed');
    assert(!privacy.containsHumanData && privacy.phi === 'none');
    assert.notEqual(rights.redistribution, 'forbidden');
    for (const asset of item.assets) {
      paths++;
      members += asset.bytes;
      if (asset.storage !== 'external') {
        assert.equal(rights.redistribution, 'allowed');
        continue;
      }
      assert.equal(name, full, 'Smoke cases must be self-contained');
      assert(asset.resolvedUrl?.startsWith('https://') && !asset.mirrors?.length);
      downloads += asset.archive?.bytes ?? asset.bytes;
    }
  }
  assert(paths <= 105 && members <= (name === smoke ? 2 : 768) * 1024 ** 2);
  assert(downloads <= 512 * 1024 ** 2);
  return cases;
}

// Without PUREJSIMAGE_EVAL_CORPUS only the first staging test runs.
export function evaluationCount(report: unknown): number {
  assert(
    report &&
      typeof report === 'object' &&
      'success' in report &&
      report.success === true &&
      'numTotalTests' in report &&
      typeof report.numTotalTests === 'number' &&
      Number.isSafeInteger(report.numTotalTests) &&
      report.numTotalTests >= 3 &&
      'numPassedTests' in report &&
      report.numPassedTests === report.numTotalTests,
    'Expected all three companion evaluation tests to run and pass',
  );
  return report.numPassedTests;
}
