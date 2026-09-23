<script lang="ts">
  import { economies } from '../../data/economies';
  import { context } from '../../services/context';
  import { available, fmt } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  let country = 'united-states',
    growthThreshold = 2,
    inflationThreshold = 3;
  const names = [
    'Low growth / Low inflation',
    'High growth / Low inflation',
    'Low growth / High inflation',
    'High growth / High inflation',
  ];
  $: e = economies.find((e) => e.id === country)!;
  $: p = available(e.indicators.growth.points, $context);
  $: inflation = available(e.indicators.inflation.points, $context);
  $: regime = p.map(
    (v, i) => (v.value >= growthThreshold ? 1 : 0) + (inflation[i]?.value >= inflationThreshold ? 2 : 0),
  );
  $: counts = names.map((_, i) => regime.filter((r) => r === i).length);
  $: transition = names.flatMap((_, x) =>
    names.map((_, y) => [x, y, regime.slice(1).filter((r, i) => regime[i] === x && r === y).length]),
  );
</script>

<div class="filters">
  <label
    >Economy<select bind:value={country}
      >{#each economies as e (e.id)}<option value={e.id}>{e.name}</option>{/each}</select
    ></label
  ><label>Growth boundary (% YoY)<input type="number" step=".1" bind:value={growthThreshold} /></label><label
    >Inflation boundary (% YoY)<input type="number" step=".1" bind:value={inflationThreshold} /></label
  ><button
    class="button"
    onclick={() => {
      country = 'united-states';
      growthThreshold = 2;
      inflationThreshold = 3;
    }}>Reset</button
  >
</div>
<p class="regime-result">
  <span class="eyebrow">Selected-date classification</span><strong
    >{regime.length ? names[regime.at(-1)!] : 'No observations at this date'}</strong
  ><small>{$context.date} · Rule-based, not predictive</small>
</p>
<section class="section">
  <h2>Regimes through time</h2>
  <Chart
    dark
    type="column"
    height={240}
    unit="class 0–3"
    series={[{ name: 'Regime', data: p.map((v, i) => [Date.parse(v.date), regime[i]]), color: '#cfab74' }]}
    summary="Classes: 0 low growth/low inflation; 1 high growth/low inflation; 2 low growth/high inflation; 3 high growth/high inflation."
  />
</section>
<section class="two-col section">
  <div>
    <h2>Where time was spent</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Regime</th><th class="number">Months</th><th class="number">Share</th></tr></thead
        ><tbody
          >{#each names as name, i (name)}<tr
              ><td>{name}</td><td class="number">{counts[i]}</td><td class="number"
                >{fmt(p.length ? (counts[i] / p.length) * 100 : 0, 1)}%</td
              ></tr
            >{/each}</tbody
        >
      </table>
    </div>
  </div>
  <div class="rule-left">
    <h2>Observed transitions</h2>
    <Chart
      dark
      type="heatmap"
      datetime={false}
      height={260}
      xCategories={['0', '1', '2', '3']}
      yCategories={['0', '1', '2', '3']}
      xTitle="From regime"
      yTitle="To regime"
      unit="transitions"
      series={[{ name: 'Consecutive-month transitions', data: transition }]}
      summary="Counts of consecutive monthly transitions between the four classes. Diagonal cells mean the classification stayed unchanged."
    />
  </div>
</section>
<details open>
  <summary>Classification rule & limitations</summary>
  <p>
    Growth and inflation are split at your chosen boundaries into four classes. These thresholds are
    transparent analytical choices, not estimated natural boundaries. Small revisions can change a borderline
    classification. Counts describe the illustrative history and do not estimate future transition
    probabilities.
  </p>
</details>

<style>
  .regime-result {
    padding: 25px 0;
    border-block: 1px solid var(--line);
  }
  .regime-result > * {
    display: block;
  }
  .regime-result strong {
    font-family: var(--serif);
    font-size: 2rem;
    margin: 15px 0;
    font-weight: 400;
  }
  .regime-result small {
    font-size: 0.75rem;
    color: var(--muted);
  }
</style>
