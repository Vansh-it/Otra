<script lang="ts">
  import { openExplanationId } from '../../services/explanations';
  import { SpeechService } from '../../services/speech';
  export let id: string = '';
  export let compact: boolean = false;
  export let link: boolean = false;
  $: expanded = $openExplanationId === id;
  function open() {
    // Stop any playing utterance before switching explanations.
    SpeechService.stop();
    openExplanationId.set(expanded ? null : id);
  }
</script>

<button
  class="explain-trigger"
  class:compact
  class:link
  aria-haspopup="dialog"
  aria-expanded={expanded}
  aria-label="Explain this section"
  onclick={open}
>
  Explain this <span aria-hidden="true">✦</span>
</button>

<style>
  .explain-trigger {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 0.75rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    color: var(--accent);
    border-bottom: 1px solid var(--line);
    padding: 6px 2px;
    min-height: 32px;
    white-space: nowrap;
  }
  .explain-trigger:hover {
    border-color: var(--accent);
  }
  .explain-trigger[aria-expanded='true'] {
    color: var(--ink);
    border-color: var(--accent);
  }
  .explain-trigger > span {
    font-size: 0.8125rem;
  }
  .compact {
    font-size: 0.6875rem;
    padding: 4px 2px;
    min-height: 28px;
  }
  /* Text-link variant: same geometry + underline as .text-link, standard burgundy color. */
  .link {
    display: inline;
    min-height: 0;
    gap: 0;
    padding: 0 0 3px;
    line-height: 1;
    letter-spacing: normal;
    white-space: nowrap;
    border-bottom: 1px solid var(--line);
    color: var(--accent);
  }
  .link > span {
    font-size: 0.75rem;
    line-height: 1;
  }
  .explain-trigger.link[aria-expanded='true'] {
    border-bottom-color: var(--accent);
  }
</style>
