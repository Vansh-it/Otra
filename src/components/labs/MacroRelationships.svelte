<script lang="ts">
  import { economies, dimensions } from '../../data/economies';
  import { context } from '../../services/context';
  import { available, correlation, fmt, mean, stdev } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  let country = 'united-states',
    x = 'inflation',
    y = 'policy',
    lag = 3;
  $: e = economies.find((e) => e.id === country)!;
  $: px = available(e.indicators[x].points, $context);
  $: py = available(e.indicators[y].points, $context);
  $: xv = px.slice(0, Math.max(0, px.length - lag)).map((p) => p.value);
  $: yv = py.slice(lag).map((p) => p.value);
  $: corr = correlation(xv, yv);
  function z(v: number[]) {
    return v.map((n) => (n - mean(v)) / (stdev(v) || 1));
  }
</script>

<div class="filters">
  <label
    >Economy<select bind:value={country}
      >{#each economies as e (e.id)}<option value={e.id}>{e.name}</option>{/each}</select
    ></label
  ><label
    >Leading variable (X)<select bind:value={x}
      >{#each dimensions as d (d[0])}<option value={d[0]}>{d[1]}</option>{/each}</select
    ></label
  ><label
    >Response variable (Y)<select bind:value={y}
      >{#each dimensions as d (d[0])}<option value={d[0]}>{d[1]}</option>{/each}</select
    ></label
  ><label
    >X leads by<select bind:value={lag}
      ><option value={0}>0 months</option><option value={3}>3 months</option><option value={6}
        >6 months</option
      ><option value={12}>12 months</option></select
    ></label
  ><button
    class="button"
    onclick={() => {
      country = 'united-states';
      x = 'inflation';
      y = 'policy';
      lag = 3;
    }}>Reset</button
  >
</div>
<div class="stat-row">
  <div><small>Observed level correlation</small><strong>{corr === null ? '—' : fmt(corr)}</strong></div>
  <div><small>Matched observations</small><strong>{xv.length}</strong></div>
  <div><small>Lead / lag</small><strong>X leads Y by {lag}M</strong></div>
</div>
<section class="two-col section">
  <div>
    <h2>One variable, against another</h2>
    <Chart
      dark
      datetime={false}
      type="scatter"
      xTitle={e.indicators[x].label + ' (' + e.indicators[x].unit + ')'}
      yTitle={e.indicators[y].label + ' (' + e.indicators[y].unit + ')'}
      height={350}
      series={[{ name: 'Paired observations', data: xv.map((v, i) => [v, yv[i]]), color: '#cfab74' }]}
      summary="Levels paired after the selected lead/lag shift. A lagged association is not proof of a causal relationship."
    />
  </div>
  <div class="rule-left">
    <h2>Standardized trajectories</h2>
    <Chart
      dark
      unit="standard deviations"
      height={350}
      series={[
        {
          name: e.indicators[x].label,
          data: z(xv).map((v, i) => [Date.parse(py[i + lag].date), v]),
          color: '#cfab74',
        },
        {
          name: e.indicators[y].label,
          data: z(yv).map((v, i) => [Date.parse(py[i + lag].date), v]),
          color: '#92b8bd',
        },
      ]}
      summary="Both aligned series are converted to z-scores for visual comparison. Different original units are not directly compared."
    />
  </div>
</section>
<details open>
  <summary>Methodology & caveats</summary>
  <p>
    A positive lag matches X in month t with Y in month t + lag. The Pearson statistic uses levels, which can
    create spurious association in trending series. Standardization changes the displayed scale, not the
    correlation. No causal identification, significance test, seasonal adjustment or out-of-sample validation
    is performed. The dataset is illustrative.
  </p>
</details>
