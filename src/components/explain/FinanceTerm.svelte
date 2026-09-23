<script lang="ts">
  import { glossaryFor } from '../../data/glossary';
  export let term: string = '';
  export let label: string = '';
  $: entry = glossaryFor(term);
  $: text = label || entry?.term || term;
  let open = false;
</script>

{#if entry}
  <span class="gloss-wrap">
    <button
      class="gloss"
      aria-expanded={open}
      aria-label="Definition of {entry.term}"
      onclick={() => (open = !open)}
    >
      {text}
    </button>
    {#if open}
      <span class="gloss-pop" role="definition">
        <strong>{entry.term}.</strong>
        {entry.short}
      </span>
    {/if}
  </span>
{:else}
  <span>{text}</span>
{/if}

<style>
  .gloss-wrap {
    position: relative;
    display: inline;
  }
  .gloss {
    color: var(--accent);
    border-bottom: 1px dotted var(--accent);
    padding: 0 1px;
    min-height: 0;
    font: inherit;
  }
  .gloss-pop {
    position: absolute;
    z-index: 40;
    left: 0;
    top: calc(100% + 8px);
    width: min(300px, 70vw);
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 3px;
    padding: 12px 14px;
    font-size: 0.8125rem;
    line-height: 1.6;
    color: var(--ink);
    box-shadow: 0 12px 32px rgba(38, 51, 55, 0.14);
  }
</style>
