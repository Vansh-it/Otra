<script lang="ts">
  import { onMount } from 'svelte';
  import { markets } from '../../data/markets';
  import { economies } from '../../data/economies';
  import { events } from '../../data/history';
  import { context } from '../../services/context';
  import {
    available,
    normalize,
    drawdowns,
    returns,
    similarity,
    correlation,
    stdev,
    fmt,
    mean,
  } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  import CausalGraph from '../history/CausalGraph.svelte';
  import type { Point } from '../../types';
  let type = 'crisis';
  let a = 'global-financial-crisis';
  let b = 'covid-crash';
  let third = '';
  let metric = 'level';
  let alignment = 'start';
  let window = 60;
  let norm = 'rebased';
  let start = '1929-01-01';
  let end = '2025-06-30';
  function observations(points: Point[]) {
    return available(points, $context).filter((p) => p.date >= start && p.date <= end);
  }
  $: options =
    type === 'crisis'
      ? events.map((e) => ({ id: e.id, name: e.title }))
      : type === 'market'
        ? markets.map((m) => ({ id: m.id, name: m.name }))
        : type === 'economy'
          ? economies.map((e) => ({ id: e.id, name: e.name }))
          : type === 'period'
            ? [
                { id: '2015', name: '2015–2017' },
                { id: '2018', name: '2018–2020' },
                { id: '2021', name: '2021–2023' },
                { id: '2024', name: '2024–2025' },
              ]
            : [
                { id: 'expansion', name: 'Growth above 2%' },
                { id: 'slow', name: 'Growth below 2%' },
                { id: 'inflation', name: 'Inflation above 3%' },
              ];
  $: if (!options.some((o) => o.id === a)) a = options[0].id;
  $: if (!options.some((o) => o.id === b)) b = options[Math.min(1, options.length - 1)].id;
  function raw(id: string) {
    if (type === 'crisis') {
      const e = events.find((e) => e.id === id)!;
      return e.frames
        .filter((f) => $context.mode === 'later' || f.date <= $context.date)
        .filter((f) => f.date >= start && f.date <= end)
        .map((f) => (metric === 'growth' ? f.growth : metric === 'rates' ? f.rate : f.value));
    }
    if (type === 'economy') {
      const e = economies.find((e) => e.id === id)!;
      return observations(
        e.indicators[metric === 'growth' ? 'growth' : metric === 'rates' ? 'policy' : 'inflation'].points,
      ).map((p) => p.value);
    }
    if (type === 'period') {
      return observations(markets[0].series.points)
        .filter((p) => p.date >= id + '-01-01' && p.date <= Number(id) + 2 + '-12-31')
        .map((p) => p.value);
    }
    if (type === 'regime') {
      const e = economies[0];
      return observations(e.indicators[id === 'inflation' ? 'inflation' : 'growth'].points)
        .filter((p) => (id === 'expansion' ? p.value > 2 : id === 'slow' ? p.value <= 2 : p.value > 3))
        .map((p) => p.value);
    }
    return observations(markets.find((m) => m.id === id)!.series.points).map((p) => p.value);
  }
  function transform(v: number[]) {
    let result = v.slice(-window);
    if (metric === 'drawdown') result = drawdowns(result);
    if (metric === 'returns') result = returns(result);
    if (alignment !== 'start' && result.length) {
      const val = alignment === 'peak' ? Math.max(...result) : Math.min(...result);
      result = result.slice(result.indexOf(val));
    }
    return norm === 'standardized'
      ? result.map((x) => (x - mean(result)) / (stdev(result) || 1))
      : normalize(result);
  }
  let va: number[] = [],
    vb: number[] = [],
    vc: number[] = [];
  $: {
    void [type, metric, alignment, window, norm, $context, options, start, end];
    va = transform(raw(a));
    vb = transform(raw(b));
    vc = third && options.some((o) => o.id === third) ? transform(raw(third)) : [];
  }
  $: length = Math.min(va.length, vb.length);
  $: av = va.slice(0, length);
  $: bv = vb.slice(0, length);
  $: score = similarity(av, bv);
  $: corr = correlation(av, bv);
  $: names = [options.find((o) => o.id === a)?.name || a, options.find((o) => o.id === b)?.name || b];
  $: chartSeries = [
    { name: names[0], data: av, color: '#7f2d43' },
    { name: names[1], data: bv, color: '#4f7b86' },
    ...(vc.length
      ? [{ name: options.find((o) => o.id === third)!.name, data: vc.slice(0, length), color: '#ac8d51' }]
      : []),
  ];
  function reset() {
    type = 'crisis';
    a = 'global-financial-crisis';
    b = 'covid-crash';
    third = '';
    metric = 'level';
    alignment = 'start';
    window = 60;
    norm = 'rebased';
    start = '1929-01-01';
    end = '2025-06-30';
  }
  onMount(() => {
    const q = new URLSearchParams(location.search);
    if (['market', 'economy', 'period', 'regime'].includes(q.get('type') || '')) type = q.get('type')!;
  });
