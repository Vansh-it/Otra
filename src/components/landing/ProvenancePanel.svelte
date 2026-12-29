<script lang="ts">
  interface Point {
    date: string;
    value: number;
    status: string;
    sourceId: string;
  }
  interface Provenance {
    id: string;
    label: string;
    provider: string;
    latestPeriod: string | null;
    frequency: string;
    status: string;
    observations: number;
    retrievedAt: string | null;
    unit: string;
    points: Point[];
  }

  export let series: Provenance;

  const W = 640;
  const H = 300;
  const PAD = { top: 24, right: 18, bottom: 34, left: 46 };

  $: points = series.points;
  $: values = points.map((p) => p.value);
  $: minV = values.length ? Math.min(...values) : 0;
  $: maxV = values.length ? Math.max(...values) : 1;
  $: span = maxV - minV || 1;
  $: lo = minV - span * 0.12;
  $: hi = maxV + span * 0.12;
  function xAt(i: number) {
    return PAD.left + (i / Math.max(1, points.length - 1)) * (W - PAD.left - PAD.right);
  }
  function yAt(v: number) {
    return H - PAD.bottom - ((v - lo) / (hi - lo)) * (H - PAD.top - PAD.bottom);
  }
  $: linePath = points
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xAt(i).toFixed(1)},${yAt(p.value).toFixed(1)}`)
    .join(' ');
  $: areaPath = linePath
    ? `${linePath} L${xAt(points.length - 1).toFixed(1)},${H - PAD.bottom} L${xAt(0).toFixed(1)},${H - PAD.bottom} Z`
    : '';
  $: ticks = [lo + (hi - lo) * 0.15, lo + (hi - lo) * 0.5, lo + (hi - lo) * 0.85];
  let selected = Math.max(0, series.points.length - 1);
  $: selected = Math.min(selected, Math.max(0, points.length - 1));
  $: active = points[selected] ?? null;
  $: yearTicks = (() => {
    if (points.length < 2) return [];
    const seen: string[] = [];
    const out: { i: number; label: string }[] = [];
    const step = Math.max(1, Math.floor(points.length / 5));
    for (let i = 0; i < points.length; i += step) {
      const year = points[i].date.slice(0, 4);
      if (!seen.includes(year)) {
        seen.push(year);
        out.push({ i, label: year });
      }
    }
    return out;
  })();

  function fmtPeriod(d: string | null) {
    if (!d) return 'Unavailable';
    const date = new Date(d + 'T12:00:00Z');
    return date.toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' });
  }
  function fmtRetrieved(d: string | null) {
    if (!d) return '—';
    const date = new Date(d);
    if (Number.isNaN(date.getTime())) return d;
    return date.toLocaleDateString('en-GB', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
      timeZone: 'UTC',
    });
  }
  function fmtValue(v: number) {
    return new Intl.NumberFormat('en-US', { maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(v);
  }
  function str(value?: string | null) {
    return (value ?? 'unavailable').toUpperCase();
  }

  function pick(index: number) {
    selected = Math.max(0, Math.min(points.length - 1, index));
  }

  function onMove(event: PointerEvent) {
    const target = event.currentTarget as HTMLElement;
    const rect = target.getBoundingClientRect();
    const svgX = ((event.clientX - rect.left) / rect.width) * W;
    const ratio = (svgX - PAD.left) / (W - PAD.left - PAD.right);
    pick(Math.round(ratio * (points.length - 1)));
  }

  function onKey(event: KeyboardEvent) {
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      pick(selected - 1);
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      pick(selected + 1);
    } else if (event.key === 'Home') {
      event.preventDefault();
      pick(0);
    } else if (event.key === 'End') {
      event.preventDefault();
      pick(points.length - 1);
    }
  }

  const STATUSES = ['OBSERVED', 'REVISED', 'PROVISIONAL', 'ILLUSTRATIVE', 'UNAVAILABLE'];
</script>

<div class="provenance-layout">
  <div class="chart-card">
    <div class="chart-top">
      <div>
        <span class="chart-series-label">{series.label}</span>
        <span class="chart-series-id">{series.id} · {series.unit}</span>
      </div>
      {#if active}
        <div class="chart-reading">
          <strong>{fmtValue(active.value)}<small>{series.unit}</small></strong>
          <span>{fmtPeriod(active.date)}</span>
        </div>
      {/if}
    </div>

    <div
      class="chart-wrap"
      role="slider"
      tabindex="0"
      aria-label={`${series.label}. Move the pointer or use arrow keys to inspect observations.`}
      aria-valuemin="0"
      aria-valuemax={Math.max(0, points.length - 1)}
      aria-valuenow={selected}
      aria-valuetext={active ? `${fmtPeriod(active.date)}: ${fmtValue(active.value)} ${series.unit}` : 'No observation'}
      onpointermove={onMove}
      onpointerdown={onMove}
      onkeydown={onKey}
    >
      <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
        <defs>
          <linearGradient id="prov-area" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#7f2d43" stop-opacity="0.18" />
            <stop offset="100%" stop-color="#7f2d43" stop-opacity="0.01" />
          </linearGradient>
        </defs>
        <g stroke="rgba(38,51,55,0.12)" stroke-width="1">
          {#each ticks as tick (tick)}
            <line x1={PAD.left} x2={W - PAD.right} y1={yAt(tick)} y2={yAt(tick)} />
          {/each}
        </g>
        {#each ticks as tick (tick)}
          <text x={PAD.left - 8} y={yAt(tick) + 3} text-anchor="end" font-size="10" fill="#6c726e">
            {tick.toFixed(1)}
          </text>
        {/each}
        {#each yearTicks as yt (yt.label)}
          <text x={xAt(yt.i)} y={H - 12} text-anchor="middle" font-size="10" fill="#6c726e">{yt.label}</text>
        {/each}
        {#if areaPath}
          <path d={areaPath} fill="url(#prov-area)" />
          <path
            d={linePath}
            fill="none"
            stroke="#7f2d43"
            stroke-width="2"
            stroke-linejoin="round"
            stroke-linecap="round"
          />
        {/if}
        {#if active}
          <line
            x1={xAt(selected)}
            x2={xAt(selected)}
            y1={PAD.top - 6}
            y2={H - PAD.bottom + 6}
            stroke="#ac8d51"
            stroke-width="1"
          />
          <circle cx={xAt(selected)} cy={yAt(active.value)} r="6" fill="#ac8d51" opacity="0.25" />
          <circle cx={xAt(selected)} cy={yAt(active.value)} r="3.4" fill="#7f2d43" stroke="#fcfaf5" stroke-width="1.4" />
        {/if}
      </svg>
    </div>

    <div class="chart-foot">
      <span>
        {points.length} recent observations shown · native frequency preserved · no interpolation
      </span>
      <span class="status-chip">{str(active?.status)}</span>
    </div>
  </div>

  <aside class="meta-panel" aria-label="Series provenance">
    <div class="meta-head">
      <span class="meta-kicker">Provenance / live panel</span>
      <h3>What sits behind the line.</h3>
    </div>
    <dl class="meta-list">
      <div><dt>Series</dt><dd>{series.label}</dd></div>
      <div><dt>Provider</dt><dd>{series.provider}</dd></div>
      <div><dt>Latest period</dt><dd>{fmtPeriod(series.latestPeriod)}</dd></div>
      <div><dt>Native frequency</dt><dd class="cap">{series.frequency}</dd></div>
      <div><dt>Selected point</dt><dd>{active ? fmtPeriod(active.date) : '—'}</dd></div>
      <div><dt>Observation status</dt><dd><span class="status-chip">{str(active?.status)}</span></dd></div>
      <div><dt>Observation count</dt><dd>{new Intl.NumberFormat('en-US').format(series.observations)}</dd></div>
      <div><dt>Retrieved</dt><dd>{fmtRetrieved(series.retrievedAt)}</dd></div>
    </dl>
    <div class="status-legend" aria-label="Observation states">
      {#each STATUSES as s (s)}
        <span class:current={str(active?.status) === s}>{s}</span>
      {/each}
    </div>
    <p class="meta-note">
      A point is shown only when a provider published it. Unavailable observations stay unavailable;
      they are never replaced with zeroes or estimates.
    </p>
    <a class="meta-link" href="/sources">Inspect the full source catalog <span aria-hidden="true">↗</span></a>
  </aside>
</div>

<style>
  .provenance-layout {
    display: grid;
    grid-template-columns: minmax(0, 1.65fr) minmax(280px, 1fr);
    gap: 28px;
    align-items: stretch;
  }
  .chart-card {
    background: #fcfaf5;
    border: 1px solid #d5d3c9;
    padding: 24px 24px 16px;
    min-width: 0;
  }
  .chart-top {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 18px;
    margin-bottom: 10px;
  }
  .chart-series-label {
    display: block;
    font-size: 0.875rem;
    font-weight: 500;
    color: #263337;
    line-height: 1.4;
  }
  .chart-series-id {
    display: block;
    margin-top: 4px;
    font-size: 0.6875rem;
    color: #7b817d;
    letter-spacing: 0.02em;
  }
  .chart-reading {
    text-align: right;
    flex: none;
  }
  .chart-reading strong {
    display: block;
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: 1.85rem;
    font-weight: 450;
    line-height: 1;
    color: #7f2d43;
    font-variant-numeric: tabular-nums;
  }
  .chart-reading strong small {
    font-family: 'IBM Plex Sans', Arial, sans-serif;
    font-size: 0.6875rem;
    color: #6c726e;
    margin-left: 4px;
  }
  .chart-reading > span {
    display: block;
    font-size: 0.6875rem;
    color: #6c726e;
    margin-top: 5px;
  }
  .chart-wrap svg {
    display: block;
    width: 100%;
    height: auto;
    touch-action: pan-y;
    cursor: crosshair;
    outline-offset: 4px;
  }
  .chart-wrap:focus-visible {
    outline: 2px solid #7f2d43;
  }
  .chart-foot {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    border-top: 1px solid #e2ded3;
    padding-top: 12px;
    font-size: 0.6875rem;
    color: #7b817d;
  }
  .status-chip {
    display: inline-flex;
    align-items: center;
    font-size: 0.625rem;
    letter-spacing: 0.08em;
    font-weight: 600;
    color: #7f2d43;
    border: 1px solid rgba(127, 45, 67, 0.3);
    background: rgba(127, 45, 67, 0.05);
    padding: 3px 7px;
    white-space: nowrap;
  }
  .meta-panel {
    background: #17272e;
    color: #e7e7df;
    padding: 28px 26px 24px;
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .meta-kicker {
    display: block;
    font-size: 0.625rem;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: #c9b185;
    margin-bottom: 12px;
  }
  .meta-head h3 {
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: 1.65rem;
    font-weight: 450;
    line-height: 1.12;
    margin: 0 0 20px;
    color: #f1ede3;
  }
  .meta-list {
    margin: 0 0 18px;
    display: flex;
    flex-direction: column;
  }
  .meta-list > div {
    display: grid;
    grid-template-columns: 122px minmax(0, 1fr);
    gap: 10px;
    padding: 9px 0;
    border-top: 1px solid rgba(255, 255, 255, 0.1);
    font-size: 0.75rem;
    line-height: 1.45;
  }
  .meta-list > div:last-child {
    border-bottom: 1px solid rgba(255, 255, 255, 0.1);
  }
  .meta-list dt {
    color: #9ba9a9;
    font-size: 0.6875rem;
  }
  .meta-list dd {
    margin: 0;
    color: #e7e7df;
    font-variant-numeric: tabular-nums;
  }
  .meta-list dd.cap {
    text-transform: capitalize;
  }
  .meta-panel .status-chip {
    color: #e0c089;
    border-color: rgba(224, 192, 137, 0.4);
    background: rgba(224, 192, 137, 0.08);
  }
  .status-legend {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 16px;
  }
  .status-legend span {
    font-size: 0.5625rem;
    letter-spacing: 0.07em;
    padding: 3px 6px;
    border: 1px solid rgba(255, 255, 255, 0.14);
    color: #9ba9a9;
  }
  .status-legend span.current {
    color: #17272e;
    background: #e0c089;
    border-color: #e0c089;
    font-weight: 600;
  }
  .meta-note {
    font-size: 0.75rem;
    line-height: 1.6;
    color: #a9b6b5;
    margin: 0 0 18px;
  }
  .meta-link {
    margin-top: auto;
    font-size: 0.75rem;
    font-weight: 500;
    color: #e0c089;
    border-bottom: 1px solid rgba(224, 192, 137, 0.4);
    padding-bottom: 3px;
    align-self: flex-start;
  }
  .meta-link:hover {
    color: #fff;
  }
  @media (max-width: 980px) {
    .provenance-layout {
      grid-template-columns: 1fr;
    }
  }
  @media (max-width: 720px) {
    .chart-card {
      padding: 18px 14px 12px;
    }
    .chart-top {
      flex-direction: column;
      gap: 10px;
    }
    .chart-reading {
      text-align: left;
    }
    .meta-panel {
      padding: 22px 18px;
    }
    .meta-list > div {
      grid-template-columns: 110px minmax(0, 1fr);
    }
  }
</style>
