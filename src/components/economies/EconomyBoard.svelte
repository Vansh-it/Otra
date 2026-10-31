<script lang="ts">
  import type { Economy } from '../../types';
  import { context } from '../../services/context';
  import { available, fmt, percentile } from '../../calculations';
  import { dimensions, economies as allEconomies } from '../../data/economies';
  import Chart from '../charts/Chart.svelte';
  // Imported on the client instead of serialised into island props.
  const economies: Economy[] = allEconomies;
  let region = 'All';
  let order = 'growth';
  $: rows = economies
    .filter((e) => region === 'All' || e.region === region)
    .map((e) => ({
      e,
      v: Object.fromEntries(
        dimensions.map(([id]) => [id, available(e.indicators[id].points, $context).at(-1)?.value]),
      ),
    }))
    .sort((a, b) => (b.v[order] || 0) - (a.v[order] || 0));
  $: heat = rows.flatMap(({ e }, y) =>
    dimensions.slice(0, 8).flatMap(([k], x) => {
      const p = available(e.indicators[k].points, $context).map((p) => p.value);
      return p.length ? [[x, y, percentile(p, p.at(-1)!)]] : [];
    }),
  );
</script>

<div class="filters">
  <label
    >Region<select bind:value={region}
      ><option>All</option><option>Americas</option><option>Asia</option><option>Europe</option></select
    ></label
  ><label
    >Rank economies by<select bind:value={order}
      >{#each dimensions.slice(0, 8) as [id, label] (id)}<option value={id}>{label}</option>{/each}</select
    ></label
  >
</div>
<Chart
  type="heatmap"
  datetime={false}
  height={300}
  xCategories={dimensions.slice(0, 8).map((d) => d[1])}
  yCategories={rows.map((r) => r.e.name)}
  unit="percentile"
  series={[{ name: 'Own-history percentile', data: heat }]}
  summary="Each cell is the latest reading’s percentile in that economy’s available history. Percentiles compare position, not economic welfare."
/>
<div class="table-wrap">
  <table>
    <thead
      ><tr
        ><th>Economy</th><th class="number">Growth</th><th class="number">Inflation</th><th class="number"
          >Policy</th
        ><th class="number hide-mobile">Labour</th><th class="number hide-mobile">Credit</th><th
          class="hide-mobile">Reference regime</th
        ></tr
      ></thead
    ><tbody
      >{#each rows as r (r.e.id)}<tr
          ><td class="name-cell"
            ><a href={'/economies/' + r.e.id}
              ><strong>{r.e.name} ↗</strong><small>{r.e.code} · {r.e.region}</small></a
            ></td
          >{#each ['growth', 'inflation', 'policy', 'labour', 'credit'] as k, i (k)}<td
              class="number"
              class:hide-mobile={i > 2}>{fmt(r.v[k], 1)}%</td
            >{/each}<td class="hide-mobile"
            ><span class="tag current-only">{r.e.regime}</span><span class="historical-only"
              >Historical context</span
            ></td
          ></tr
        >{/each}</tbody
    >
  </table>
</div>
<p class="note" style="margin-top:12px">
  Growth, inflation and credit: % YoY. Labour: unemployment rate. Policy: level. Source: OTRA reference data · {$context.date}.
</p>
