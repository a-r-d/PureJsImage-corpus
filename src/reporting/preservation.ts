import type { Catalog, CaseAsset, CorpusCase } from '../catalog/types.js';

const cutoffBytes = 100_000_000;

export function uniqueSize(assets: { sha256: string; bytes: number }[]) {
  const sizes = new Map<string, number>();
  for (const asset of assets) {
    if (sizes.has(asset.sha256) && sizes.get(asset.sha256) !== asset.bytes)
      throw new Error(`Inconsistent object size for ${asset.sha256}`);
    sizes.set(asset.sha256, asset.bytes);
  }
  let bytes = 0;
  for (const size of sizes.values()) bytes += size;
  return { objects: sizes.size, bytes };
}

function blockers(c: CorpusCase, a: CaseAsset) {
  const reasons: string[] = [];
  if (c.rights.redistribution !== 'allowed') reasons.push(`rights-${c.rights.redistribution}`);
  const p = c.privacy;
  if (
    p.reviewStatus === 'pending' ||
    p.reviewStatus === 'failed' ||
    p.phi === 'present' ||
    (p.containsHumanData && p.reviewStatus !== 'passed')
  )
    reasons.push('privacy');
  if (a.archive?.kind === 'zip') reasons.push('whole-archive-review');
  return reasons;
}

// A shared object inherits restrictions from every use. Keep catalog IDs and paths
// as joins to the complete source, credit, member selection and privacy evidence.
export function preservation(catalog: Catalog) {
  const local = new Set<string>();
  const families = new Map<string, number>();
  const transports = new Map<
    string,
    {
      sha256: string;
      bytes: number;
      reasons: Set<string>;
      references: { caseId: string; path: string; memberSha256: string }[];
    }
  >();
  const external: CaseAsset[] = [];
  for (const c of catalog.cases) {
    families.set(c.format.family, (families.get(c.format.family) ?? 0) + 1);
    for (const a of c.assets) {
      if (a.storage !== 'external') {
        local.add(a.sha256);
        continue;
      }
      external.push(a);
      const { sha256, bytes } = a.archive ?? a;
      const transport = transports.get(sha256) ?? {
        sha256,
        bytes,
        reasons: new Set<string>(),
        references: [],
      };
      if (transport.bytes !== bytes) throw new Error(`Inconsistent transport size for ${sha256}`);
      for (const reason of blockers(c, a)) transport.reasons.add(reason);
      transport.references.push({ caseId: c.id, path: a.path, memberSha256: a.sha256 });
      transports.set(sha256, transport);
    }
  }
  const objects = [...transports.values()]
    .sort((a, b) => a.sha256.localeCompare(b.sha256))
    .map(({ reasons, ...object }) => ({
      ...object,
      reasons: [...reasons].sort(),
      disposition: local.has(object.sha256)
        ? 'already-in-git'
        : reasons.size
          ? 'upstream-only'
          : object.bytes >= cutoffBytes
            ? 'size-review'
            : 'candidate',
    }));
  const small = objects.filter((o) => o.bytes < cutoffBytes);
  const sole = catalog.cases.filter(
    (c) => families.get(c.format.family) === 1 && c.assets.some((a) => a.storage === 'external'),
  );
  const review = sole.filter(
    (c) =>
      c.rights.redistribution === 'unknown' &&
      c.assets.every(
        (a) => (a.archive ?? a).bytes < cutoffBytes && !blockers(c, a).includes('privacy'),
      ),
  );
  return {
    schemaVersion: 1,
    cutoffBytes,
    external: {
      references: external.length,
      members: uniqueSize(external),
      transports: uniqueSize(objects),
    },
    belowCutoff: {
      references: small.reduce((n, o) => n + o.references.length, 0),
      members: uniqueSize(external.filter((a) => (a.archive ?? a).bytes < cutoffBytes)),
      transports: uniqueSize(small),
    },
    dispositions: Object.fromEntries(
      ['already-in-git', 'candidate', 'size-review', 'upstream-only'].map((d) => [
        d,
        uniqueSize(objects.filter((o) => o.disposition === d)),
      ]),
    ),
    soleExternalCases: sole.map((c) => c.id),
    soleRightsReviewBelowCutoff: review.map((c) => c.id),
    objects,
  };
}
