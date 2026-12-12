<script lang="ts">
  import { markets } from '../../data/markets';
  import { context } from '../../services/context';
  import {
    available,
    correlation,
    returns,
    rollingCorrelation,
    fmt,
    percentile,
    AS_OF,
  } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  let a = 'sp-500',
    b = 'gold',
    start = '2015-01-01',
    end = AS_OF,
    frequency = 1,
    window = 12;
  $: ma = markets.find((m) => m.id === a)!;
  $: mb = markets.find((m) => m.id === b)!;
  $: pa = available(ma.series.points, $context)
    .filter((p) => p.date >= start && p.date <= end)
    .filter((_, i) => i % frequency === 0);
  $: pb = available(mb.series.points, $context)
    .filter((p) => p.date >= start && p.date <= end)
    .filter((_, i) => i % frequency === 0);
  $: ra = returns(pa.map((p) => p.value));
  $: rb = returns(pb.map((p) => p.value));
  $: corr = correlation(ra, rb);
  // rollingCorrelation[i] is the correlation of returns over the window ending at i;
  // it is defined from index `window` onward, and pairs with the price observation pa[i].
  $: rolling = rollingCorrelation(ra, rb, window);
  $: rollingSeries = rolling
    .slice(window)
    .map((v, i) => ({ date: pa[i + window].date, value: v }))
    .filter((r) => r.date !== undefined);
  function reset() {
    a = 'sp-500';
    b = 'gold';
    start = '2015-01-01';
    end = AS_OF;
    frequency = 1;
    window = 12;
  }
</script>

<div class="filters">
  <label
    >Instrument A<select bind:value={a}
      >{#each markets as m (m.id)}<option value={m.id}>{m.name}</option>{/each}</select
    ></label
  ><label
    >Instrument B<select bind:value={b}
      >{#each markets as m (m.id)}<option value={m.id}>{m.name}</option>{/each}</select
    ></label
  ><label>From<input type="date" bind:value={start} /></label><label
    >To<input type="date" bind:value={end} /></label
  ><label
    >Frequency<select bind:value={frequency}
      ><option value={1}>Monthly</option><option value={3}>Quarterly</option></select
    ></label
  ><label
    >Rolling window<select bind:value={window}
      ><option value={12}>12 observations</option><option value={24}>24 observations</option></select
    ></label
  ><button class="button" onclick={reset}>Reset</button>
</div>
{#if corr !== null}<div class="stat-row">
    <div><small>Pearson correlation</small><strong>{fmt(corr)}</strong></div>
    <div><small>Matched observations</small><strong>{Math.min(ra.length, rb.length)}</strong></div>
    <div>
      <small>Rolling-history percentile</small><strong
        >{rollingSeries.length ? fmt(percentile(rollingSeries.map((r) => r.value), corr), 0) + 'th' : '—'}
      </strong>
    </div>
    <div>
      <small>Relationship</small><strong
        >{Math.abs(corr) < 0.3 ? 'Weak' : Math.abs(corr) < 0.7 ? 'Moderate' : 'Strong'}
        {corr >= 0 ? 'positive' : 'negative'}</strong
      >
    </div>
  </div>
  <section class="two-col section">
    <div>
      <h2>Returns, in relation</h2>
      <Chart
        dark
        datetime={false}
        type="scatter"
        unit="%"
        height={350}
        xTitle={ma.ticker + ' return (%)'}
        yTitle={mb.ticker + ' return (%)'}
        series={[{ name: 'Matched returns', data: ra.map((v, i) => [v, rb[i]]), color: '#cfab74' }]}
        summary="Each point is a pair of returns from the same observation period. This is association, not evidence of causation."
      />
    </div>
    <div class="rule-left">
      <h2>A relationship that moves</h2>
      <Chart
        dark
        unit="correlation"
        height={350}
        series={[
          {
            name: 'Rolling correlation',
            data: rollingSeries.map((r) => [Date.parse(r.date), r.value]),
            color: '#92b8bd',
          },
        ]}
        summary="Rolling Pearson correlation of returns. The selected window determines the smoothing and number of available readings."
      />
    </div>
  </section>{:else}<p class="empty-state">
    At least three nonconstant matched returns are needed. Widen the date range or select a different pair.
  </p>{/if}
<details open>
  <summary>Methodology & historical evidence</summary>
  <p>
    Pearson correlation uses percentage changes, sampled at the selected frequency. Both series share the
    canonical monthly date grid; no observations are imputed. Rolling windows use only preceding observations.
    Compare the result across windows rather than assuming a stable relationship. Source: OTRA illustrative
    market series, January 2015–June 2025.
  </p>
</details>