</script>

<div class="compare-controls">
  <label
    >Comparison type<select bind:value={type}
      ><option value="crisis">Crisis vs crisis</option><option value="market">Market vs market</option><option
        value="economy">Economy vs economy</option
      ><option value="period">Period vs period</option><option value="regime">Regime vs regime</option
      ></select
    ></label
  ><label
    >Subject A<select bind:value={a}
      >{#each options as o (o.id)}<option value={o.id}>{o.name}</option>{/each}</select
    ></label
  ><span class="versus">/</span><label
    >Subject B<select bind:value={b}
      >{#each options as o (o.id)}<option value={o.id}>{o.name}</option>{/each}</select
    ></label
  >
</div>
<div class="filters">
  <label>From<input type="date" bind:value={start} min="1929-01-01" max="2025-06-30" /></label>
  <label>To<input type="date" bind:value={end} min="1929-01-01" max="2025-06-30" /></label>
  <label
    >Metric family<select bind:value={metric}
      ><option value="level">{type === 'economy' ? 'Inflation' : 'Level'}</option><option value="returns"
        >Relative changes</option
      ><option value="drawdown">Drawdown</option>{#if type === 'crisis' || type === 'economy'}<option
          value="growth">Growth</option
        ><option value="rates">Policy rates</option>{/if}</select
    ></label
  ><label
    >Time alignment<select bind:value={alignment}
      ><option value="start">Window start</option><option value="peak">First maximum</option><option
        value="trough">First minimum</option
      ></select
    ></label
  ><label
    >Normalization<select bind:value={norm}
      ><option value="rebased">Rebased to 100</option><option value="standardized">Z-score</option></select
    ></label
  ><label
    >Observations<select bind:value={window}
      ><option value={12}>12</option><option value={24}>24</option><option value={60}>60</option><option
        value={126}>All</option
      ></select
    ></label
  ><label
    >Optional third series<select bind:value={third}
      ><option value="">None</option>{#each options as o (o.id)}<option value={o.id}>{o.name}</option
        >{/each}</select
    ></label
  ><button class="button" onclick={reset}>Reset</button>
</div>
{#if length > 1}<section class="analysis-grid section">
    <div>
      <span class="eyebrow muted">{norm === 'standardized' ? 'Standardized' : 'Normalized'} trajectories</span
      >
      <h2 style="margin-top:12px">{names[0]} <span class="muted">/</span> {names[1]}</h2>
      <Chart
        datetime={false}
        xTitle={type === 'crisis' ? 'Event frame from alignment' : 'Observation from alignment'}
        unit={norm === 'standardized' ? 'standard deviations' : 'index'}
        height={340}
        series={chartSeries}
        summary="Series are aligned at the selected reference point and truncated to the shorter available path. Similarity does not imply matching future outcomes."
      />
    </div>
    <aside class="rule-left">
      <span class="eyebrow accent">Path-shape similarity</span>
      <div class="similarity-value">{score === null ? '—' : fmt(score, 0)}<small>/100</small></div>
      <p class="note">Across {length} aligned observations of the selected metric. Descriptive only.</p>
      <dl class="comparison-stats">
        <dt>Path correlation</dt>
        <dd>{corr === null ? '—' : fmt(corr)}</dd>
        <dt>A: path dispersion</dt>
        <dd>{fmt(stdev(av))}</dd>
        <dt>B: path dispersion</dt>
        <dd>{fmt(stdev(bv))}</dd>
        <dt>Absolute end gap</dt>
        <dd>{fmt(Math.abs(av.at(-1)! - bv.at(-1)!))}</dd>
      </dl>
      <p class="note">
        The score compares standardized path shapes. Correlation, dispersion and the end gap provide separate
        context; they are not additive score contributions.
      </p>
    </aside>
  </section>
  <div class="two-col section">
    <div>
      <h2>Where the paths separate</h2>
      <Chart
        datetime={false}
        height={240}
        type="area"
        unit={norm === 'standardized' ? 'z-score difference' : 'index points'}
        series={[{ name: 'A minus B', data: av.map((v, i) => v - bv[i]), color: '#8b3147' }]}
        summary="The difference between the two aligned trajectories. A zero reading means equal displayed values, not equivalent fundamentals."
      />
    </div>
    <div class="rule-left">
      <h2>Same shape. Different structures.</h2>
      <p>
        Funding structures, policy capacity and initial valuations are not captured by a single path. A
        similar trajectory cannot establish an equivalent cause.
      </p>
      {#if type === 'crisis'}<p class="note">
          <strong>{names[0]}:</strong>
          {events.find((e) => e.id === a)?.trigger}
        </p>
        <p class="note"><strong>{names[1]}:</strong> {events.find((e) => e.id === b)?.trigger}</p>{:else}<p
          class="note"
        >
          Levels can trend together mechanically. Use the returns view for market co-movement, and examine the
          economic mechanism separately.
        </p>{/if}
    </div>
  </div>{:else}<p class="empty-state">
    Not enough comparable observations. Try start alignment, another subject, a later Time Machine date, or
    Z-score normalization when the first value is zero.
  </p>{/if}
{#if type === 'crisis'}<section class="section" data-hindsight>
    <div class="section-head">
      <h2>The transmission behind subject A</h2>
      <a href={'/history/' + a}>Read the dossier ↗</a>
    </div>
    <CausalGraph event={events.find((e) => e.id === a)!} />
  </section>{/if}
<details open>
  <summary>Similarity methodology & limits</summary>
  <p>
    Each available path is trimmed to the chosen window and alignment. Rebased mode divides by its first value
    and multiplies by 100; a zero baseline is not valid. Z-score subtracts the mean and divides by sample
    standard deviation. Similarity is 100 × max(0, 1 − standardized root-mean-square distance / 2). Every
    selected observation has equal weight. Missing values are not imputed. Event frames are not equal calendar
    durations; regime comparisons join matching observations, not continuous episodes. Structural conditions,
    policy differences and future returns are not included.
  </p>
</details>

<style>
  .compare-controls {
    display: grid;
    grid-template-columns: 1fr 1.5fr auto 1.5fr;
    gap: 25px;
    align-items: end;
    padding: 25px 0;
    border-bottom: 1px solid var(--line);
  }
  .compare-controls select {
    font-size: 0.9375rem;
  }
  .versus {
    font-family: var(--serif);
    font-size: 2.7rem;
    color: var(--line);
  }
  .similarity-value {
    font-family: var(--serif);
    font-size: 5rem;
    line-height: 1;
    margin: 30px 0 15px;
    letter-spacing: -0.06em;
  }
  .similarity-value small {
    font-family: var(--sans);
    font-size: 1rem;
    letter-spacing: 0;
    color: var(--muted);
  }
  .comparison-stats {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 15px;
    font-size: 0.8125rem;
    border-block: 1px solid var(--line);
    padding: 20px 0;
  }
  .comparison-stats dd {
    margin: 0;
    font-variant-numeric: tabular-nums;
  }
  @media (max-width: 720px) {
    .compare-controls {
      grid-template-columns: 1fr 1fr;
      gap: 14px;
    }
    .compare-controls > label:first-child {
      grid-column: 1/-1;
    }
    .versus {
      display: none;
    }
    .compare-controls select {
      width: 100%;
      font-size: 0.8125rem;
    }
    .similarity-value {
      font-size: 4rem;
    }
  }
</style>
