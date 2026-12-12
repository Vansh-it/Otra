<script lang="ts">
  import { onMount } from 'svelte';
  import { openExplanation, EXPLAIN_CLOSE_EVENT } from '../../services/explanations';
  export let id: string = '';
  export let compact: boolean = false;
  export let link: boolean = false;
  /** Human-readable name of the chart, metric or event currently on screen. */
  export let subject: string = '';
  /** Canonical OTRA series IDs only; values are resolved by the AI runtime. */
  export let series: string[] = [];
  /** Short labels such as region, selected range or observation window. */
  export let details: Record<string, string> = {};
  let expanded = false;

  onMount(() => {
    const close = () => (expanded = false);
    window.addEventListener(EXPLAIN_CLOSE_EVENT, close);
    return () => window.removeEventListener(EXPLAIN_CLOSE_EVENT, close);
  });

  function open(event: MouseEvent) {
    let label = subject.trim();
    if (!label) {
      const target = event.currentTarget as Element;
      const region = target.closest('section') || target.closest('div');
      const heading = region?.querySelector('h2, h3')?.textContent?.trim();
      label = heading || document.title.replace(/\s*[—–-]\s*OTRA\s*$/, '').trim();
    }
    expanded = true;
    openExplanation(id, {
      subject: label,
      series,
      details: { view: document.title, ...details },
    });
  }
</script>

<button
  class="explain-trigger"
  class:compact
  class:link
  aria-haspopup="dialog"
  aria-expanded={expanded}
  aria-label={subject ? `Explain ${subject}` : 'Explain this section'}
  onclick={(event) => open(event)}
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
