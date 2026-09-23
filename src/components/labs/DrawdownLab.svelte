<script lang="ts">
  import { markets } from '../../data/markets';
  import { context } from '../../services/context';
  import { available, drawdowns, episodeList, fmt } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  let id = 'sp-500',
    threshold = -10,
    period = 126;
  $: market = markets.find((m) => m.id === id)!;
  $: p = available(market.series.points, $context).slice(-period);
  $: values = p.map((p) => p.value);
  $: dd = drawdowns(values);
  $: episodes = episodeList(
    values,
    p.map((p) => p.date),
    threshold,
  );
</script>

<div class="filters">
  <label
    >Instrument<select bind:value={id}
      >{#each markets.filter((m) => m.assetClass !== 'Rates') as m (m.id)}<option value={m.id}
          >{m.name}</option
        >{/each}</select
    ></label
  ><label
    >Drawdown threshold (%)<input type="number" min="-80" max="-1" step="1" bind:value={threshold} /></label
  ><label
    >History<select bind:value={period}
      ><option value={24}>2 years</option><option value={60}>5 years</option><option value={126}>All</option
      ></select
    ></label
  ><button
    class="button"
    onclick={() => {
      id = 'sp-500';
      threshold = -10;
      period = 126;
    }}>Reset</button
  >
</div>
<div class="stat-row">
  <div><small>Maximum drawdown</small><strong>{dd.length ? fmt(Math.min(...dd)) : '—'}%</strong></div>
  <div><small>Threshold breaches</small><strong>{episodes.length}</strong></div>
  <div><small>Current distance from peak</small><strong>{fmt(dd.at(-1))}%</strong></div>
</div>
<section class="section">
  <h2>Below the high-water mark</h2>
  <Chart
    dark
    type="area"
    unit="% from peak"
    height={360}
    series={[
      {
        name: market.name + ' drawdown',
        data: p.map((p, i) => [Date.parse(p.date), dd[i]]),
        color: '#d79689',
      },
    ]}
    summary="Loss relative to the highest preceding monthly observation. A return to zero marks a new or recovered peak."
  />
</section>
<div class="table-wrap">
  <table>
    <thead
      ><tr
        ><th>First threshold breach</th><th>Recovery / Last observed</th><th class="number">Depth</th><th
          class="number">Months after breach</th
        ><th>State</th></tr
      ></thead
    ><tbody
      >{#each episodes as e (e.start)}<tr
          ><td>{e.start}</td><td>{e.end}</td><td class="number">{fmt(e.depth)}%</td><td class="number"
            >{e.months}</td
          ><td>{e.recovered ? 'Recovered' : 'Not recovered'}</td></tr
        >{:else}<tr><td colspan="5">No drawdown crossed this threshold in the selected window.</td></tr
        >{/each}</tbody
    >
  </table>
</div>
<details open>
  <summary>Methodology & historical context</summary>
  <p>
    Drawdown = 100 × (level / running maximum − 1). Episode duration starts at the first threshold breach, not
    the original peak. Changing the window resets its initial peak. Monthly sampling understates intra-month
    extremes. These illustrative paths include stress around 2020 and 2022. <a href="/history/covid-crash"
      >Read the pandemic crisis dossier ↗</a
    >
  </p>
</details>
