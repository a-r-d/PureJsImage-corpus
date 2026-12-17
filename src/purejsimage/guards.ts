type UnknownRecord = Record<string, unknown>;
export function record(value: unknown, label: string): UnknownRecord {
  if (value === null || typeof value !== 'object') throw new Error(`${label} is not an object`);
  return value as UnknownRecord;
}

export function callable(value: unknown, label: string): (...args: unknown[]) => unknown {
  if (typeof value !== 'function') throw new Error(`${label} is not callable`);
  return value as (...args: unknown[]) => unknown;
}

export function numberValue(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value))
    throw new Error(`${label} is not numeric`);
  return value;
}

export function stringValue(value: unknown, label: string): string {
  if (typeof value !== 'string' || value.length === 0) throw new Error(`${label} is not text`);
  return value;
}

export function arrayValue(value: unknown, label: string): unknown[] {
  if (!Array.isArray(value)) throw new Error(`${label} is not an array`);
  return value;
}
