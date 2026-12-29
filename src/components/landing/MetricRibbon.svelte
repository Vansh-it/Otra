<script lang="ts">
  import { onMount } from 'svelte';

  export let metrics: { value: number; label: string; note?: string }[] = [];
  export let asOf = '';
  export let generatedAt = '';

  let root: HTMLDivElement;
  let shown = metrics.map((m) => m.value);
  let started = false;

  function format(n: number) {
    return new Intl.NumberFormat('en-US').format(Math.round(n));
  }

  onMount(() => {
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) return;
    shown = metrics.map(() => 0);
    let raf = 0;
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries[0]?.isIntersecting || started) return;
        started = true;
        const t0 = performance.now();
        const duration = 1300;
        const tick = (now: number) => {
          const p = Math.min(1, (now - t0) / duration);
          const eased = 1 - Math.pow(1 - p, 3);
          shown = metrics.map((m) => Math.round(m.value * eased));
          if (p < 1) raf = requestAnimationFrame(tick);
        };
        raf = requestAnimationFrame(tick);
        io.disconnect();
      },
      { threshold: 0.35 },
    );
    io.observe(root);
    return () => {
      io.disconnect();
      cancelAnimationFrame(raf);
    };
  });
</script>

<div class="metric-ribbon" bind:this={root} aria-label="OTRA platform facts">
  <div class="metric-grid">
    {#each metrics as m, i (m.label)}
      <div class="metric">
        <span class="metric-value">{format(shown[i] ?? m.value)}</span>
        <span class="metric-label">{m.label}</span>
        {#if m.note}<span class="metric-note">{m.note}</span>{/if}
      </div>
    {/each}
  </div>
  {#if asOf}
    <p class="metric-asof">
      Published snapshot · data through {asOf}{generatedAt ? ` · generated ${generatedAt}` : ''} ·
      source frequencies preserved
    </p>
  {/if}
</div>

<style>
  .metric-ribbon {
    background: #f4f1e9;
    color: #263337;
    border-bottom: 1px solid #d5d3c9;
  }
  .metric-grid {
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    max-width: 1320px;
    margin: 0 auto;
    padding: 0 32px;
  }
  .metric {
    padding: 34px 18px 30px;
    border-left: 1px solid #d5d3c9;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .metric:first-child {
    border-left: 0;
    padding-left: 0;
  }
  .metric-value {
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: clamp(2rem, 2.5vw, 2.9rem);
    font-weight: 450;
    line-height: 1;
    letter-spacing: -0.03em;
    font-variant-numeric: tabular-nums;
  }
  .metric-label {
    font-size: 0.75rem;
    line-height: 1.35;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: #263337;
  }
  .metric-note {
    font-size: 0.6875rem;
    line-height: 1.4;
    color: #6c726e;
  }
  .metric-asof {
    max-width: 1320px;
    margin: 0 auto;
    padding: 0 32px 18px;
    font-size: 0.6875rem;
    color: #6c726e;
    letter-spacing: 0.01em;
  }
  @media (max-width: 1100px) {
    .metric-grid {
      grid-template-columns: repeat(4, minmax(0, 1fr));
    }
    .metric:nth-child(4) {
      border-left: 0;
      padding-left: 0;
    }
    .metric {
      border-top: 1px solid #d5d3c9;
    }
    .metric:nth-child(-n + 4) {
      border-top: 0;
    }
  }
  @media (max-width: 720px) {
    .metric-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      padding: 0 18px;
    }
    .metric {
      padding: 22px 14px 20px;
      border-top: 1px solid #d5d3c9;
    }
    .metric:nth-child(odd) {
      border-left: 0;
      padding-left: 0;
    }
    .metric:nth-child(even) {
      border-left: 1px solid #d5d3c9;
    }
    .metric:nth-child(-n + 2) {
      border-top: 0;
    }
    .metric-asof {
      padding: 0 18px 14px;
    }
  }
</style>
