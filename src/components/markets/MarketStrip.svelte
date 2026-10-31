<script lang="ts">
  import { context } from '../../services/context';
  import { available, fmt, signed, periodReturn } from '../../calculations';
  import { marketById } from '../../data/markets';
  // Ids, not instrument objects: the page ships six ids instead of six full
  // price histories into the island's inline props.
  export let ids: string[] = [];
  $: instruments = ids.map(marketById);
  $: rows = instruments.map((m) => ({ m, p: available(m.series.points, $context) }));
</script>

<div class="market-strip">
  {#each rows as { m, p } (m.id)}<a class="market-tick" href={'/markets/' + m.id}
      ><div class="tick-top"><span>{m.name}</span><span>{m.unit}</span></div>
      <div class="tick-value">
        <span class="num">{fmt(p.at(-1)?.value, m.unit === '%' ? 2 : 2)}</span>{#if p.length > 1}<small
            class:positive={periodReturn(
              p.map((p) => p.value),
              1,
            ) >= 0}
            class:negative={periodReturn(
              p.map((p) => p.value),
              1,
            ) < 0}
            >{signed(
              periodReturn(
                p.map((p) => p.value),
                1,
              ),
            )}% <span class="muted">1M</span></small
          >{/if}
      </div></a
    >{/each}
</div>
