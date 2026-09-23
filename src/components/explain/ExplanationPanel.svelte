<script lang="ts">
  import { tick } from 'svelte';
  import {
    openExplanationId,
    closeExplanation,
    explanationDepth,
    LocalExplanationProvider,
    plainTextForDepth,
  } from '../../services/explanations';
  import { SpeechService } from '../../services/speech';
  import ExplanationDepthSelector from './ExplanationDepthSelector.svelte';
  import SpeechControls from './SpeechControls.svelte';
  import FinanceTerm from './FinanceTerm.svelte';
  let dialog: HTMLDialogElement;
  let opener: HTMLElement | null = null;
  $: exp = $openExplanationId ? LocalExplanationProvider.get($openExplanationId) : undefined;
  $: speechText = exp ? plainTextForDepth(exp, $explanationDepth) : '';
  // Open/close the dialog as the store changes; stop stale speech on transitions.
  // showModal is issued after tick(): the <dialog> node (and its bind:this) only
  // exists once the {#if exp} block has flushed. Running it inline races the DOM
  // patch and can silently skip the open.
  $: syncDialog(exp);
  function syncDialog(current: typeof exp) {
    if (typeof window === 'undefined') return;
    if (current) {
      SpeechService.stop();
      void tick().then(() => {
        if (current && dialog && !dialog.open) {
          opener = document.activeElement as HTMLElement;
          dialog.showModal();
        }
      });
    } else if (dialog?.open) {
      SpeechService.stop();
      dialog.close();
    }
  }
  function close() {
    SpeechService.stop();
    closeExplanation();
    opener?.focus();
  }
</script>

{#if exp}
  <dialog
    bind:this={dialog}
    class="explain-dialog"
    aria-label="Explanation: {exp.section}"
    onclose={close}
  >
    <div class="dialog-top">
      <span class="eyebrow">Explain this · {exp.section}</span>
      <button aria-label="Close explanation" onclick={close}>×</button>
    </div>
    <ExplanationDepthSelector />
    <div class="explain-body">
      {#if $explanationDepth === 'simple'}
        <p>{exp.simple}</p>
      {:else if $explanationDepth === 'student'}
        <p>{exp.student}</p>
      {:else}
        <p>{exp.analyst}</p>
      {/if}
      {#if exp.whatShows}
        <h3>What this shows</h3>
        <p>{exp.whatShows}</p>
      {/if}
      {#if exp.whyItMatters}
        <h3>Why it matters</h3>
        <p>{exp.whyItMatters}</p>
      {/if}
      {#if exp.whatToNotice}
        <h3>What to notice</h3>
        <p>{exp.whatToNotice}</p>
      {/if}
      {#if exp.glossaryTerms?.length}
        <h3>Key terms</h3>
        <p class="terms">
          {#each exp.glossaryTerms as t (t)}
            <FinanceTerm term={t} />
          {/each}
        </p>
      {/if}
      {#if exp.sourceContext}
        <p class="note">Source: {exp.sourceContext}</p>
      {/if}
    </div>
    <SpeechControls text={speechText} label={exp.section} />
    <div class="dialog-foot">Simple · Student · Analyst — depth is remembered for this session · Esc closes</div>
  </dialog>
{/if}

<style>
  .explain-dialog {
    width: min(560px, calc(100vw - 48px));
    background: var(--surface);
    color: var(--ink);
    border: 1px solid var(--line);
    border-radius: 3px;
    padding: 22px 24px;
  }
  .explain-dialog::backdrop {
    background: rgba(38, 51, 55, 0.32);
  }
  .dialog-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    margin-bottom: 14px;
  }
  .dialog-top .eyebrow {
    color: var(--accent);
  }
  .dialog-top > button {
    font-size: 1.5rem;
    line-height: 1;
    min-height: 40px;
    min-width: 40px;
  }
  .explain-body {
    margin: 16px 0;
    font-size: 0.9375rem;
    line-height: 1.7;
  }
  .explain-body h3 {
    font-size: 0.75rem;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--accent);
    margin: 18px 0 6px;
    font-family: var(--sans);
    font-weight: 600;
  }
  .explain-body p {
    margin: 0 0 12px;
  }
  .terms {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
  }
  .dialog-foot {
    margin-top: 14px;
    font-size: 0.75rem;
    color: var(--muted);
  }
</style>
