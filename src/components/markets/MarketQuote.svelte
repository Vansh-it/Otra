<script lang="ts">
  import { context } from '../../services/context';
  import { available, fmt, signed, periodReturn, percentile } from '../../calculations';
  import { marketById } from '../../data/markets';
  // The id, not the instrument: a daily price history is far too large to
  // serialise into island props on every market page.
  export let marketId: string;
  const market = marketById(marketId);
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
