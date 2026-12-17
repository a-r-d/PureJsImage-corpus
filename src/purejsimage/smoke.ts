import { deepStrictEqual } from 'node:assert';
import baseline from '../../expectations/purejsimage/0.17-smoke.json' with { type: 'json' };
import type { PureJsImageCorpusReport } from './types.js';

// Pin the entire package observation, including the ENVI offsets. A changed
// failure, a new failure and an unexpected fix all require explicit review.
export function checkSmokeBaseline(report: PureJsImageCorpusReport): void {
  const { packageName, version, distSha256 } = report.library;
  const results = report.results.map(({ caseId, verdict, worker, expectationFailures }) => ({
    caseId,
    verdict,
    output: worker?.kind === 'error' ? worker.error.code : worker?.outputSha256,
    failures: expectationFailures ?? [],
  }));
  deepStrictEqual({ packageName, version, distSha256, results }, baseline);
}
