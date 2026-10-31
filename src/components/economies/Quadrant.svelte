<script lang="ts">
  import Chart from '../charts/Chart.svelte';
  import type { Economy } from '../../types';
  import { context } from '../../services/context';
  import { available } from '../../calculations';
  import { economies as allEconomies } from '../../data/economies';
  // Imported on the client instead of serialised into island props.
  const economies: Economy[] = allEconomies;
  $: series = economies.map((e) => {
    const g = available(e.indicators.growth.points, $context).at(-1),
      i = available(e.indicators.inflation.points, $context).at(-1);
    return { name: e.name, data: g && i ? [[g.value, i.value]] : [] };
  });
</script>

<Chart
  {series}
  type="scatter"
  datetime={false}
  xTitle="Real GDP growth (% YoY)"
  yTitle="Consumer inflation (% YoY)"
  unit="%"
  height={290}
  summary="Position compares growth with inflation. Faster growth and lower inflation are distinct dimensions; positions are not forecasts."
/>
