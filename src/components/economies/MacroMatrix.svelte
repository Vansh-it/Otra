<script lang="ts">
  import type { Economy } from '../../types';
  import { context } from '../../services/context';
  import { available, fmt } from '../../calculations';
  import ExplainThis from '../explain/ExplainThis.svelte';
  import { economies as allEconomies } from '../../data/economies';
  // Imported on the client instead of serialised into island props.
  const economies: Economy[] = allEconomies;
  export let dark = true;
  export let explainId: string = '';
  $: rows = economies.map((e) => ({
    e,
    v: ['growth', 'inflation', 'policy'].map(
      (k) => available(e.indicators[k].points, $context).at(-1)?.value,
    ),
  }));
  function color(value: number | undefined, index: number) {
    if (value === undefined) return 'transparent';
    const good = index === 1 ? value < 3 : value > 2;
    return good ? '#547e686b' : '#ae756057';
  }
</script>

<div class:dark-panel={dark}>
  <div class="regime-heading">
    <strong class="eyebrow">Global macro monitor</strong><span>%, annualized / YoY</span>
  </div>
  <div class="regime-grid">
    <span>Economy</span><span>Growth</span><span>Inflation</span><span>Policy</span
    >{#each rows as { e, v } (e.id)}<a href={'/economies/' + e.id}>{e.name}</a>{#each v as value, i (i)}<div
          class="regime-cell"
          style:background={color(value, i)}
          title={value === undefined
            ? 'No observation available'
            : e.name + ' ' + ['growth', 'inflation', 'policy rate'][i]}
        >
          {value === undefined ? '—' : fmt(value, 1)}
        </div>{/each}{/each}
  </div>
  <p class="regime-caption current-only">One global cycle.<br />Six different realities.</p>
  <p class="note">
    Growth and inflation: year over year. Policy: level. Shading groups readings; it is not a risk score.
  </p>
  <div class="regime-footer">
    <a class="text-link" href="/economies" style:color={dark ? '#d8bd8a' : 'var(--accent)'}
      >Read the macro board →</a
    >
    {#if explainId}<ExplainThis id={explainId} link />{/if}
  </div>
</div>
