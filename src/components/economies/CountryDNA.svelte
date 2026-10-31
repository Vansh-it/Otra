<script lang="ts">
  import type { Economy } from '../../types';
  import { context } from '../../services/context';
  import { available, percentile, fmt, mean } from '../../calculations';
  import Chart from '../charts/Chart.svelte';
  import { dimensions, economies as allEconomies } from '../../data/economies';
  // The whole dataset is imported on the client instead of being serialised
  // into this island's props. The page passes only an id, so the HTML no
  // longer carries a second copy of every economy's history; the module is a
  // single shared, cacheable JS chunk.
  export let economyId: string;
  const compare: Economy[] = allEconomies;
  const economy: Economy = allEconomies.find((e) => e.id === economyId) ?? allEconomies[0];
  let dimension = 'growth';
  let baseline = 'history';
  $: rows = dimensions.map(([id, label, unit]) => {
    const p = available(economy.indicators[id].points, $context),
      v = p.map((p) => p.value),
      last = v.at(-1);
    return {
      id,
      label,
      unit,
      v,
      p,
      last,
      rank: last === undefined ? 0 : percentile(v, last),
      direction: v.length < 2 ? '—' : v.at(-1)! > v.at(-2)! ? 'Rising' : 'Falling',
    };
  });
  $: selected = rows.find((r) => r.id === dimension)!;
  $: other = compare.find((e) => e.id === baseline);
  $: comparison = other ? available(other.indicators[dimension].points, $context) : [];
  $: series = [
    { name: economy.name, data: selected.p.map((p) => [Date.parse(p.date), p.value]), color: '#7f2d43' },
    ...(other
      ? [{ name: other.name, data: comparison.map((p) => [Date.parse(p.date), p.value]), color: '#447481' }]
      : []),
  ];
</script>

<div class="dna-layout">
  <div>
    <div class="section-head">
      <div>
        <span class="eyebrow muted">Country DNA</span>
        <h2>A macroeconomic fingerprint</h2>
      </div>
    </div>
    <p class="note">Position in its available history. The vertical rule marks the 50th percentile.</p>
    <div class="fingerprint">
      {#each rows as r (r.id)}<button
          class:selected={dimension === r.id}
          onclick={() => (dimension = r.id)}
          aria-pressed={dimension === r.id}
          ><span>{r.label}</span><span class="dna-band"
            ><i style:left={Math.max(1, Math.min(98, r.rank)) + '%'}></i></span
          ><strong>{r.last === undefined ? '—' : fmt(r.last, 1)} <small>{r.unit}</small></strong><span
            class="dna-direction">{r.direction}</span
          ></button
        >{/each}
    </div>
    <div class="dna-scale"><span>0th</span><span>Historical median</span><span>100th percentile</span></div>
  </div>
  <div class="rule-left">
    <label class="inline-label" style="justify-content:flex-end"
      >Compare with<select bind:value={baseline}
        ><option value="history">Own history</option
        >{#each compare.filter((e) => e.id !== economy.id) as e (e.id)}<option value={e.id}>{e.name}</option
          >{/each}</select
      ></label
    >
    <h3 style="margin-top:24px">{selected.label}</h3>
    <div class="metric-value">{fmt(selected.last, 1)} <small>{selected.unit}</small></div>
    <p class="note">{fmt(selected.rank, 0)}th percentile · {selected.direction} · {$context.date}</p>
    <Chart
      {series}
      height={245}
      unit={selected.unit}
      summary={selected.label +
        ' compared with its available reference history. Select another dimension to inspect its underlying series.'}
    />
    <p class="note">
      Historical mean: {fmt(mean(selected.v), 1)}
      {selected.unit}. Percentiles use only observations available in the selected context.
    </p>
    <a class="text-link" href="/compare?type=economy">Open economy comparison →</a>
  </div>
</div>

<style>
  .dna-layout {
    display: grid;
    grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
    gap: 32px;
  }
  .fingerprint button {
    display: grid;
    grid-template-columns: 1.4fr 1fr 1.1fr 0.6fr;
    align-items: center;
    gap: 15px;
    width: 100%;
    padding: 14px 0;
    border-top: 1px solid var(--line);
    font-size: 0.8125rem;
    text-align: left;
  }
  .fingerprint button.selected {
    color: var(--accent);
  }
  .dna-band {
    height: 8px;
    background: #d9ddd2;
    position: relative;
  }
  .dna-band:before {
    content: '';
    height: 17px;
    width: 1px;
    background: #879187;
    position: absolute;
    left: 50%;
    top: -4px;
  }
  .dna-band i {
    height: 10px;
    width: 6px;
    background: var(--accent);
    position: absolute;
    top: -1px;
  }
  .fingerprint strong {
    text-align: right;
    font-weight: 500;
    white-space: nowrap;
  }
  .fingerprint small {
    font-size: 0.625rem;
    font-weight: 400;
  }
  .dna-direction {
    font-size: 0.6875rem;
    color: var(--muted);
    text-align: right;
  }
  .dna-scale {
    display: flex;
    justify-content: space-between;
    font-size: 0.625rem;
    color: var(--muted);
    margin-top: 8px;
  }
  @media (max-width: 900px) {
    .dna-layout {
      grid-template-columns: 1fr;
    }
    .dna-layout > .rule-left {
      border-left: 0;
      padding-left: 0;
    }
    .fingerprint button {
      grid-template-columns: 1.3fr 1fr 1fr 0.6fr;
    }
  }
  @media (max-width: 430px) {
    .fingerprint button {
      grid-template-columns: 1.4fr 1fr 1fr;
      gap: 9px;
    }
    .dna-direction {
      display: none;
    }
  }
</style>
