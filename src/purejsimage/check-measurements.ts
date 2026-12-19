import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { access, mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { loadCatalog } from '../catalog/load.js';
import { fromRoot } from '../catalog/paths.js';
import { materializeCase } from '../materialize/index.js';
import { buildIndexes } from '../reporting/index.js';
import { validateRepository } from '../validation/index.js';
import { evaluationCount, full, measurementCases, smoke } from './measurement-gate.js';
import { identifyPureJsImageLibrary, runPureJsImageCorpus } from './runner.js';

const { values } = parseArgs({
  options: {
    library: { type: 'string' },
    full: { type: 'boolean' },
    sync: { type: 'boolean' },
    revision: { type: 'string' },
  },
});
assert(values.library, 'Pass --library with the companion checkout');
assert(!values.sync || values.full, 'Only the full comparison permits --sync');
assert(
  !values.sync ||
    !process.env.GITHUB_EVENT_NAME ||
    ['schedule', 'workflow_dispatch'].includes(process.env.GITHUB_EVENT_NAME),
  'Only scheduled and manual workflows can sync measurements',
);
const libraryPath = resolve(values.library);
const root = fromRoot();
const cacheRoot = fromRoot('.cache');
const python = join(cacheRoot, 'oracles/bin/python');
const evaluation = 'tests/measurement-eval.test.ts';
const vitest = join(libraryPath, 'node_modules/vitest/vitest.mjs');
for (const path of [
  vitest,
  join(libraryPath, evaluation),
  join(libraryPath, 'dist/analysis/measurements/cli.js'),
  python,
  fromRoot('oracles/score_measurement_task.py'),
  fromRoot('oracles/score_measurement_outcome.py'),
  fromRoot('oracles/test_envi_measurement.py'),
  fromRoot('oracles/test_environment.py'),
  fromRoot('oracles/test_measurement_outcome.py'),
  fromRoot('oracles/test_regions.py'),
  fromRoot('oracles/test_measurement_compatibility.py'),
])
  await access(path);

const library = await identifyPureJsImageLibrary(libraryPath);
assert.equal(library.packageName, 'purejsimage');
if (values.revision !== undefined) {
  assert.match(values.revision, /^[a-f0-9]{40}$/u);
  assert.equal(library.gitRevision, values.revision);
  assert.equal(library.gitDirty, false, 'The pinned checkout changed');
}
assert.equal((await validateRepository()).length, 0, 'Run npm run corpus -- validate');
await buildIndexes(root, true);
const catalog = await loadCatalog();
const collection = values.full ? full : smoke;
const cases = measurementCases(catalog, collection);
await mkdir(cacheRoot, { recursive: true });
const output = await mkdtemp(join(cacheRoot, 'measurements-'));
if (!process.env.CI) process.stderr.write(`Private comparison and check logs in ${output}\n`);

// Keep the verbose output and any instrument metadata out of the Actions logs.
async function check(name: string, command: string, args: string[], cwd: string) {
  const result = spawnSync(command, args, {
    cwd,
    env: { ...process.env, PUREJSIMAGE_EVAL_CORPUS: root },
    encoding: 'utf8',
    timeout: 300_000,
    killSignal: 'SIGKILL',
  });
  const log = `${result.stdout ?? ''}\n${result.stderr ?? ''}`;
  await writeFile(join(output, `${name}.log`), log);
  if (result.error && 'code' in result.error && result.error.code === 'ETIMEDOUT') {
    return { verdict: 'timeout', log } as const;
  }
  if (result.error || result.signal) return { verdict: 'crash', log } as const;
  return { verdict: result.status === 0 ? 'pass' : 'fail', log } as const;
}

// test_replay_rejects_drift uses this generated file even on an empty runner.
const gsf = catalog.cases.find((item) => item.id === 'scientific/gsf/float32-3x2');
assert(gsf);
await materializeCase(gsf, { root, cacheRoot, offline: true });
const regressions = await check(
  'oracles',
  python,
  ['-B', '-m', 'unittest', 'discover', '-s', 'oracles', '-p', 'test_*.py'],
  root,
);
const testCount = Number(/Ran (\d+) tests/u.exec(regressions.log)?.[1]);
assert(
  regressions.verdict === 'pass' && testCount >= 49 && !regressions.log.includes('skipped='),
  'The pinned Python regression suite did not complete',
);
const json = join(output, 'evaluations.json');
const tests = await check(
  'evaluations',
  process.execPath,
  [vitest, 'run', '--project', 'fast', evaluation, '--reporter=json', '--outputFile', json],
  libraryPath,
);
assert.equal(tests.verdict, 'pass', 'Companion evaluation failed');
const evaluations = evaluationCount(JSON.parse(await readFile(json, 'utf8')));

const report = await runPureJsImageCorpus({
  root,
  cacheRoot,
  libraryPath,
  cases,
  offline: !values.sync,
  jobs: 1,
  selection: { kind: 'collection', value: collection },
  outputBase: join(output, 'comparison'),
});
assert.deepEqual(report.library, library, 'The tested library changed during the checks');
const replay = { pass: 0, fail: 0, timeout: 0, crash: 0, skipped: 0 };
for (const [index, result] of report.results.entries()) {
  if (result.verdict === 'unavailable') {
    replay.skipped++;
    continue;
  }
  // Replay every available input, including library failures, under independent time limits.
  const oracle = await check(
    `replay-${index}`,
    python,
    ['-B', 'oracles/regions.py', '--case', result.caseId],
    root,
  );
  if (oracle.verdict === 'pass' && !oracle.log.includes('Verified 1 independent measurements')) {
    replay.fail++;
  } else replay[oracle.verdict]++;
}

const s = report.summary;
const lines = [
  `## ${collection}`,
  '',
  `Library revision \`${library.gitRevision ?? 'unavailable'}\`${library.gitDirty ? ' (modified)' : ''}.`,
  `Compiled tree SHA-256 \`${report.library.distSha256}\`.`,
  `Passed ${testCount} Python tests and ${evaluations} companion evaluation tests.`,
  '',
  '| Check | Passed | Failed | Unsupported | Unavailable | Timed out | Crashed | Skipped |',
  '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |',
  `| Library | ${s.pass} | ${s.fail} | ${s.unsupported} | ${s.unavailable} | ${s.timeout} | ${s.crash} | ${cases.length - s.total} |`,
  `| Python | ${replay.pass} | ${replay.fail} | 0 | 0 | ${replay.timeout} | ${replay.crash} | ${replay.skipped} |`,
];
process.stdout.write(`${lines.join('\n')}\n`);
if (s.pass !== cases.length || replay.pass !== cases.length) process.exitCode = 1;
