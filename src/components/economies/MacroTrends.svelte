<script lang="ts">
  import type { Economy } from '../../types';
  import { context } from '../../services/context';
  import { available } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  import { economies as allEconomies } from '../../data/economies';
  // Imported on the client rather than serialised per island: four instances
  // of this chart on one page used to ship four copies of every indicator.
  export let economyId: string;
  const economy: Economy = allEconomies.find((e) => e.id === economyId) ?? allEconomies[0];
  export let keys: string[] = ['growth', 'inflation', 'policy'];
  export let title = 'Growth, prices and policy';
  export let unit = '%';
  let period = 60;
  $: series = keys.map((k) => ({
    name: economy.indicators[k].label,
    data: available(economy.indicators[k].points, $context)
      .slice(-period)
      .map((p) => [Date.parse(p.date), p.value]),
  }));
</script>

<div class="macro-trends">
  <div class="section-head">
    <h2>{title}</h2>
    <label class="inline-label"
      >History<select bind:value={period}
        ><option value={24}>2 years</option><option value={60}>5 years</option><option value={126}>All</option
        ></select
      ></label
    >
  </div>
  <Chart
    {series}
    {unit}
    height={290}
    summary={keys.map((k) => economy.indicators[k].label).join(', ') +
      '. Provider observations aligned to month-ends; illustrative series are labelled on the Sources page. ' +
      'Legends select or hide a series.'}
  />
</div>

<style>
  .macro-trends {
    min-width: 0;
  }
</style>
