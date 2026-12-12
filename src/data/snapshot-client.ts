import generated from './generated/snapshot-client-series.json';
import type { Series } from '../types/index';

/**
 * Interactive market and economy surfaces read only the series they display.
 * `npm run data:sync` generates this subset from the checksum-verified snapshot;
 * the full snapshot remains server-rendered on the Sources page.
 */
const clientSeries = generated as unknown as Series[];
const byId = new Map(clientSeries.map((series) => [series.id, series]));

export function clientLiveSeries(id: string): Series | null {
  const found = byId.get(id);
  return found && found.points.length > 0 ? found : null;
}
