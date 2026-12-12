<script lang="ts">
  import { onMount, onDestroy, tick } from 'svelte';
  import {
    fetchAIStatus,
    streamChat,
    trimHistory,
    type AIStatus,
    type ChatTurn,
    type ResearchChart,
    type ResearchDone,
    type ResearchSource,
  } from '../../services/ai';
  import { renderMarkdown } from '../../services/markdown';
  import Chart from '../charts/Chart.svelte';

  type Msg = ChatTurn & {
    sources?: ResearchSource[];
    chart?: ResearchChart | null;
    research?: ResearchDone;
  };

  let turns: Msg[] = [];
  let draft = '';
  let partial = '';
  let streaming = false;
  let controller: AbortController | null = null;
  let error = '';
  let notice = '';
  let phase = '';
  let pendingSources: ResearchSource[] = [];
  let pendingChart: ResearchChart | null = null;
  let pendingResearch: ResearchDone | null = null;
  let connection: 'checking' | 'online' | 'offline' | 'disabled' | 'unavailable' = 'checking';
  let copiedIndex = -1;
  let log: HTMLDivElement;
  let scrollQueued = false;
  let suggestions: string[] = [];
  let timer: ReturnType<typeof setInterval> | undefined;

  onMount(() => {
    // Built after hydration so the server and client render the same empty state.
    suggestions = buildSuggestions();
    void checkConnection();
    // The backend can start (or restart) after the page loaded. Keep checking
    // while it looks unavailable so the workbench recovers without a reload.
    timer = setInterval(() => {
      if (connection === 'offline' || connection === 'unavailable') void checkConnection();
    }, 15000);
  });
  onDestroy(() => {
    controller?.abort();
    if (timer) clearInterval(timer);
  });

  async function checkConnection() {
    if (connection !== 'online') connection = 'checking';
    const status = await fetchAIStatus();
    if (!status) {
      connection = 'offline';
    } else if (!status.enabled || status.kill_switch) {
      connection = 'disabled';
    } else if (status.chat_ready === false || configuredProviders(status) === 0) {
      // The service is up but it cannot answer: no routed provider, every
      // provider cooling down, or an unreadable snapshot. Never call that online.
      connection = 'unavailable';
    } else {
      connection = 'online';
    }
  }

  function configuredProviders(status: AIStatus): number {
    if (typeof status.providers_configured === 'number') return status.providers_configured;
    return Object.values(status.providers ?? {}).filter((p) => p.configured).length;
  }

  function buildSuggestions(): string[] {
    if (typeof window === 'undefined') return [];
    const path = window.location.pathname;
    if (path.startsWith('/economies/'))
      return [
        'What does the latest reading on this page show?',
        'Which parts of this economy look most stretched?',
        'What would change this picture?',
      ];
    if (path.startsWith('/markets/'))
      return [
        'How has this market behaved in the published data?',
        'What macro forces connect to it?',
        'What are the data limitations here?',
      ];
    if (path.startsWith('/signals/'))
      return [
        'Is this signal active, and on what evidence?',
        'What would make this signal flip?',
        'How reliable is this signal?',
      ];
    return [
      'What does OTRA publish, and what does it not?',
      'How should I read the signals on this site?',
      'Where is the evidence for the latest readings?',
    ];
  }

  function queueScroll() {
    if (scrollQueued) return;
    scrollQueued = true;
    void tick().then(() => {
      scrollQueued = false;
      if (log) log.scrollTop = log.scrollHeight;
    });
  }

  async function ask(question?: string) {
    const text = (question ?? draft).trim();
    if (!text || streaming) return;
    if (connection !== 'online') {
      error =
        connection === 'offline'
          ? 'The AI service is not reachable. Start it, then choose Check again.'
          : connection === 'unavailable'
            ? 'The AI service is running but no provider credential is configured, so questions cannot be answered yet.'
            : 'AI features are switched off for this deployment.';
      return;
    }

    draft = '';
    error = '';
    notice = '';
    phase = 'Reading the question…';
    partial = '';
    pendingSources = [];
    pendingChart = null;
    pendingResearch = null;
    turns = [...turns, { role: 'user', content: text }];
    streaming = true;
    queueScroll();

    // Keep the request inside the server's input budget; older turns drop out.
    const history = trimHistory(turns);
    controller = new AbortController();
    try {
      await streamChat(
        {
          messages: history,
          route: typeof window === 'undefined' ? '/' : window.location.pathname,
        },
        {
          onMeta: (meta) => {
            notice = meta.fallback ? 'Primary model unavailable — using a verified backup.' : '';
            queueScroll();
          },
          onPhase: (next) => {
            phase = next.label || next.phase;
            queueScroll();
          },
          onDelta: (chunk) => {
            partial += chunk;
            phase = '';
            queueScroll();
          },
          onReset: () => {
            partial = '';
            notice = 'Switching to a backup model…';
          },
          onSources: (sources) => {
            pendingSources = sources;
            queueScroll();
          },
          onChart: (chart) => {
            pendingChart = chart;
            queueScroll();
          },
          onResearchDone: (meta) => {
            pendingResearch = meta;
          },
          onDone: () => {
            notice = '';
            phase = '';
          },
          onError: (code, message) => {
            error = message;
            phase = '';
            // A lost backend is a connection state, not a one-off answer.
            if (code === 'ai_unreachable') connection = 'offline';
          },
        },
        controller.signal,
      );
    } finally {
      if (partial.trim()) {
        turns = [
          ...turns,
          {
            role: 'assistant',
            content: partial.trim(),
            sources: pendingSources,
            chart: pendingChart,
            research: pendingResearch ?? undefined,
          },
        ];
      }
      partial = '';
      phase = '';
      streaming = false;
      controller = null;
      notice = '';
      queueScroll();
    }
  }

  function stop() {
    controller?.abort();
    notice = '';
  }

  function regenerate() {
    if (streaming) return;
    const index = [...turns].map((t) => t.role).lastIndexOf('user');
    if (index < 0) return;
    const question = turns[index].content;
    turns = turns.slice(0, index);
    void ask(question);
  }

  function clear() {
    controller?.abort();
    turns = [];
    partial = '';
    error = '';
    notice = '';
    phase = '';
    pendingSources = [];
    pendingChart = null;
    pendingResearch = null;
    streaming = false;
  }

  function canSend() {
    return draft.trim().length > 0 && !streaming && connection === 'online';
  }

  async function copyTurn(index: number) {
    try {
      await navigator.clipboard.writeText(turns[index].content);
      copiedIndex = index;
      setTimeout(() => (copiedIndex = -1), 1600);
    } catch {
      /* clipboard is optional */
    }
  }

  function onKeydown(event: KeyboardEvent) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void ask();
    }
  }

  /** Research status, stated exactly as the backend reported it. */
  function researchStatus(research: ResearchDone): string {
    if (research.internalError) {
      return 'OTRA\'s internal index was unavailable for this question, so no OTRA source is cited.';
    }
    if (research.externalStatus === 'failed' || research.externalError) {
      return research.externalUsed
        ? 'OTRA evidence plus the external sources that were retrieved. Some external providers failed.'
        : 'External research was attempted but failed, so this answer uses OTRA evidence only.';
    }
    if (!research.externalAttempted) {
      return 'Answered from OTRA\'s record; no external search was performed for this question.';
    }
    if (!research.externalUsed) {
      return 'External research returned no usable evidence; this answer uses OTRA evidence only.';
    }
    return 'OTRA evidence combined with external sources retrieved and read for this question.';
  }

  function providerLine(research: ResearchDone): string {
    const providers = research.providers ?? [];
    if (!providers.length) return '';
    const ok = providers.filter((provider) => provider.ok).length;
    const pending = providers.filter((provider) => !provider.ok && provider.pending).length;
    const failed = providers.length - ok - pending;
    const parts = [`${ok} provider${ok === 1 ? '' : 's'} responded`];
    if (pending) parts.push(`${pending} still running`);
    if (failed) parts.push(`${failed} failed`);
    return parts.join(' · ');
  }

  function freshnessLabel(source: ResearchSource): string {
    const status = source.freshness?.status;
    if (status === 'historical') return 'historical record';
    if (status === 'current') return 'current';
    if (status === 'reference') return 'reference';
    return '';
  }
