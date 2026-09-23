<script lang="ts">
  import { onMount } from 'svelte';
  import type { Crisis } from '../../types';
  import Chart from '../charts/Chart.svelte';
  import { nextFrame, dateLabel, fmt } from '../../calculations';
  import { context } from '../../services/context';
  export let event: Crisis;
  let index = 0;
  let playing = false;
  let speed = 1;
  let layer = 'all';
  let timer: ReturnType<typeof setInterval> | undefined;
  let mounted = false;
  $: frames = event.frames.filter((f) => $context.mode === 'later' || f.date <= $context.date);
  $: frame = frames[Math.min(index, frames.length - 1)];
  $: if (index >= frames.length) index = Math.max(0, frames.length - 1);
  function step(direction = 1) {
    playing = false;
    index = nextFrame(index, frames.length, direction);
  }
  function schedule(rate: number) {
    clearInterval(timer);
    timer = setInterval(() => {
      if (playing) {
        if (index >= frames.length - 1) playing = false;
        else index = nextFrame(index, frames.length);
      }
    }, 1600 / rate);
  }
  onMount(() => {
    mounted = true;
    return () => clearInterval(timer);
  });
  $: if (mounted) schedule(speed);
  $: series = [
    {
      name: 'Reconstructed market path',
      data: frames.slice(0, index + 1).map((f) => [Date.parse(f.date), f.value]),
      color: '#cfab74',
    },
  ];
</script>

{#if frame}<div class="replay-layout">
    <section class="dark-panel replay-chart">
      <div class="section-head">
        <div>
          <span class="eyebrow">Historical reconstruction / Frame {index + 1} of {frames.length}</span>
          <h2 style="margin-top:15px">{dateLabel(frame.date)}</h2>
        </div>
        <span class="tag">{playing ? 'Playing' : 'Paused'}</span>
      </div>
      <Chart
        retrospective
        {series}
        dark
        height={345}
        unit="index, start = 100"
        marker={Date.parse(frame.date)}
        summary="The visible market path develops as the replay advances. Values are an illustrative reconstruction, not actual historical prices."
      /><label class="scrubber"
        >Historical position<input
          type="range"
          min="0"
          max={frames.length - 1}
          step="1"
          bind:value={index}
          oninput={() => (playing = false)}
        /></label
      >
      <div class="play-controls">
        <button
          class="button"
          aria-label="Restart replay"
          onclick={() => {
            playing = false;
            index = 0;
          }}>↺</button
        ><button class="button" aria-label="Previous frame" onclick={() => step(-1)} disabled={index === 0}
          >←</button
        ><button
          class="button light"
          onclick={() => {
            if (index === frames.length - 1) index = 0;
            playing = !playing;
          }}>{playing ? 'Pause' : 'Play'} {playing ? 'Ⅱ' : '▶'}</button
        ><button
          class="button"
          aria-label="Next frame"
          onclick={() => step(1)}
          disabled={index === frames.length - 1}>→</button
        ><label class="inline-label"
          >Speed<select bind:value={speed}
            ><option value={0.5}>0.5×</option><option value={1}>1×</option><option value={2}>2×</option
            ><option value={4}>4×</option></select
          ></label
        >
      </div>
    </section>
    <aside class="replay-inspector" aria-live="polite">
      <label
        >Focus layer<select bind:value={layer}
          ><option value="all">All channels</option><option value="markets">Markets</option><option
            value="macro">Macro</option
          ><option value="policy">Policy</option><option value="geography">Geography</option></select
        ></label
      ><span class="eyebrow accent" style="display:block;margin-top:28px">The unfolding event</span>
      <h2 style="margin-top:14px">{frame.headline}</h2>
      {#if layer === 'all' || layer === 'markets'}<div class="replay-reading">
          <span>Market path</span><strong>{fmt(frame.value, 1)} <small>index</small></strong>
        </div>{/if}{#if layer === 'all' || layer === 'macro'}<div class="replay-reading">
          <span>Growth / Policy rate</span><strong>{frame.growth}% / {frame.rate}%</strong>
        </div>{/if}{#if layer === 'all' || layer === 'policy'}<h4>Policy context</h4>
        <p>{frame.policy}</p>{/if}{#if layer === 'all' || layer === 'geography'}<h4>
          Geographic transmission
        </h4>
        <p>{frame.region}</p>{/if}
      <p class="note">
        All numeric frame readings are illustrative, frozen reconstructions. They are synchronized for
        analytical exploration, not documentary price history.
      </p>
    </aside>
  </div>
  <div class="replay-events">
    {#each frames as f, i (f.date)}<button
        class:chosen={i === index}
        onclick={() => {
          index = i;
          playing = false;
        }}><span>{dateLabel(f.date)}</span><strong>{f.headline}</strong></button
      >{/each}
  </div>{:else}<p class="empty-state">
    This crisis begins after the selected date. Change Time Machine to a later date or Known Later to inspect
    its reconstruction.
  </p>{/if}

<style>
  .replay-layout {
    display: grid;
    grid-template-columns: minmax(0, 2fr) minmax(270px, 1fr);
    gap: 30px;
    padding: 28px 0;
  }
  .replay-chart {
    min-width: 0;
  }
  .replay-inspector h4 {
    font-size: 0.8125rem;
    margin: 24px 0 8px;
  }
  .replay-inspector p {
    font-size: 0.875rem;
  }
  .play-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .scrubber {
    font-size: 0.6875rem;
    color: var(--muted);
    margin-bottom: 15px;
  }
  .scrubber input {
    padding: 0;
    accent-color: #cfab74;
    width: 100%;
    background: transparent;
  }
  .replay-reading {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 15px;
    border-block: 1px solid var(--line);
    padding: 20px 0;
    font-size: 0.75rem;
    margin: 20px 0;
  }
  .replay-reading strong {
    font-size: 1.35rem;
    font-weight: 500;
  }
  .replay-reading small {
    font-size: 0.6875rem;
  }
  .replay-events {
    display: flex;
    overflow: auto;
    gap: 0;
    border-block: 1px solid var(--line);
  }
  .replay-events button {
    min-width: 150px;
    flex: 1;
    text-align: left;
    padding: 20px 15px;
    border-right: 1px solid var(--line);
  }
  .replay-events span {
    display: block;
    font-size: 0.6875rem;
    color: var(--muted);
    margin-bottom: 10px;
  }
  .replay-events strong {
    font-size: 0.8125rem;
    font-weight: 500;
  }
  .replay-events button.chosen {
    background: #e9e2d4;
    border-top: 3px solid var(--accent);
  }
  @media (max-width: 800px) {
    .replay-layout {
      grid-template-columns: 1fr;
    }
    .dark-panel {
      padding: 20px 14px;
    }
    .play-controls .inline-label {
      flex: 1;
      justify-content: flex-end;
    }
  }
</style>
