<script lang="ts">
  import { context } from '../../services/context';
  import { marketById } from '../../data/markets';
  import {
    available,
    drawdowns,
    rollingVol,
    periodReturn,
    signed,
    returns,
    correlation,
    fmt,
  } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  // Ids, not instruments: see MarketQuote.
  export let marketId: string;
  export let relatedId: string;
  const market = marketById(marketId);
  const related = marketById(relatedId);
  $: p = available(market.series.points, $context);
  $: values = p.map((p) => p.value);
  $: dd = drawdowns(values);
  $: vol = rollingVol(values);
  $: rets = returns(values);
  $: buckets = Array.from(
    { length: 9 },
    (_, i) => rets.filter((v) => v >= -20 + i * 5 && v < -15 + i * 5).length,
  );
  $: other = available(related.series.points, $context);
  $: corr = correlation(rets, returns(other.map((p) => p.value)));
</script>

<div class="stat-row">
  {#each [1, 3, 6, 12, 60] as n (n)}<div>
      <small>{n < 12 ? n + 'M' : n / 12 + 'Y'} relative change</small><strong
        class:positive={periodReturn(values, n) >= 0}
        class:negative={periodReturn(values, n) < 0}
        >{values.length > n ? signed(periodReturn(values, n)) + '%' : '—'}</strong
      >
    </div>{/each}
</div>
<div class="two-col section" id="drawdown">
  <div>
    <span class="eyebrow muted">Peak-to-trough distance</span>
    <h2 style="margin-top:12px">Drawdown history</h2>
    <Chart
      type="area"
      unit="%"
      height={280}
      series={[{ name: 'Drawdown', data: p.map((x, i) => [Date.parse(x.date), dd[i]]), color: '#8b3147' }]}
      summary="Percentage below the highest prior monthly level. Monthly sampling may miss deeper intra-month losses."
    />
  </div>
  <div class="rule-left">
    <span class="eyebrow muted">12-month rolling window</span>
    <h2 style="margin-top:12px">Volatility, through time</h2>
    <Chart
      unit="% annualized"
      height={280}
      series={[
        {
          name: 'Rolling volatility',
          data: p.map((x, i) => [Date.parse(x.date), vol[i]]).slice(12),
          color: '#4d727c',
        },
      ]}
      summary="Rolling sample standard deviation of monthly returns, annualized. Initial months have insufficient observations."
    />
  </div>
</div>
<div class="two-col section">
  <div>
    <h2>The distribution of returns</h2>
    <Chart
      datetime={false}
      type="column"
      categories={Array.from({ length: 9 }, (_, i) => -20 + i * 5 + ' to ' + (-15 + i * 5) + '%')}
      unit="months"
      height={270}
      series={[{ name: 'Monthly return frequency', data: buckets, color: '#7b4a57' }]}
      summary="Monthly returns grouped into five-percentage-point bands. Values outside the displayed range are excluded."
    />
  </div>
  <div class="rule-left">
    <span class="eyebrow muted">Observed relationship</span>
    <h2 style="margin-top:12px">{market.ticker} × {related.ticker}</h2>
    <div class="metric-value">{corr === null ? 'Insufficient history' : fmt(corr)}</div>
    <p class="note">Pearson correlation of monthly returns over the available window.</p>
    <p>{market.note}</p>
    <div class="button-row">
      <a class="button" href={'/markets/' + related.id}>Inspect {related.ticker} ↗</a><a
        class="button"
        href="/labs/correlation">Test the relationship →</a
      >
    </div>
  </div>
</div>
