<script lang="ts">
  import type { Signal } from '../../types';
  import { signalReading } from '../../services/signals';
  import { context } from '../../services/context';
  import { fmt, available } from '../../calculations';
  import { marketById } from '../../data/markets';
  import { economyById } from '../../data/economies';
  import { sources } from '../../data/editorial';
  export let signals: Signal[];
  let category = 'All';
  let status = 'All';
  let order: string = 'strength';
  let ascending = false;
  const sourceName = (id: string) => sources.find((s) => s.id === id)?.name ?? id;
  $: rows = signals
    .map((s) => {
      const r = signalReading(s, $context);
      const market = marketById(s.market);
      const economy = economyById(s.economy);
      const marketAvailable = available(market.series.points, $context);
      const lastPoint = r.points.at(-1);
      // An Unavailable row must not borrow a date or a provider name from the
      // illustrative series that happens to sit behind it.
      const unsourced = r.value === undefined;
      return {
        s,
        ...r,
        name: s.name,
        marketName: market.name,
        marketTicker: market.ticker,
        economyName: economy.name,
        breadth: (r.value !== undefined ? 1 : 0) + (marketAvailable.length > 0 ? 1 : 0),
        lastUpdated: unsourced ? '' : lastPoint ? lastPoint.date : '',
        source: unsourced ? 'No published observation' : sourceName(lastPoint?.sourceId ?? 'otra-reference'),
      };
    })
    .filter(
      (r) =>
        (category === 'All' || r.s.category === category) &&
        (status === 'All' || r.status === status),
    )
    .sort((a, b) => {
      const av = a[order as keyof typeof a];
      const bv = b[order as keyof typeof b];
      const d = ascending ? 1 : -1;
      if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * d;
      return String(av ?? '').localeCompare(String(bv ?? '')) * d;
    });
  $: maxDuration = Math.max(...rows.map((r) => r.duration), 1);
  function sort(k: string) {
    ascending = order === k ? !ascending : false;
    order = k;
  }
  function spark(a: number[]) {
    const v = a.slice(-20),
      min = Math.min(...v),
      max = Math.max(...v);
    return v
      .map((n, i) => `${(i / Math.max(1, v.length - 1)) * 78},${24 - ((n - min) / (max - min || 1)) * 22}`)
      .join(' ');
  }
</script>

