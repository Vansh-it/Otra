import generated from './generated/snapshot-meta.json';
import type { FreshnessEntry, SnapshotSignal, YieldCurve } from './snapshot';
import { snapshotMeta } from './snapshot-summary';

export { snapshotMeta };

export const liveSignals = (generated.signals ?? []) as SnapshotSignal[];
export const liveSignalById = new Map(liveSignals.map((signal) => [signal.id, signal]));
export const yieldCurve = (generated.yieldCurve ?? null) as YieldCurve | null;
export const freshness = (generated.freshness?.series ?? []) as FreshnessEntry[];
export const freshnessBySource = freshness.reduce<Record<string, FreshnessEntry[]>>(
  (acc, entry) => {
    for (const source of entry.sources.length ? entry.sources : ['unknown']) {
      (acc[source] ??= []).push(entry);
    }
    return acc;
  },
  {},
);
