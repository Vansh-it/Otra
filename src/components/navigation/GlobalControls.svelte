<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { context, contextLink } from '../../services/context';
  import { openExplanation } from '../../services/explanations';
  import { readContext, AS_OF, dateLabel } from '../../calculations';
  export let searchIndex: { name: string; group: string; href: string; meta: string; knownAt?: string }[] =
    [];
  let searchDialog: HTMLDialogElement;
  let timeDialog: HTMLDialogElement;
  let helpDialog: HTMLDialogElement;
  let q = '';
  let selected = 0;
  let date = AS_OF;
  let mode = 'later';
  let searchInput: HTMLInputElement;
  let openButton: HTMLElement | null = null;
  $: results = searchIndex
    .filter((x) => $context.mode !== 'then' || !x.knownAt || x.knownAt <= $context.date)
    .filter((x) => (x.name + ' ' + x.group + ' ' + x.meta).toLowerCase().includes(q.toLowerCase()))
    .slice(0, 12);
  function close() {
    searchDialog?.close();
    timeDialog?.close();
    helpDialog?.close();
    openButton?.focus();
  }
  function openHelp() {
    openButton = document.activeElement as HTMLElement;
    helpDialog.showModal();
  }
  async function openSearch() {
    openButton = document.activeElement as HTMLElement;
    searchDialog.showModal();
    await tick();
    searchInput.focus();
  }
  function openTime() {
    openButton = document.activeElement as HTMLElement;
    timeDialog.showModal();
  }
  function apply() {
    const url = new URL(location.href);
    url.searchParams.set('t', date);
    url.searchParams.set('mode', mode);
    location.assign(url.pathname + url.search);
  }
  function reset() {
    const url = new URL(location.href);
    url.searchParams.delete('t');
    url.searchParams.delete('mode');
    location.assign(url.pathname + url.search);
  }
  onMount(() => {
    const ctx = readContext(location.search);
    context.set(ctx);
    date = ctx.date;
    mode = ctx.mode;
    document.documentElement.dataset.mode = ctx.mode;
    document.documentElement.dataset.historical = String(ctx.active);
    const isEditing = () => {
      const el = document.activeElement;
      const tag = (el?.tagName || '').toLowerCase();
      return ['input', 'textarea', 'select'].includes(tag) || (el as HTMLElement)?.isContentEditable;
    };
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
        e.preventDefault();
        void openSearch();
      }
      if (e.key === '?' && !isEditing()) {
        e.preventDefault();
        openHelp();
      }
      if (e.key === 'Escape') {
        close();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });
</script>

<div class="global-controls">
  <button class="search-trigger" aria-label="Search OTRA" onclick={openSearch}
    ><svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="1.6"
      aria-hidden="true"><circle cx="10" cy="10" r="6.5" /><path d="m15 15 5 5" /></svg
    ><span>Search</span><kbd>⌘ K</kbd></button
  ><button class="time-trigger" onclick={openTime}
    ><span aria-hidden="true">◷</span> Time Machine {#if $context.active}<span class="time-on">ON</span
      >{/if}</button
  ><button class="help-trigger" aria-label="Keyboard shortcuts" onclick={openHelp}
    ><svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="1.6"
      aria-hidden="true"><circle cx="10" cy="10" r="6.5" /><path d="m13 7 5 5-5 5" /></svg
    ><span>Shortcuts</span><kbd>?</kbd></button
  >
</div>
{#if $context.active}<div class="time-banner" role="status">
    <strong>{dateLabel($context.date)}</strong> · {$context.mode === 'then'
      ? 'Visible Then'
      : 'Known Later · hindsight enabled'}<span>Illustrative snapshot · no release vintages</span><button
      onclick={reset}>Return to reference date ×</button
    >
  </div>{/if}
<dialog bind:this={searchDialog} class="command-dialog" onclose={() => openButton?.focus()}>
  <div class="dialog-top">
    <span class="eyebrow">Search the observatory</span><button aria-label="Close search" onclick={close}
      >×</button
    >
  </div>
  <input
    bind:this={searchInput}
    bind:value={q}
    placeholder="A market, economy, event or question…"
    aria-label="Search query"
    oninput={() => (selected = 0)}
    onkeydown={(e) => {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        selected = Math.min(selected + 1, results.length - 1);
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        selected = Math.max(0, selected - 1);
      }
      if (e.key === 'Enter' && results[selected]) location.href = contextLink(results[selected].href);
    }}
  />
  <div class="search-results">
    {#each results as item, i (item.href)}<a href={item.href} class:selected={i === selected}
        ><span><small>{item.group}</small><strong>{item.name}</strong></span><span class="muted"
          >{item.meta} ↗</span
        ></a
      >{:else}<p class="empty-state">
        No match for “{q}”. Try an economy, market ticker or historical event.
      </p>{/each}
  </div>
  <div class="dialog-foot">↑ ↓ Navigate · Enter Open · Esc Close</div>
</dialog>
<dialog bind:this={timeDialog} class="time-dialog" onclose={() => openButton?.focus()}>
  <div class="dialog-top">
    <span class="eyebrow">Time Machine</span><button aria-label="Close Time Machine" onclick={close}>×</button
    >
  </div>
  <h2>A different point in time.</h2>
  <p>Carry a date and an information perspective across OTRA.</p>
  <div class="time-explain">
    <button
      class="explain-trigger"
      aria-haspopup="dialog"
      onclick={() => openExplanation('timemachine.modes')}
    >Explain this ✦</button>
  </div>
  <form
    onsubmit={(e) => {
      e.preventDefault();
      apply();
    }}
  >
    <label>Date<input type="date" bind:value={date} min="1929-01-01" max={AS_OF} required /></label><label
      >Information perspective<select bind:value={mode}
        ><option value="then">Visible Then — filter future observations</option><option value="later"
          >Known Later — include retrospective context</option
        ></select
      ></label
    >
    <p class="note">
      Reference series begin in 2015. Earlier dates retain the event archive but have no market observations.
      Historical release vintages are not included; Visible Then filters dates, and hides retrospective prose.
    </p>
    <button class="button primary" type="submit">Set time context →</button><button
      class="button"
      type="button"
      onclick={reset}>Reset</button
    >
  </form>
</dialog>
<dialog bind:this={helpDialog} class="help-dialog" onclose={() => openButton?.focus()}>
  <div class="dialog-top">
    <span class="eyebrow">Keyboard shortcuts</span><button aria-label="Close shortcuts" onclick={close}
      >×</button
    >
  </div>
  <h2>Shortcuts</h2>
  <p>Get around OTRA without your cursor.</p>
  <dl class="shortcuts-list">
    <div class="shortcut"><dt><kbd>⌘ K</kbd> / <kbd>Ctrl K</kbd></dt><dd>Search the observatory</dd></div>
    <div class="shortcut"><dt><kbd>◷</kbd></dt><dd>Time Machine — travel to a date</dd></div>
    <div class="shortcut"><dt><kbd>?</kbd></dt><dd>Open this shortcuts help</dd></div>
    <div class="shortcut"><dt><kbd>Esc</kbd></dt><dd>Close any open dialog</dd></div>
    <div class="shortcut"><dt>↑ ↓</dt><dd>Navigate search results</dd></div>
    <div class="shortcut"><dt>Enter</dt><dd>Open the selected result</dd></div>
  </dl>
  <div class="dialog-foot"><kbd>?</kbd> toggles this help · <kbd>Esc</kbd> closes dialogs</div>
</dialog>