<div class="filters">
  <label
    >Category<select bind:value={category}
      ><option>All</option>{#each [...new Set(signals.map((s) => s.category))] as c (c)}<option>{c}</option>
        >{/each}</select></label
  ><label
    >State<select bind:value={status}
      ><option>All</option><option>Active</option><option>Watch</option><option>Inactive</option><option>Unavailable</option></select
    ></label
  ><button
    class="button"
    onclick={() => {
      category = status = 'All';
      order = 'strength';
      ascending = false;
    }}>Reset</button
  >
</div>
<div class="signal-summary">
  <span class="metric-value"
    >{rows
      .filter((r) => r.status === 'Active')
      .length.toString()
      .padStart(2, '0')}</span
  >
  <p>active conditions<span>{rows.length} monitored · {$context.date}</span></p>
  <span class="note">Measurements, not recommendations.</span>
</div>
<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th><button onclick={() => sort('name')}>Signal ↕</button></th>
        <th><button onclick={() => sort('status')}>Current state ↕</button></th>
        <th><button onclick={() => sort('direction')}>Direction ↕</button></th>
        <th><button onclick={() => sort('strength')}>Strength ↕</button></th>
        <th><button onclick={() => sort('percentile')}>Percentile ↕</button></th>
        <th><button onclick={() => sort('duration')}>Duration ↕</button></th>
        <th><button onclick={() => sort('breadth')}>Breadth ↕</button></th>
        <th class="hide-mobile"><button onclick={() => sort('marketName')}>Related market ↕</button></th>
        <th class="hide-mobile"><button onclick={() => sort('economyName')}>Related economy ↕</button></th>
        <th class="hide-mobile">Sparkline</th>
        <th class="hide-mobile"><button onclick={() => sort('lastUpdated')}>Last updated ↕</button></th>
        <th class="hide-mobile"><button onclick={() => sort('source')}>Source ↕</button></th>
        <th>Detail</th>
      </tr>
    </thead>
    <tbody>
      {#each rows as r (r.s.id)}
        <tr>
          <td class="name-cell">
            <a href={'/signals/' + r.s.id}>
              <strong>{r.s.name}</strong>
              <small>{r.s.category}</small>
            </a>
          </td>
          <td>
            <span class="tag" class:active={r.status === 'Active'} class:watch={r.status === 'Watch'}>
              {r.status}
            </span>
          </td>
          <td class="direction-cell">
            {#if r.direction === 'Rising'}
              <span class="dir-up" aria-label="Rising">▲ Rising</span>
            {:else if r.direction === 'Falling'}
              <span class="dir-down" aria-label="Falling">▼ Falling</span>
            {:else}
              <span aria-label="No trend available">—</span>
            {/if}
          </td>
          <td>
            {#if r.value !== undefined}
              <div class="pct-bar">
                <div class="pct-track">
                  <span class="pct-fill" style:width={r.strength + '%'}></span>
                </div>
                <span class="pct-value">{fmt(r.strength, 0)}</span>
              </div>
            {:else}
              <span class="muted">Unavailable</span>
            {/if}
          </td>
          <td>{r.value === undefined ? 'Unavailable' : fmt(r.percentile, 0) + 'th'}</td>
          <td>
            <div class="dur-bar">
              <div class="dur-track">
                <span class="dur-fill" style:width={(r.duration / maxDuration) * 100 + '%'}></span>
              </div>
              <span class="dur-value">
                {r.value === undefined ? 'Unavailable' : r.duration + ' ' + r.periodUnit}
              </span>
            </div>
          </td>
          <td><span class="breadth-value">{r.breadth}</span><small class="muted">/ 2</small></td>
          <td class="hide-mobile">{r.marketName} <small class="muted">{r.marketTicker}</small></td>
          <td class="hide-mobile">{r.economyName}</td>
          <td class="hide-mobile">
            {#if r.values.length && r.value !== undefined}
              <svg width="78" height="28" viewBox="0 0 78 28" aria-hidden="true">
                <polyline points={spark(r.values)} fill="none" stroke="#7f2d43" stroke-width="1.7" />
              </svg>
            {:else}
              <span class="muted">{r.value === undefined ? 'Unavailable' : 'No history'}</span>
            {/if}
          </td>
          <td class="hide-mobile">{r.lastUpdated || 'Unavailable'}</td>
          <td class="hide-mobile">{r.source}</td>
          <td>
            <a href={'/signals/' + r.s.id} class="text-link" aria-label={'Open ' + r.s.name + ' detail'}>View ↗</a>
          </td>
        </tr>
      {:else}
        <tr><td colspan="13">No conditions match. Reset the filters to restore the monitoring matrix.</td></tr>
      {/each}
    </tbody>
  </table>
</div>
<p class="note" style="margin-top:14px">
  Strength is a directional historical percentile, not probability. Duration counts consecutive
  observations of each indicator's own cadence (monthly, annual or daily) satisfying the threshold.
  Breadth: one indicator and economy per condition. A row reads Unavailable when no published
  observation backs the condition.
</p>

<style>
  .signal-summary {
    display: flex;
    align-items: center;
    gap: 18px;
    border-block: 1px solid var(--line);
    padding: 24px 0;
    margin-bottom: 20px;
  }
  .signal-summary p {
    margin: 0;
    font-size: 0.875rem;
  }
  .signal-summary p span {
    display: block;
    font-size: 0.6875rem;
    color: var(--muted);
    margin-top: 3px;
  }
  .signal-summary > .note {
    margin-left: auto;
  }
  @media (max-width: 600px) {
    .signal-summary > .note {
      display: none;
    }
  }
  .pct-bar {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    margin: 2px 0;
  }
  .pct-track {
    width: 70px;
    height: 8px;
    background: var(--line);
    border-radius: 2px;
    overflow: hidden;
  }
  .pct-fill {
    display: block;
    height: 100%;
    background: var(--accent);
    border-radius: 2px;
    min-width: 2px;
  }
  .pct-value {
    font-size: 0.75rem;
    font-variant-numeric: tabular-nums;
  }
  .dur-bar {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    margin: 2px 0;
  }
  .dur-track {
    width: 70px;
    height: 6px;
    background: var(--line);
    border-radius: 2px;
    overflow: hidden;
  }
  .dur-fill {
    display: block;
    height: 100%;
    background: var(--accent);
    border-radius: 2px;
    min-width: 2px;
  }
  .dur-value {
    font-size: 0.75rem;
    font-variant-numeric: tabular-nums;
  }
  .direction-cell {
    font-size: 0.8125rem;
  }
  .dir-up {
    color: var(--positive);
  }
  .dir-down {
    color: var(--negative);
  }
  .breadth-value {
    font-weight: 500;
    font-variant-numeric: tabular-nums;
  }
  th {
    min-width: 60px;
  }
  .name-cell small {
    display: block;
    color: var(--muted);
    margin-top: 4px;
    font-size: 0.6875rem;
  }
</style>
