<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    openExplanationId,
    explanationRequest,
    closeExplanation,
    EXPLAIN_EVENT,
    EXPLAIN_CLOSE_EVENT,
    explanationDepth,
    LocalExplanationProvider,
    plainTextForDepth,
    audienceForDepth,
  } from '../../services/explanations';
  import { fetchExplanation, AIRequestError, type AIExplanation } from '../../services/ai';
  import { renderMarkdown } from '../../services/markdown';
  import ExplanationDepthSelector from './ExplanationDepthSelector.svelte';
  import FinanceTerm from './FinanceTerm.svelte';
  import type { ExplanationDepth } from '../../types/explanations';

  let dialog: HTMLDialogElement;
  let opener: HTMLElement | null = null;

  let ai: AIExplanation | null = null;
  let phase: 'idle' | 'loading' | 'ready' | 'fallback' = 'idle';
  let errorCode = '';
  let loadedKey = '';
  let controller: AbortController | null = null;
  let copied = false;
  let copyTimer: ReturnType<typeof setTimeout> | undefined;

  onMount(() => {
    const pending = (
      window as unknown as {
        __OTRA_EXPLAIN__?: { id: string; request: typeof $explanationRequest };
      }
    ).__OTRA_EXPLAIN__;
    if (pending?.id) {
      explanationRequest.set(pending.request ?? null);
      openExplanationId.set(pending.id);
    }
    const open = (event: Event) => {
      const detail = (event as CustomEvent<{ id: string; request: typeof $explanationRequest }>).detail;
      if (!detail?.id) return;
      explanationRequest.set(detail.request ?? null);
      openExplanationId.set(detail.id);
    };
    const close = () => {
      explanationRequest.set(null);
      openExplanationId.set(null);
    };
    window.addEventListener(EXPLAIN_EVENT, open);
    window.addEventListener(EXPLAIN_CLOSE_EVENT, close);
    return () => {
      window.removeEventListener(EXPLAIN_EVENT, open);
      window.removeEventListener(EXPLAIN_CLOSE_EVENT, close);
    };
  });

  $: exp = $openExplanationId ? LocalExplanationProvider.get($openExplanationId) : undefined;
  $: key = exp && typeof window !== 'undefined' ? `${exp.id}|${$explanationDepth}` : '';
  $: if (key && key !== loadedKey) {
    loadedKey = key;
    if (exp) void load(exp, $explanationDepth, key);
  }
  $: audience =
    $explanationDepth === 'student'
      ? 'Student'
      : $explanationDepth === 'analyst'
        ? 'Professional'
        : 'Teacher';
  // A live answer is rendered as a short titled document, not one block of
  // prose. The labels match the answer's actual sections; nothing is invented.
  $: answerTitle = ($explanationRequest?.subject || exp?.section || '').trim();
  $: answerMarkdown =
    phase === 'ready' && ai
      ? [
          answerTitle ? `# ${answerTitle}` : '',
          ai.explanation.main,
          ai.explanation.whatThisShows ? '## What the data shows' : '',
          ai.explanation.whatThisShows,
          ai.explanation.whyItMatters ? '## Why it matters' : '',
          ai.explanation.whyItMatters,
          ai.explanation.whatToNotice ? '## What to watch' : '',
          ai.explanation.whatToNotice,
          ai.explanation.keyTakeaway ? '## Key takeaway' : '',
          ai.explanation.keyTakeaway,
          ai.explanation.caveats ? '## Caveats' : '',
          ai.explanation.caveats,
        ]
          .filter(Boolean)
          .join('\n\n')
      : '';
  $: copyText =
    phase === 'ready' && ai
      ? answerMarkdown
      : exp
        ? plainTextForDepth(exp, $explanationDepth)
        : '';
  $: snapshotDate =
    ai && ai.context.snapshot_generated_at
      ? formatDate(ai.context.snapshot_generated_at)
      : '';

  async function load(
    current: NonNullable<typeof exp>,
    depth: ExplanationDepth,
    myKey: string,
  ) {
    controller?.abort();
    const local = new AbortController();
    controller = local;
    ai = null;
    phase = 'loading';
    errorCode = '';
    try {
      const request = $explanationRequest;
      const result = await fetchExplanation(
        {
          id: current.id,
          route: pageRoute(current.route),
          section: current.section,
          audience: audienceForDepth(depth),
          subject: request?.subject,
          series: request?.series,
          details: request?.details,
        },
        local.signal,
      );
      if (local.signal.aborted || myKey !== loadedKey) return;
      ai = result;
      phase = 'ready';
    } catch (error) {
      if (local.signal.aborted || myKey !== loadedKey) return;
      errorCode = error instanceof AIRequestError ? error.code : 'ai_unreachable';
      phase = 'fallback';
    }
  }

  /**
   * The registry stores route patterns such as /history/[event]. The AI needs
   * the page actually being read so its server-side page record can resolve.
   */
  function pageRoute(fallback: string): string {
    if (typeof window === 'undefined') return fallback;
    return window.location.pathname.replace(/\/+$/, '') || '/';
  }

  function errorCopy(code: string): string {
    if (code === 'ai_disabled') return 'AI is switched off';
    if (code === 'ai_unavailable') return 'no AI provider answered';
    if (code === 'ai_timeout') return 'the AI service timed out';
    if (code === 'rate_limited') return 'the AI request limit was reached';
    if (code === 'snapshot_unavailable') return 'the published snapshot is unavailable';
    if (code === 'invalid_request') return 'the request was rejected';
    return 'the AI service is not reachable';
  }

  function formatDate(value: string): string {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  function retry() {
    if (!exp) return;
    const next = `${exp.id}|${$explanationDepth}`;
    loadedKey = next;
    void load(exp, $explanationDepth, next);
  }

  async function copy() {
    if (!copyText) return;
    try {
      await navigator.clipboard.writeText(copyText);
      copied = true;
      copyTimer = setTimeout(() => (copied = false), 2000);
    } catch {
      /* clipboard is optional */
    }
  }

  function reset() {
    controller?.abort();
    controller = null;
    ai = null;
    phase = 'idle';
    errorCode = '';
    loadedKey = '';
    copied = false;
    if (copyTimer) clearTimeout(copyTimer);
  }

  // Open/close the dialog as the store changes.
  $: syncDialog(exp);
  function syncDialog(current: typeof exp) {
    if (typeof window === 'undefined') return;
    if (current) {
      void tick().then(() => {
        if (current && dialog && !dialog.open) {
          opener = document.activeElement as HTMLElement;
          dialog.showModal();
        }
      });
    } else if (dialog?.open) {
      dialog.close();
      reset();
    }
  }

  function close() {
    closeExplanation();
    reset();
    opener?.focus();
  }
</script>

<dialog
  bind:this={dialog}
  class="explain-dialog"
  aria-label={exp ? `Explanation: ${exp.section}` : 'Explanation'}
  onclose={close}
>
  {#if exp}
    <div class="dialog-top">
      <span class="eyebrow">Explain this · {exp.section}</span>
      <button aria-label="Close explanation" onclick={close}>×</button>
    </div>

    <div class="dialog-controls">
      <ExplanationDepthSelector />
      <span class:ai-badge={phase === 'ready'} class="badge" role="status">
        {phase === 'loading' ? 'Consulting snapshot' : phase === 'ready' ? 'AI explanation' : 'Reference explanation'}
      </span>
    </div>

    <div class="explain-body" aria-busy={phase === 'loading'}>
      {#if phase === 'loading'}
        <div class="loading" role="status" aria-live="polite">
          <span class="pulse" aria-hidden="true"></span>
          <p>Reading the published snapshot and writing a {audience.toLowerCase()} explanation…</p>
        </div>
        <p class="note">If the AI service is offline, OTRA's reference explanation appears instead.</p>
      {:else if phase === 'ready' && ai}
        <div class="md-answer">{@html renderMarkdown(answerMarkdown)}</div>
      {:else}
        {#if phase === 'fallback'}
          <p class="fallback-note" role="status">
            Live explanation unavailable ({errorCopy(errorCode)}). Showing OTRA's reference
            explanation.
          </p>
        {/if}
        {#if exp}
          {#if $explanationDepth === 'simple'}
            <p class="lead">{exp.simple}</p>
          {:else if $explanationDepth === 'student'}
            <p class="lead">{exp.student}</p>
          {:else}
            <p class="lead">{exp.analyst}</p>
          {/if}
          {#if exp.whatShows}
            <h3>What the data shows</h3>
            <p>{exp.whatShows}</p>
          {/if}
          {#if exp.whyItMatters}
            <h3>Why it matters</h3>
            <p>{exp.whyItMatters}</p>
          {/if}
          {#if exp.whatToNotice}
            <h3>What to watch</h3>
            <p>{exp.whatToNotice}</p>
          {/if}
        {/if}
      {/if}

      {#if exp.glossaryTerms?.length}
        <h3>Key terms</h3>
        <p class="terms">
          {#each exp.glossaryTerms as t (t)}
            <FinanceTerm term={t} />
          {/each}
        </p>
      {/if}

      {#if phase === 'ready' && ai}
        <p class="note source">
          Grounded in the OTRA snapshot of {snapshotDate}. {ai.disclaimer}
        </p>
        {#if ai.context.sources.length}
          <ul class="source-list" aria-label="Sources used for this explanation">
            {#each ai.context.sources as source (source.id)}
              <li>
                {#if source.url}
                  <a href={source.url} target="_blank" rel="noopener noreferrer">{source.label}</a>
                {:else}
                  <span>{source.label}</span>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
      {:else if exp.sourceContext}
        <p class="note source">Source: {exp.sourceContext}</p>
      {/if}
    </div>

    <div class="explain-actions">
      <span class="note">{exp.section}</span>
      <div class="small-actions">
        <button class="text-button" onclick={copy}>{copied ? 'Copied' : 'Copy'}</button>
        {#if phase !== 'loading'}
          <button class="text-button" onclick={retry}>Retry</button>
        {/if}
      </div>
    </div>

    <div class="dialog-foot">
      Student · Teacher · Professional — depth is remembered for this session · Esc closes
    </div>
  {/if}
</dialog>

<style>
  .explain-dialog {
    width: min(620px, calc(100vw - 48px));
    max-height: min(88vh, 820px);
    overflow-y: auto;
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
  .dialog-controls {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }
  .badge {
    font-size: 0.6875rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--muted);
    border: 1px solid var(--line);
    border-radius: 999px;
    padding: 4px 10px;
  }
  .badge.ai-badge {
    color: var(--accent);
    border-color: var(--accent);
  }
  .explain-body {
    margin: 18px 0;
    font-size: 0.9375rem;
    line-height: 1.7;
  }
  .md-answer :global(h2) {
    font-family: var(--serif);
    font-size: 1.45rem;
    line-height: 1.25;
    letter-spacing: -0.015em;
    color: var(--ink);
    margin: 0 0 10px;
  }
  .explain-body h3,
  .md-answer :global(h3) {
    font-size: 0.75rem;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--accent);
    margin: 18px 0 6px;
    font-family: var(--sans);
    font-weight: 600;
  }
  .explain-body p,
  .md-answer :global(p) {
    margin: 0 0 12px;
  }
  .md-answer :global(p:first-child) {
    font-family: var(--serif);
    font-size: 1.0625rem;
    line-height: 1.65;
  }
  .md-answer :global(ul),
  .md-answer :global(ol) {
    margin: 0 0 12px;
    padding-left: 20px;
  }
  .md-answer :global(li) {
    margin: 0 0 4px;
  }
  .md-answer :global(table) {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.8125rem;
    margin: 8px 0 14px;
  }
  .md-answer :global(th),
  .md-answer :global(td) {
    text-align: left;
    padding: 6px 8px;
    border-bottom: 1px solid var(--line);
  }
  .md-answer :global(a) {
    color: var(--accent);
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .source-list {
    list-style: none;
    padding: 0;
    margin: 8px 0 0;
    display: flex;
    flex-wrap: wrap;
    gap: 6px 14px;
    font-size: 0.75rem;
  }
  .source-list a {
    color: var(--accent);
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .lead {
    font-family: var(--serif);
    font-size: 1.0625rem;
    line-height: 1.65;
  }
  .fallback-note {
    font-size: 0.8125rem;
    color: var(--muted);
    background: var(--warm, #f6f1e7);
    border: 1px solid var(--line);
    padding: 8px 10px;
    border-radius: 2px;
  }
  .loading {
    display: flex;
    align-items: flex-start;
    gap: 10px;
  }
  .loading p {
    margin: 0;
  }
  .pulse {
    width: 8px;
    height: 8px;
    margin-top: 8px;
    border-radius: 50%;
    background: var(--accent);
    animation: pulse 1.1s ease-in-out infinite;
    flex: none;
  }
  @keyframes pulse {
    0%,
    100% {
      opacity: 0.3;
      transform: scale(0.8);
    }
    50% {
      opacity: 1;
      transform: scale(1.1);
    }
  }
  .terms {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
  }
  .source {
    margin-top: 14px;
  }
  .explain-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    flex-wrap: wrap;
    border-top: 1px solid var(--line);
    padding-top: 14px;
  }
  .small-actions {
    display: flex;
    gap: 14px;
  }
  .text-button {
    font-size: 0.75rem;
    color: var(--accent);
    border-bottom: 1px solid var(--line);
    padding: 4px 0;
    min-height: 32px;
  }
  .dialog-foot {
    margin-top: 14px;
    font-size: 0.75rem;
    color: var(--muted);
  }
  @media (prefers-reduced-motion: reduce) {
    .pulse {
      animation: none;
    }
  }
  @media (max-width: 560px) {
    .explain-dialog {
      width: calc(100vw - 20px);
      padding: 18px;
    }
    .explain-actions {
      align-items: flex-start;
      flex-direction: column;
    }
  }
</style>
