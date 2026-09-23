<script lang="ts">
  import { economies, dimensions } from '../../data/economies';
  import { markets } from '../../data/markets';
  import { context } from '../../services/context';
  import { available, fmt, drawdowns, rollingVol } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  let kind = 'economy',
    subject = 'united-states',
    variable = 'inflation',
    operator = 'above',
    threshold = 3,
    start = '2015-01-01',
    end = '2025-06-30',
    limit = 20;
  $: subjects = kind === 'economy' ? economies : markets;
  $: if (!subjects.some((s) => s.id === subject)) subject = subjects[0].id;
  $: if (kind === 'market' && !['level', 'drawdown', 'volatility'].includes(variable)) {
    variable = 'drawdown';
  }
  $: if (kind === 'economy' && !dimensions.some((d) => d[0] === variable)) {
    variable = 'inflation';
  }
  $: raw =
    kind === 'economy'
      ? economies.find((e) => e.id === subject)!.indicators[variable]?.points || []
      : markets.find((m) => m.id === subject)!.series.points;
  $: p = available(raw, $context).filter((p) => p.date >= start && p.date <= end);
  $: values =
    variable === 'drawdown'
      ? drawdowns(p.map((p) => p.value))
      : variable === 'volatility'
        ? rollingVol(p.map((p) => p.value))
        : p.map((p) => p.value);
  $: availableCount = Math.max(0, p.length - (variable === 'volatility' ? 12 : 0));
  $: matches = p
    .map((p, i) => ({
      ...p,
      value: values[i],
      unit: variable === 'drawdown' ? '% from peak' : variable === 'volatility' ? '% annualized' : p.unit,
    }))
    .filter((_, i) => variable !== 'volatility' || i >= 12)
    .filter((p) => (operator === 'above' ? p.value > threshold : p.value < threshold));
  function reset() {
    kind = 'economy';
    subject = 'united-states';
    variable = 'inflation';
    operator = 'above';
    threshold = 3;
    start = '2015-01-01';
    end = '2025-06-30';
    limit = 20;
  }
</script>

<div class="filters">
  <label
    >Universe<select bind:value={kind}
      ><option value="economy">Economies</option><option value="market">Markets</option></select
    ></label
  ><label
    >Subject<select bind:value={subject}
      >{#each subjects as s (s.id)}<option value={s.id}>{s.name}</option>{/each}</select
    ></label
  ><label
    >Condition<select bind:value={variable}
      >{#if kind === 'economy'}{#each dimensions as d (d[0])}<option value={d[0]}>{d[1]}</option
          >{/each}{:else}<option value="level">Price / yield level</option><option value="drawdown"
          >Drawdown (%)</option
        ><option value="volatility">Rolling volatility (%)</option>{/if}</select
    ></label
  ><label
    >Operator<select bind:value={operator}
      ><option value="above">Greater than</option><option value="below">Less than</option></select
    ></label
  ><label>Threshold<input type="number" step="0.1" bind:value={threshold} /></label><label
    >From<input type="date" bind:value={start} /></label
  ><label>To<input type="date" bind:value={end} /></label><button class="button" onclick={reset}>Reset</button
  >
</div>
<div class="stat-row">
  <div><small>Matching months</small><strong>{matches.length}</strong></div>
  <div><small>Available observations</small><strong>{availableCount}</strong></div>
  <div>
    <small>Share of window</small><strong
      >{fmt(availableCount ? (matches.length / availableCount) * 100 : 0, 1)}%</strong
    >
  </div>
</div>
<section class="section">
  <h2>The condition in historical context</h2>
  <Chart
    dark
    height={300}
    unit={variable === 'drawdown'
      ? '% from peak'
      : variable === 'volatility'
        ? '% annualized'
        : raw[0]?.unit || '%'}
    series={[
      {
        name: 'Indicator',
        data: p.map((p, i) => [Date.parse(p.date), values[i]]).slice(variable === 'volatility' ? 12 : 0),
        color: '#92b8bd',
      },
      {
        name: 'Threshold',
        data: p.map((p) => [Date.parse(p.date), threshold]),
        color: '#cfab74',
        dashStyle: 'Dash',
      },
    ]}
    summary="The indicator and its selected threshold are shown over the same date window. Matching observations appear in the table."
  />
</section>
<div class="table-wrap">
  <table>
    <thead
      ><tr
        ><th>Observation date</th><th class="number">Reading</th><th>Condition</th><th>Related analysis</th
        ></tr
      ></thead
    ><tbody
      >{#each matches.slice(0, limit) as m (m.date)}<tr
          ><td>{m.date}</td><td class="number">{fmt(m.value)} {m.unit}</td><td>{operator} {threshold}</td><td
            ><a
              href={(kind === 'economy' ? '/economies/' : '/markets/') +
                subject +
                '?t=' +
                m.date +
                '&mode=then'}>Inspect then →</a
            ></td
          ></tr
        >{:else}<tr><td colspan="4">No months match. Adjust the threshold or widen the date range.</td></tr
        >{/each}</tbody
    >
  </table>
</div>
{#if matches.length > limit}<button class="button" style="margin-top:15px" onclick={() => (limit += 30)}
    >Show 30 more observations</button
  >{/if}
<details>
  <summary>Methodology & limitations</summary>
  <p>
    Each observation is checked against one explicit condition. Consecutive matches are separate months, not
    separate crises. A match does not imply the same subsequent outcome. Values are generated from the OTRA
    canonical reference dataset. Threshold selection after observing outcomes introduces selection bias.
  </p>
</details>
