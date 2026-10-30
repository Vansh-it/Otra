<script lang="ts">
  import { economies } from '../../data/economies';
  import { yieldCurve } from '../../data/snapshot';
  import { context } from '../../services/context';
  import { available, fmt } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  let country = 'united-states',
    date = '2025-06-30',
    compare = '2022-06-30';
  const tenors = ['3M', '6M', '1Y', '2Y', '5Y', '10Y', '30Y'];
  $: economy = economies.find((e) => e.id === country)!;
  $: policy = available(economy.indicators.policy.points, $context);
  $: current = policy.filter((p) => p.date <= date).at(-1);
  $: previous = policy.filter((p) => p.date <= compare).at(-1);
  function curve(rate: number) {
    return [rate, rate - 0.12, rate - 0.3, rate - 0.5, rate - 0.18, rate + 0.15, rate + 0.4].map(
      (v, i) => v + (rate > 3 ? -0.15 * i : 0.1 * i),
    );
  }
  $: now = current ? curve(current.value) : [];
  $: before = previous ? curve(previous.value) : [];
  $: spread = policy.map((p) => ({ date: p.date, value: curve(p.value)[5] - curve(p.value)[0] }));
  $: inverted = spread.filter((p) => p.date <= date && p.value < 0).length;
</script>

<!--
  Observed curve. Rendered only when the pipeline has published real US
  Treasury par yields; otherwise nothing is shown and the constructed reference
  curve below keeps its explicit illustrative disclosure.
-->
{#if yieldCurve?.available && yieldCurve.tenors.some((t) => t.value !== null)}
  {@const observed = yieldCurve.tenors.filter((t) => t.value !== null)}
  <section class="section" aria-label="Published US Treasury yield curve">
    <span class="eyebrow accent">Published observation · U.S. Department of the Treasury</span>
    <div class="stat-row">
      <div><small>Curve date</small><strong>{yieldCurve.asOf}</strong></div>
      <div>
        <small>10Y–2Y spread</small><strong
          >{yieldCurve.spread10y2y === null ? '—' : fmt(yieldCurve.spread10y2y)} pp</strong
        >
      </div>
      <div>
        <small>10Y–3M spread</small><strong
          >{yieldCurve.spread10y3m === null ? '—' : fmt(yieldCurve.spread10y3m)} pp</strong
        >
      </div>
      <div><small>Classification</small><strong>{yieldCurve.classification}</strong></div>
    </div>
    <Chart
      dark
      datetime={false}
      categories={observed.map((t) => t.label)}
      unit="% yield"
      height={280}
      series={[{ name: 'Observed par yield', data: observed.map((t) => t.value!), color: '#cfab74' }]}
      summary="Observed US Treasury constant-maturity par yields for the most recent published date with at least three tenors. Missing tenors are omitted, never interpolated."
    />
    <p class="note">
      Daily par yields published by the U.S. Treasury. A tenor the provider leaves blank on this date is
      omitted rather than filled. The interactive lab below remains a constructed reference curve.
    </p>
  </section>
{/if}

<div class="filters">
  <label
    >Economy<select bind:value={country}
      >{#each economies as e (e.id)}<option value={e.id}>{e.name}</option>{/each}</select
    ></label
  ><label>Curve date<input type="date" min="2015-01-31" max="2025-06-30" bind:value={date} /></label><label
    >Comparison date<input type="date" min="2015-01-31" max="2025-06-30" bind:value={compare} /></label
  ><button
    class="button"
    onclick={() => {
      country = 'united-states';
      date = '2025-06-30';
      compare = '2022-06-30';
    }}>Reset</button
  >
</div>
<div class="stat-row">
  <div><small>10Y–3M spread</small><strong>{now.length ? fmt(now[5] - now[0]) : '—'} pp</strong></div>
  <div>
    <small>Curve classification</small><strong
      >{now.length ? (now[5] < now[0] ? 'Inverted' : 'Upward sloping') : 'No observation'}</strong
    >
  </div>
  <div><small>Inverted observations</small><strong>{inverted} months</strong></div>
</div>
<section class="two-col section">
  <div>
    <h2>The term structure</h2>
    <Chart
      dark
      datetime={false}
      categories={tenors}
      unit="% yield"
      height={350}
      series={[
        { name: current?.date || 'Date outside history', data: now, color: '#cfab74' },
        { name: previous?.date || 'Date outside history', data: before, color: '#92b8bd' },
      ]}
      summary="Illustrative yield curves constructed from the selected economy’s policy series plus a fixed tenor rule. These are not observed sovereign yields."
    />
  </div>
  <div class="rule-left">
    <h2>The spread over time</h2>
    <Chart
      dark
      unit="percentage points"
      height={350}
      series={[
        {
          name: '10Y minus 3M',
          data: spread.filter((p) => p.date <= date).map((p) => [Date.parse(p.date), p.value]),
          color: '#92b8bd',
        },
      ]}
      summary="The derived ten-year minus three-month spread. Negative observations indicate inversion in the constructed reference curve."
    />
  </div>
</section>
<details open>
  <summary>Curve construction & policy context</summary>
  <p>
    This tool demonstrates maturity, inversion and comparison interactions. The canonical policy rate anchors
    a fixed tenor-offset model. Above a 3% policy rate, longer tenors receive a negative slope adjustment;
    otherwise a positive adjustment applies. Counts include all inverted months to the selected date, not
    consecutive duration. Curves are synthetic and cannot be used to infer actual bond pricing or a recession
    forecast.
  </p>
</details>
<a class="text-link" href="/markets/us-10y">Read the US Treasury dossier →</a>
