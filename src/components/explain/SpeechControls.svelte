<script lang="ts">
  import { onMount, onDestroy } from 'svelte';
  import { SpeechService } from '../../services/speech';
  export let text: string = '';
  export let label: string = 'explanation';
  let state: 'idle' | 'speaking' | 'paused' = 'idle';
  let supported = false;
  onMount(() => {
    supported = typeof window !== 'undefined' && 'speechSynthesis' in window;
  });
  // If the text (depth) changes mid-playback, stop the stale utterance.
  // Keyed on lastText, not on state: the previous `$: if (text)` form re-ran when
  // listen() flipped state to 'speaking' and immediately killed the utterance.
  let lastText = '';
  $: if (text !== lastText) {
    lastText = text;
    if (state !== 'idle') {
      SpeechService.stop();
      state = 'idle';
    }
  }
  function listen() {
    if (!text) return;
    // Natural end (or a synthesis error) returns the controls to idle.
    SpeechService.speak(text, () => (state = 'idle'));
    state = 'speaking';
  }
  function pause() {
    SpeechService.pause();
    state = 'paused';
  }
  function resume() {
    SpeechService.resume();
    state = 'speaking';
  }
  function stop() {
    SpeechService.stop();
    state = 'idle';
  }
  onDestroy(() => SpeechService.stop());
</script>

{#if supported}
  <div class="speech-controls" role="group" aria-label="Speech controls for {label}">
    {#if state === 'idle'}
      <button class="button primary" onclick={listen} aria-label="Listen to {label}">🔊 Listen</button>
    {:else if state === 'speaking'}
      <button class="button" onclick={pause} aria-label="Pause {label}">⏸ Pause</button>
      <button class="button" onclick={stop} aria-label="Stop {label}">■ Stop</button>
    {:else}
      <button class="button primary" onclick={resume} aria-label="Resume {label}">▶ Resume</button>
      <button class="button" onclick={stop} aria-label="Stop {label}">■ Stop</button>
    {/if}
  </div>
{:else}
  <p class="note">Speech is not available in this browser.</p>
{/if}

<style>
  .speech-controls {
    display: flex;
    gap: 10px;
    align-items: center;
    flex-wrap: wrap;
  }
</style>
