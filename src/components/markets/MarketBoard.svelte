<script lang="ts">
  import type { Market } from '../../types';
  import { context } from '../../services/context';
  import { available, periodReturn, rollingVol, drawdowns, fmt, signed } from '../../calculations';
  import MarketChart from './MarketChart.svelte';
  import Chart from '../charts/Chart.svelte';
  import { markets as allMarkets } from '../../data/markets';
  // Imported on the client instead of serialised into island props.
  const instruments: Market[] = allMarkets;
  let asset = 'All';
  let region = 'All';
  let direction = 'All';
  let regime = 'All';
  let risk = 'All';
  let sort = 'name';
  let desc = false;
  $: rows = instruments
    .map((m) => {
      const points = available(m.series.points, $context);
      const v = points.map((p) => p.value);
      return {
        m,
        points,
        v,
        last: v.at(-1),
        change: periodReturn(v, 1),
        annual: periodReturn(v, 12),
        vol: rollingVol(v).at(-1) || 0,
        dd: drawdowns(v).at(-1) || 0,
        trend: periodReturn(v, 6) > 0 ? 'Advancing' : 'Retreating',
      };
    })
    .filter(
      (r) =>
        (asset === 'All' || r.m.assetClass === asset) &&
        (region === 'All' || r.m.region === region) &&
        (direction === 'All' || (direction === 'Positive' ? r.change > 0 : r.change < 0)) &&
        (regime === 'All' || r.trend === regime) &&
        (risk === 'All' || (risk === 'Elevated' ? r.vol > 18 : r.vol <= 18)),
    )
    .sort((a, b) => {
      const x = sort === 'name' ? a.m.name : (a[sort as 'last' | 'change' | 'annual' | 'vol' | 'dd'] ?? 0),
        y = sort === 'name' ? b.m.name : (b[sort as 'last' | 'change' | 'annual' | 'vol' | 'dd'] ?? 0);
      return (typeof x === 'string' ? x.localeCompare(String(y)) : Number(x) - Number(y)) * (desc ? -1 : 1);
    });
  function order(k: string) {
    desc = sort === k ? !desc : true;
    sort = k;
  }
  function reset() {
    asset = region = direction = regime = risk = 'All';
    sort = 'name';
    desc = false;
  }
  function spark(v: number[]) {
    const a = v.slice(-18),
      min = Math.min(...a),
      max = Math.max(...a);
    return a
      .map((x, i) => `${(i / Math.max(1, a.length - 1)) * 84},${24 - ((x - min) / (max - min || 1)) * 20}`)
      .join(' ');
  }
</script>

<div class="filters">
  <label
    >Asset class<select bind:value={asset}
      ><option>All</option>{#each [...new Set(instruments.map((m) => m.assetClass))] as c (c)}<option
          >{c}</option
        >{/each}</select
    ></label
  ><label
    >Region<select bind:value={region}
      ><option>All</option>{#each [...new Set(instruments.map((m) => m.region))] as c (c)}<option>{c}</option
        >{/each}</select
    ></label
  ><label
    >1M direction<select bind:value={direction}
      ><option>All</option><option>Positive</option><option>Negative</option></select
    ></label
  ><label
    >Trend regime<select bind:value={regime}
      ><option>All</option><option>Advancing</option><option>Retreating</option></select
    ></label
  ><label
    >Volatility<select bind:value={risk}
      ><option>All</option><option>Elevated</option><option>Contained</option></select
    ></label
  ><button class="button" onclick={reset}>Reset</button>
</div>
{#if rows.length}<section class="analysis-grid section">
    <div>
      <div class="section-head">
        <div>
          <span class="eyebrow">Cross-asset trajectories</span>
          <h2>A common starting point.</h2>
        </div>
        <span class="tag">{rows.length} instruments</span>
      </div>
      {#key rows.map((r) => r.m.id).join(',')}<MarketChart
          ids={rows.map((r) => r.m.id)}
          height={330}
        />{/key}
    </div>
    <aside class="rule-left">
      <span class="eyebrow muted">Risk, alongside return</span>
      <h3 style="margin-top:16px">The cost of the path</h3>
      <Chart
        datetime={false}
        type="bar"
        height={320}
        categories={rows.map((r) => r.m.ticker)}
        unit="% annualized"
        series={[{ name: '12M rolling volatility', data: rows.map((r) => r.vol), color: '#7b4a57' }]}
        summary="Volatility is the sample standard deviation of monthly percentage returns, annualized by √12. It is not a forecast."
      />
    </aside>
  </section>
  <div class="section-head" style="margin-top:26px">
    <h2>Cross-asset register</h2>
    <span class="note">Click a column to sort</span>
  </div>
  <div class="table-wrap">
    <table>
      <thead
        ><tr
          ><th><button onclick={() => order('name')}>Instrument ↕</button></th><th class="number"
            ><button onclick={() => order('last')}>Last ↕</button></th
          ><th class="number"><button onclick={() => order('change')}>1M ↕</button></th><th
            class="number hide-mobile"><button onclick={() => order('annual')}>1Y ↕</button></th
          ><th class="number hide-mobile"><button onclick={() => order('vol')}>Volatility ↕</button></th><th
            class="number hide-mobile"><button onclick={() => order('dd')}>Drawdown ↕</button></th
          ><th class="hide-mobile">18M trend</th><th>Regime</th></tr
        ></thead
      ><tbody
        >{#each rows as r (r.m.id)}<tr
            ><td class="name-cell"
              ><a href={'/markets/' + r.m.id}
                ><strong>{r.m.name} ↗</strong><small>{r.m.ticker} · {r.m.assetClass}</small></a
              ></td
            ><td class="number">{fmt(r.last)}<small class="muted"> {r.m.unit}</small></td><td
              class="number"
              class:positive={r.change >= 0}
              class:negative={r.change < 0}>{signed(r.change)}%</td
            ><td class="number hide-mobile">{signed(r.annual)}%</td><td class="number hide-mobile"
              >{fmt(r.vol, 1)}%</td
            ><td class="number hide-mobile">{fmt(r.dd, 1)}%</td><td class="hide-mobile"
              ><svg width="84" height="28" viewBox="0 0 84 28" aria-label="18-month price trend"
                ><title>18-month price trend</title><polyline
                  points={spark(r.v)}
                  fill="none"
                  stroke={r.m.color}
                  stroke-width="1.8"
                /></svg
              ></td
            ><td><span class="tag">{r.trend}</span></td></tr
          >{/each}</tbody
      >
    </table>
  </div>
  <p class="note" style="margin-top:12px">
    As of {$context.date} · Monthly observations · Reference data. Yield changes here are relative percentage changes,
    not bond total returns.
  </p>
{:else}<p class="empty-state">
    No instruments match this combination. Reset the filters to restore the cross-asset universe.
  </p>{/if}
