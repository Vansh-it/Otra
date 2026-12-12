<script lang="ts">
  import { onMount } from 'svelte';
  import { snapshotMeta } from '../../data/snapshot-summary';
  let gated = false;
  function check() {
    gated = window.matchMedia('(max-width: 1023.5px)').matches;
    document.body.classList.toggle('otra-gated', gated);
  }
  onMount(() => {
    check();
    const mq = window.matchMedia('(max-width: 1023.5px)');
    const onChange = () => check();
    mq.addEventListener('change', onChange);
    return () => {
      mq.removeEventListener('change', onChange);
      document.body.classList.remove('otra-gated');
    };
  });
</script>

{#if gated}
  <div class="desktop-gate" role="dialog" aria-modal="true" aria-label="Desktop experience required">
    <div class="gate-card">
      <span class="eyebrow">OTRA · Global Economic Intelligence</span>
      <h1>Desktop experience required</h1>
      <p>
        OTRA is an analytical workstation designed for larger displays. Open OTRA on a desktop or laptop to
        explore global markets, economies, crises, history and quantitative tools.
      </p>
      <p class="note">
        {snapshotMeta.available
          ? `Published snapshot · ${snapshotMeta.asOf ?? snapshotMeta.generatedAt} · ${snapshotMeta.seriesCount} sourced series · Unmapped metrics illustrative`
          : 'Reference dataset · 30 Jun 2025 · Illustrative, not live'}
      </p>
    </div>
  </div>
{/if}

<style>
  .desktop-gate {
    position: fixed;
    inset: 0;
    z-index: 200;
    background: var(--paper);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 32px;
    text-align: center;
  }
  .gate-card {
    max-width: 560px;
  }
  .gate-card .eyebrow {
    color: var(--accent);
  }
  .gate-card h1 {
    margin: 18px 0 16px;
  }
</style>
