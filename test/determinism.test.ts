import { preservation } from '../src/reporting/preservation.js';
import { readFile, readdir } from 'node:fs/promises';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { vendoredBlobPath } from '../src/cache/paths.js';
import { loadCatalog } from '../src/catalog/load.js';
import { fromRoot } from '../src/catalog/paths.js';
import { generateFixture, sha256 } from '../src/generators/fixtures.js';
import { inspectLegacyManifest } from '../src/migration/purejsimage.js';
import { applyMutations, type MutationOperation } from '../src/mutations/apply.js';
import { formatInventoryTable, generatedFiles, renderReadme } from '../src/reporting/index.js';

interface GeneratedRecipe {
  kind: 'generated';
  caseId: string;
  generator: string;
  parameters: Record<string, unknown>;
}

interface MutationRecipe {
  kind: 'mutation';
  caseId: string;
  target: string;
  parentSha256: string;
  operations: MutationOperation[];
}

async function recipes(directory: string): Promise<unknown[]> {
  const names = (await readdir(directory)).filter((name) => name.endsWith('.json')).sort();
  return Promise.all(
    names.map(async (name) => JSON.parse(await readFile(join(directory, name), 'utf8')) as unknown),
  );
}

describe('deterministic artifacts', () => {
  it('regenerates every generated fixture byte-for-byte', async () => {
    const catalog = await loadCatalog();
    for (const value of (await recipes(fromRoot('recipes/generated'))) as GeneratedRecipe[]) {
      const corpusCase = catalog.cases.find((candidate) => candidate.id === value.caseId);
      expect(corpusCase, value.caseId).toBeDefined();
      const files = generateFixture(value.generator, value.parameters);
      for (const file of files) {
        const asset = corpusCase?.assets.find((candidate) => candidate.path === file.path);
        expect(asset, `${value.caseId}/${file.path}`).toBeDefined();
        expect(file.bytes.byteLength).toBe(asset?.bytes);
        expect(sha256(file.bytes)).toBe(asset?.sha256);
      }
    }
  });

  it('replays every mutation recipe deterministically', async () => {
    const catalog = await loadCatalog();
    for (const value of (await recipes(fromRoot('recipes/mutations'))) as MutationRecipe[]) {
      const parent = await readFile(vendoredBlobPath(value.parentSha256));
      const output = applyMutations(parent, value.operations);
      const corpusCase = catalog.cases.find((candidate) => candidate.id === value.caseId);
      const outputAsset = corpusCase?.assets.find((asset) => asset.path === value.target);
      if (outputAsset) {
        expect(output.byteLength).toBe(outputAsset.bytes);
        expect(sha256(output)).toBe(outputAsset.sha256);
      } else {
        expect(output.byteLength).toBe(0);
      }
    }
  });

  it('builds indexes deterministically', async () => {
    const catalog = await loadCatalog();
    expect(generatedFiles(catalog)).toEqual(generatedFiles(catalog));
  });

  it('renders every catalog format and live file count into the README template', async () => {
    const catalog = await loadCatalog();
    const template = await readFile(fromRoot('README.template.md'), 'utf8');
    const table = formatInventoryTable(catalog);
    const readme = renderReadme(template, catalog);
    expect(readme).not.toContain('{{FORMAT_TABLE}}');
    expect(readme).not.toContain('{{CASE_COUNT}}');
    expect(readme).not.toContain('{{FORMAT_COUNT}}');
    expect(readme).toContain(`datasets-${catalog.cases.length}-`);
    expect(readme).toContain(`format_families-${catalog.formats.length}-`);
    expect(readme).toContain('PureJsImage/PureJsImage-corpus/actions/workflows/ci.yml');
    for (const theme of ['light', 'dark']) {
      for (const extension of ['png', 'gif']) {
        const path = `docs/assets/purejsimage-accent-for-${theme}-1024.${extension}`;
        expect(readme).toContain(path);
        expect((await readFile(fromRoot(path))).length).toBeGreaterThan(0);
      }
    }
    expect(readme).toContain(table);
    for (const format of catalog.formats) expect(table).toContain(`**\`${format}\`**`);
    expect(table).toContain(
      `| **Total: ${catalog.formats.length} formats** | Logical files, including shared references | **${catalog.cases.length}** |`,
    );
  });

  it('reports valid, duplicate, incomplete, and unlicensed legacy manifest entries', () => {
    const first = {
      id: 'first',
      file: 'first.png',
      url: 'https://example.com/first.png',
      sourcePage: 'https://example.com/first',
      author: 'Example Author',
      license: 'CC0-1.0',
      expected: { sha256: 'a'.repeat(64) },
    };
    const manifest = {
      sources: [
        first,
        { ...first, id: 'duplicate', file: 'duplicate.png' },
        {
          ...first,
          id: 'missing-license',
          file: 'missing-license.png',
          license: '',
          expected: { sha256: 'b'.repeat(64) },
        },
        {
          ...first,
          id: 'missing-hash',
          file: 'missing-hash.png',
          expected: {},
        },
        { id: 'broken' },
      ],
    };
    expect(inspectLegacyManifest(manifest)).toEqual({
      total: 5,
      valid: 4,
      deduplicated: 1,
      errors: [
        {
          index: 4,
          id: 'broken',
          message: 'Missing a required legacy field or expected object.',
        },
      ],
      missingLicenses: ['missing-license'],
      missingHashes: ['missing-hash'],
    });
  });
});

it('deduplicates transport hashes, applies the cutoff before extraction and respects conflicting rights', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find(
    (d) => d.rights.redistribution === 'allowed' && d.assets[0]?.storage === 'external',
  );
  const asset = c?.assets[0];
  if (!c || !asset) throw new Error('Missing allowed external fixture');
  const sibling = structuredClone(c);
  sibling.id += '/copy';
  catalog.cases = [c, sibling];
  c.assets = [asset];
  const copy = { ...asset };
  sibling.assets = [copy];
  const first = preservation(catalog);
  expect(first.dispositions.candidate).toEqual({ objects: 1, bytes: asset.bytes });
  sibling.privacy.reviewStatus = 'pending';
  expect(preservation(catalog).objects[0]?.reasons).toContain('privacy');
  sibling.privacy.reviewStatus = 'passed';
  sibling.rights.redistribution = 'unknown';
  expect(preservation(catalog).objects[0]?.reasons).toContain('rights-unknown');
  sibling.rights.redistribution = 'allowed';
  asset.archive = { kind: 'bzip2', sha256: 'f'.repeat(64), bytes: 100_000_000 };
  copy.archive = asset.archive;
  expect(preservation(catalog).dispositions['size-review']?.objects).toBe(1);
  expect(preservation(catalog).belowCutoff.transports.bytes).toBe(0);
  asset.archive = { kind: 'zip', member: 'test', sha256: 'd'.repeat(64), bytes: 100 };
  expect(
    preservation(catalog).objects.some((o) => o.reasons.includes('whole-archive-review')),
  ).toBe(true);
});
