<script lang="ts">
  import Chart from '../charts/Chart.svelte';
  import { context } from '../../services/context';
  import { available, normalize } from '../../calculations';
  import type { ChartSeries } from '../../types';
  import { marketById } from '../../data/markets';
  // Ids, not instrument objects: four price histories used to be serialised
  // into every page that shows a chart.
  export let ids: string[] = [];
  $: instruments = ids.map(marketById);
  export let stock = false;
  export let dark = false;
  export let height = 320;
  export let initialPeriod = 12;
  export let initialMode = 'rebased';
  let period = initialPeriod;
  let mode = initialMode;
  // `instruments` is derived from `ids` below, so it does not exist yet at
  // declaration time: default the selection once, then leave it to the user.
  let chosen: string[] = [];
  $: if (chosen.length === 0 && instruments.length) chosen = instruments.slice(0, 4).map((m) => m.id);
  let display: ChartSeries[] = [];
  $: display = instruments
    .filter((m) => chosen.includes(m.id))
    .map((m) => {
      let p = available(m.series.points, $context);
      if (period) p = p.slice(-period - 1);
      let values = p.map((p) => p.value);
      if (mode === 'rebased') values = normalize(values);
      return { name: m.name, color: m.color, data: p.map((p, i) => [Date.parse(p.date), values[i]]) };
    });
</script>

<div class="chart-toolbar">
  <div class="segmented" aria-label="Chart period">
    {#each [[6, '6M'], [12, '1Y'], [60, '5Y'], [0, 'All']] as p (p[0])}<button
        class:active={period === p[0]}
        onclick={() => (period = Number(p[0]))}>{p[1]}</button
      >{/each}
  </div>
  <label class="inline-label"
    >Display <select bind:value={mode}
      ><option value="rebased">Rebased to 100</option><option value="absolute"
        >{instruments.length === 1 ? 'Level / yield' : 'Native units'}</option
      ></select
    ></label
  >
</div>
{#if instruments.length > 1}<div class="series-picks">
    {#each instruments as m (m.id)}<label style:--series-color={m.color}
        ><input type="checkbox" value={m.id} bind:group={chosen} />{m.ticker}</label
      >{/each}
  </div>{/if}
{#if display.some((s) => s.data.length)}<Chart
    series={display}
    {stock}
    {height}
    {dark}
    unit={mode === 'rebased' ? 'index' : instruments.length === 1 ? instruments[0].unit : 'native units'}
    summary={mode === 'rebased'
      ? 'Performance starts at 100 at the beginning of the selected window. Tap a legend label to show or hide that series.'
      : 'Levels are expressed in native units. Differing asset units are not directly comparable.'}
  />{:else}<p class="empty-state">
    No observations in this selection. Market reference history begins in January 2015. Try a later date or
    select an instrument.
  </p>{/if}