</script>

<section class="research-chat" aria-labelledby="research-chat-title">
  <header class="chat-head">
    <div>
      <span class="eyebrow">Ask OTRA / Internal record + verified external sources</span>
      <h2 id="research-chat-title">Ask about the evidence.</h2>
      <p class="chat-deck">
        The assistant searches OTRA's published record first. When the question needs the latest
        development, it retrieves permitted central-bank, statistical and newsroom sources, then checks
        every figure and citation against that evidence before an answer is shown.
      </p>
    </div>
    <div class="chat-status">
      {#if connection === 'online'}
        <span class="status-dot online" aria-hidden="true"></span><span>AI service online</span>
      {:else if connection === 'checking'}
        <span class="status-dot" aria-hidden="true"></span><span>Connecting…</span>
      {:else if connection === 'disabled'}
        <span class="status-dot offline" aria-hidden="true"></span><span>AI is switched off</span>
      {:else if connection === 'unavailable'}
        <span class="status-dot offline" aria-hidden="true"></span><span
          >AI running · no provider ready</span
        >
        <button class="text-button" onclick={checkConnection}>Check again</button>
      {:else}
        <span class="status-dot offline" aria-hidden="true"></span><span>AI service offline</span>
        <button class="text-button" onclick={checkConnection}>Check again</button>
      {/if}
    </div>
  </header>

  {#if connection === 'offline'}
    <p class="notice" role="status">
      The local AI service is not reachable, so questions cannot be answered. The research workbench
      below still works without it.
    </p>
  {:else if connection === 'disabled'}
    <p class="notice" role="status">AI features are disabled for this deployment.</p>
  {:else if connection === 'unavailable'}
    <p class="notice" role="status">
      The AI service is running but is not ready to answer: no routed provider credential is
      configured, or every provider is cooling down after an error. Retrying happens automatically.
      The research workbench below still works.
    </p>
  {/if}

  <div class="chat-log" bind:this={log} aria-label="Conversation">
    {#if turns.length === 0 && !streaming}
      <div class="empty">
        <p>Start with the current page, or one of these:</p>
        <div class="suggestions">
          {#each suggestions as suggestion (suggestion)}
            <button onclick={() => ask(suggestion)}>{suggestion} ↗</button>
          {/each}
        </div>
      </div>
    {/if}

    {#each turns as turn, index (index)}
      <article class="turn" class:assistant={turn.role === 'assistant'}>
        <div class="turn-head">
          <span class="role">{turn.role === 'user' ? 'You' : 'OTRA'}</span>
          {#if turn.role === 'assistant'}
            <button class="text-button" onclick={() => copyTurn(index)}>
              {copiedIndex === index ? 'Copied' : 'Copy'}
            </button>
          {/if}
        </div>
        {#if turn.role === 'assistant'}
          <div class="md">{@html renderMarkdown(turn.content)}</div>
          {#if turn.chart && turn.chart.points.length > 3}
            <figure class="chat-chart">
              <Chart
                height={240}
                unit={turn.chart.unit}
                xTitle="Observation date"
                series={[
                  {
                    name: turn.chart.title,
                    data: turn.chart.points.map((point) => [Date.parse(point.date), point.value]),
                    color: '#8b3147',
                  },
                ]}
                summary={`${turn.chart.title}. ${turn.chart.note ?? ''} Source: ${turn.chart.source}. Latest observation ${turn.chart.latestDate ?? 'unavailable'}.`}
              />
              <figcaption>
                <strong>{turn.chart.title}</strong> · {turn.chart.unit} · last observation
                {turn.chart.latestDate ?? 'unavailable'} · Source: {turn.chart.source}
              </figcaption>
            </figure>
          {/if}
          {#if turn.sources && turn.sources.length}
            <details class="chat-sources" open={turn.research?.externalUsed}>
              <summary>
                Sources ({turn.sources.filter((s) => s.kind === 'external').length} external ·
                {turn.sources.filter((s) => s.kind === 'otra').length} OTRA)
              </summary>
              <ul>
                {#each turn.sources as source (source.ref)}
                  <li class:external={source.kind === 'external'}>
                    <span class="ref">[{source.ref}]</span>
                    {#if source.url}
                      <a
                        href={source.url}
                        target={source.kind === 'external' ? '_blank' : undefined}
                        rel={source.kind === 'external' ? 'noopener noreferrer' : undefined}
                      >
                        {source.title}
                      </a>
                    {:else}
                      {source.title}
                    {/if}
                    <span class="src-meta">
                      {source.publisher || source.source}{source.publishedAt
                        ? ` · ${source.publishedAt.slice(0, 10)}`
                        : ''}{source.official ? ' · official' : ''}{source.verification === 'full-text'
                        ? ' · full text read'
                        : ''}{freshnessLabel(source)
                        ? ` · ${freshnessLabel(source)}`
                        : ''}
                    </span>
                    {#if source.evidence}
                      <span class="src-evidence">{source.evidence}</span>
                    {/if}
                  </li>
                {/each}
              </ul>
            </details>
          {/if}
          {#if turn.research}
            <p class="research-meta">
              {researchStatus(turn.research)}
              {#if providerLine(turn.research)}
                {providerLine(turn.research)}.
              {/if}
              {#if turn.research.freshness?.status}
                Snapshot: {turn.research.freshness.status}
                {turn.research.freshness.generated_at
                  ? `(published ${turn.research.freshness.generated_at.slice(0, 10)})`
                  : ''}.
              {/if}
            </p>
          {/if}
        {:else}
          <p class="user-text">{turn.content}</p>
        {/if}
      </article>
    {/each}

    {#if streaming}
      <article class="turn assistant" aria-live="polite">
        <div class="turn-head">
          <span class="role">OTRA</span>
          {#if notice}<span class="switch">{notice}</span>{/if}
        </div>
        {#if partial}
          <div class="md">{@html renderMarkdown(partial)}<span class="cursor" aria-hidden="true"></span></div>
        {:else}
          <p class="thinking">
            <span class="pulse" aria-hidden="true"></span>
            {phase || 'Reading the question…'}
          </p>
          <p class="validate-note">
            Figures and citations are checked against the retrieved evidence before the answer appears.
          </p>
        {/if}
      </article>
    {/if}
  </div>

  {#if error}
    <p class="chat-error" role="alert">
      {error}
      {#if turns.some((t) => t.role === 'user')}
        <button class="text-button" onclick={regenerate}>Try again</button>
      {/if}
    </p>
  {/if}

  <form
    class="composer"
    onsubmit={(event) => {
      event.preventDefault();
      void ask();
    }}
  >
    <label class="sr-only" for="otra-chat-input">Ask OTRA a question</label>
    <textarea
      id="otra-chat-input"
      bind:value={draft}
      onkeydown={onKeydown}
      maxlength="2000"
      rows="2"
      placeholder="Ask about this page, a signal, a market or an economy…"
      disabled={connection !== 'online' && connection !== 'checking'}
    ></textarea>
    <div class="compose-row">
      <span class="note">
        Context: this page · Session only, not stored · {draft.length}/2000
      </span>
      <div class="compose-actions">
        {#if turns.length > 0}
          <button type="button" class="text-button" onclick={clear}>Clear</button>
        {/if}
        {#if streaming}
          <button type="button" class="button" onclick={stop}>■ Stop</button>
        {:else}
          <button type="submit" class="button primary" disabled={!canSend()}>Send →</button>
        {/if}
      </div>
    </div>
  </form>
</section>

<style>
  .research-chat {
    border-top: 3px double var(--ink);
    border-bottom: 1px solid var(--line);
    padding: 30px 0 34px;
    margin: 34px 0 10px;
  }
  .chat-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 24px;
    margin-bottom: 20px;
  }
  .chat-head h2 {
    font-size: 2rem;
    margin: 10px 0 8px;
  }
  .chat-deck {
    font-family: var(--serif);
    font-size: 1.0625rem;
    line-height: 1.5;
    max-width: 620px;
    color: var(--muted);
    margin: 0;
  }
  .chat-status {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 0.75rem;
    color: var(--muted);
    white-space: nowrap;
    padding-top: 6px;
  }
  .status-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--muted);
    opacity: 0.5;
  }
  .status-dot.online {
    background: #2f6b4f;
    opacity: 1;
  }
  .status-dot.offline {
    background: var(--accent);
    opacity: 1;
  }
  .notice {
    border: 1px solid var(--line);
    background: var(--warm, #f6f1e7);
    padding: 10px 12px;
    font-size: 0.8125rem;
    color: var(--muted);
  }
  .chat-log {
    max-height: 460px;
    overflow-y: auto;
    padding: 6px 2px;
    margin-bottom: 16px;
  }
  .empty {
    padding: 14px 0;
    color: var(--muted);
    font-size: 0.875rem;
  }
  .suggestions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 22px;
    margin-top: 6px;
  }
  .suggestions button {
    font-size: 0.8125rem;
    color: var(--accent);
    text-align: left;
    border-bottom: 1px solid var(--line);
    padding: 4px 0;
  }
  .turn {
    padding: 14px 0;
    border-top: 1px solid var(--line);
  }
  .turn:first-of-type {
    border-top: 0;
  }
  .turn-head {
    display: flex;
    align-items: center;
    gap: 14px;
    margin-bottom: 6px;
  }
  .role {
    font-size: 0.6875rem;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--accent);
    font-weight: 600;
  }
  .turn.assistant .role {
    color: var(--ink);
  }
  .switch {
    font-size: 0.75rem;
    color: var(--muted);
    font-style: italic;
  }
  .user-text {
    font-family: var(--serif);
    font-size: 1.0625rem;
    margin: 0;
  }
  .md {
    font-size: 0.9375rem;
    line-height: 1.7;
    max-width: 780px;
  }
  .md :global(p) {
    margin: 0 0 10px;
  }
  .md :global(ul),
  .md :global(ol) {
    margin: 0 0 10px 20px;
  }
  .md :global(h2) {
    font-family: var(--serif);
    font-size: 1.35rem;
    margin: 18px 0 6px;
    letter-spacing: -0.015em;
  }
  .md :global(h3) {
    font-family: var(--serif);
    font-size: 1.15rem;
    margin: 14px 0 5px;
  }
  .md :global(h4) {
    font-size: 1rem;
    margin: 12px 0 4px;
  }
  .md :global(strong) {
    font-weight: 600;
  }
  .md :global(blockquote) {
    font-family: var(--serif);
    font-size: 1.05rem;
    border-left: 2px solid var(--accent);
    margin: 10px 0;
    padding: 2px 0 2px 14px;
    color: var(--muted);
  }
  .md :global(hr) {
    border: 0;
    border-top: 1px solid var(--line);
    margin: 14px 0;
  }
  .md :global(.md-cite) {
    font-size: 0.72rem;
    color: var(--accent);
    white-space: nowrap;
  }
  .md :global(a) {
    color: var(--accent);
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .chat-chart {
    margin: 14px 0 6px;
    padding: 12px 0;
    border-block: 1px solid var(--line);
  }
  .chat-chart figcaption {
    font-size: 0.6875rem;
    color: var(--muted);
    line-height: 1.5;
    padding-top: 6px;
  }
  .chat-sources {
    margin: 12px 0 4px;
    font-size: 0.8125rem;
  }
  .chat-sources summary {
    cursor: pointer;
    color: var(--accent);
    font-size: 0.75rem;
    letter-spacing: 0.02em;
    padding: 4px 0;
  }
  .chat-sources ul {
    margin: 8px 0 0;
    padding: 0;
    list-style: none;
  }
  .chat-sources li {
    padding: 6px 0;
    border-top: 1px solid var(--line);
    line-height: 1.45;
  }
  .chat-sources .ref {
    color: var(--accent);
    font-size: 0.7rem;
    margin-right: 4px;
  }
  .chat-sources a {
    color: var(--ink);
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .chat-sources .src-meta {
    display: block;
    color: var(--muted);
    font-size: 0.6875rem;
    margin-top: 2px;
  }
  .chat-sources .src-evidence {
    display: block;
    color: var(--muted);
    font-size: 0.6875rem;
    line-height: 1.45;
    margin-top: 3px;
    border-left: 1px solid var(--line);
    padding-left: 8px;
  }
  .research-meta {
    font-size: 0.6875rem;
    color: var(--muted);
    border-top: 1px dotted var(--line);
    padding-top: 8px;
    margin: 10px 0 0;
  }
  .validate-note {
    font-size: 0.6875rem;
    color: var(--muted);
    margin: 4px 0 0 13px;
  }
  .md :global(code) {
    font-family: ui-monospace, monospace;
    font-size: 0.85em;
    background: var(--warm, #f6f1e7);
    padding: 1px 4px;
  }
  .md :global(.md-table) {
    overflow-x: auto;
    margin: 10px 0;
  }
  .md :global(table) {
    border-collapse: collapse;
    font-size: 0.8125rem;
  }
  .md :global(th),
  .md :global(td) {
    border-bottom: 1px solid var(--line);
    padding: 6px 10px;
    text-align: left;
  }
  .md :global(th) {
    font-weight: 600;
  }
  .cursor {
    display: inline-block;
    width: 7px;
    height: 1em;
    background: var(--accent);
    vertical-align: text-bottom;
    animation: blink 1s step-end infinite;
    margin-left: 2px;
  }
  @keyframes blink {
    50% {
      opacity: 0;
    }
  }
  .pulse {
    display: inline-block;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--accent);
    margin-right: 6px;
    animation: pulse 1.1s ease-in-out infinite;
  }
  @keyframes pulse {
    0%,
    100% {
      opacity: 0.3;
    }
    50% {
      opacity: 1;
    }
  }
  .thinking {
    color: var(--muted);
    font-size: 0.875rem;
    margin: 0;
  }
  .chat-error {
    font-size: 0.8125rem;
    color: var(--accent);
    border-left: 2px solid var(--accent);
    padding: 4px 0 4px 10px;
    margin: 0 0 12px;
  }
  .composer {
    border-top: 1px solid var(--line);
    padding-top: 14px;
  }
  .composer textarea {
    width: 100%;
    resize: vertical;
    min-height: 64px;
    font-family: var(--sans);
    font-size: 0.9375rem;
    padding: 12px;
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
  }
  .compose-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 14px;
    margin-top: 10px;
    flex-wrap: wrap;
  }
  .compose-row .note {
    margin: 0;
  }
  .compose-actions {
    display: flex;
    align-items: center;
    gap: 16px;
  }
  .text-button {
    font-size: 0.75rem;
    color: var(--accent);
    border-bottom: 1px solid var(--line);
    padding: 4px 0;
    min-height: 30px;
  }
  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    padding: 0;
    margin: -1px;
    overflow: hidden;
    clip: rect(0, 0, 0, 0);
    white-space: nowrap;
    border: 0;
  }
  @media (prefers-reduced-motion: reduce) {
    .cursor,
    .pulse {
      animation: none;
    }
  }
  @media (max-width: 720px) {
    .chat-head {
      flex-direction: column;
      gap: 8px;
    }
    .chat-head h2 {
      font-size: 1.7rem;
    }
    .chat-log {
      max-height: 380px;
    }
  }
</style>
