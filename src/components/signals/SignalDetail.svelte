<script lang="ts">
  import type { Signal } from '../../types';
  import { signalReading } from '../../services/signals';
  import { context } from '../../services/context';
  import { fmt } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  export let signal: Signal;
  $: reading = signalReading(signal, $context);
  // Attribute the actual inputs: a sourced series must not be described as the
  // illustrative reference dataset, and vice versa.
  $: sourceIds = [...new Set(reading.points.map((p) => p.sourceId))];
  $: attribution = sourceIds.includes('otra-reference')
    ? 'OTRA illustrative reference dataset'
    : 'published observations (' + sourceIds.join(', ') + ')';
  $: isIllustrative = sourceIds.includes('otra-reference');
  $: min = reading.values.length ? Math.floor(Math.min(...reading.values)) : 0;
  $: max = reading.values.length ? Math.ceil(Math.max(...reading.values)) : 0;
  $: step = (max - min) / 8 || 1;
  $: bins = Array.from(
    { length: 8 },
    (_, i) =>
      reading.values.filter((v) => v >= min + i * step && (i === 7 ? v <= max : v < min + (i + 1) * step))
        .length,
  );
</script>

<div class="stat-row">
  <div><small>Current reading</small><strong>{fmt(reading.value, 2)} {signal.unit}</strong></div>
  <div><small>State</small><strong>{reading.status}</strong></div>
  <div><small>Direction</small><strong>{reading.direction}</strong></div>
  <div><small>Duration</small><strong>{reading.duration} {reading.periodUnit}</strong></div>
  <div><small>Own-history percentile</small><strong>{fmt(reading.percentile, 0)}th</strong></div>
</div>
{#if reading.value === undefined}
  <p class="note" style="margin:0 0 16px">
    No published observation backs this condition, so the reading is reported as unavailable rather
    than estimated from reference data.
  </p>
{/if}
<div class="two-col section">
  <div>
    <h2>The observed condition</h2>
    <Chart
      unit={signal.unit}
      height={320}
      series={[
        {
          name: signal.name,
          data: reading.points.map((p) => [Date.parse(p.date), p.value]),
          color: '#7f2d43',
        },
        {
          name: 'Activation threshold',
          data: reading.points.map((p) => [Date.parse(p.date), signal.threshold]),
          color: '#a38e6e',
          dashStyle: 'Dash',
        },
      ]}
      summary={signal.definition + ' The dashed line is the activation threshold.'}
    />
  </div>
  <div class="rule-left">
    <h2>Where the reading sits</h2>
    <Chart
      datetime={false}
      type="column"
      height={320}
      unit={reading.periodUnit}
      categories={bins.map((_, i) => fmt(min + i * step, 1))}
      series={[{ name: reading.cadence + ' observations', data: reading.values.length ? bins : [], color: '#547a70' }]}
      summary={`Frequency distribution of the same indicator's ${reading.cadence} readings, in eight equal-width bins.`}
    />
  </div>
</div>
<details open>
  <summary>Definition, trigger & methodology</summary>
  <p>
    {signal.definition} The state is computed from the canonical series - the pipeline evaluates it and the
    browser applies the same chronological algorithm - never assigned manually. Strength uses the directional
    empirical percentile over available history. Source: {attribution}, through {$context.date}.
    {#if isIllustrative}That series is illustrative reference data, not a provider observation.{/if}
  </p>
</details>
<details>
  <summary>Interpretation boundaries</summary>
  <p>
    {signal.caveat} A condition can remain active without a crisis or market reversal. This is not an investment
    recommendation.
  </p>
</details>
