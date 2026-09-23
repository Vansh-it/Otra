<script lang="ts">
  import type { Market } from '../../types';
  import { context } from '../../services/context';
  import { available, fmt, signed, periodReturn, percentile } from '../../calculations';
  export let market: Market;
  $: points = available(market.series.points, $context);
  $: values = points.map((p) => p.value);
  $: change = periodReturn(values, 1);
</script>

<div>
  <div class="quote">{fmt(values.at(-1))} <small class="muted">{market.unit}</small></div>
  <p class:positive={change >= 0} class:negative={change < 0} style="margin:12px 0 0">
    {values.length > 1 ? signed(values.at(-1)! - values.at(-2)!) : '—'} · {signed(change)}%
    <span class="muted">1M</span>
  </p>
  <p class="note" style="margin:6px 0 0">
    {$context.date} · {values.length
      ? fmt(percentile(values, values.at(-1)!), 0) + 'th percentile'
      : 'No observations'}
  </p>
</div>
