<script lang="ts">
  import type { Crisis } from '../../types';
  export let event: Crisis;

  // Section 16 model: each causal node carries focus, expanded path state,
  // selectable relationships, downstream effects, evidence, source,
  // methodology and navigation targets. The active node is the "focus".
  let selected = 0;
  let expanded = false;
  let relationship = 0;

  interface Node {
    id: string;
    label: string;
    title: string;
    text: string;
    // Relationship options selectable within the inspector
    relationships?: { label: string; text: string }[];
    // Downstream effects (branches) emitted from this node
    downstream?: string[];
    // Supporting evidence / historical sources, keyed by anchor id
    evidence?: { label: string; text: string }[];
    // Source provenance
    sourceId?: string;
    sourceName?: string;
    // Methodology explanation for this mechanism
    methodology?: string;
    // Related chart to open (markets/economies/markets page)
    relatedChart?: { id: string; type: 'market' | 'economy' };
  }

  // Downstream relationship labels per node
  const downstreamMap: Record<string, string[]> = {
    trigger: ['Funding & confidence stress', 'Asset repricing', 'Balance-sheet exposure'],
    channel: ['Asset repricing', 'Credit contraction', 'Cross-border funding'],
    impact: ['Employment and output losses', 'Credit tightening', 'Contagion to peers'],
    vulnerability: ['Leverage amplification', 'Liquidity evaporation', 'Sovereign linkage'],
    policy: ['Market stabilization', 'Credit restoration', 'Regime change'],
    consequence: ['Feedback loops', 'Structural reform', 'Regime redefinition'],
  };

  $: nodes = [
    {
      id: 'trigger',
      title: 'Initial trigger',
      label: 'Trigger',
      text: event.trigger,
      relationships: [
        { label: 'Spark', text: event.trigger },
        { label: 'Preconditions', text: event.vulnerability },
      ],
      downstream: downstreamMap.trigger,
      evidence: [
        { label: 'Chronology', text: event.frames[1].headline },
        { label: 'First signal', text: event.frames[0].headline },
      ],
      sourceId: event.source,
      relatedChart: { id: event.markets[0], type: 'market' },
    },
    {
      id: 'channel',
      title: 'Funding & confidence',
      label: 'Transmission',
      text: event.channel,
      relationships: [
        { label: 'Market channel', text: event.channel },
        { label: 'Economic channel', text: event.impact },
      ],
      downstream: downstreamMap.channel,
      evidence: [
        { label: 'Funding pressure', text: event.frames[2].headline },
        { label: 'Spread widening', text: event.frames[2].policy },
      ],
      sourceId: event.source,
    },
    {
      id: 'impact',
      title: 'Asset repricing',
      label: 'Markets',
      text: event.impact,
      relationships: [
        { label: 'Equity repricing', text: event.impact },
        { label: 'Rate repricing', text: event.frames[2].policy },
      ],
      downstream: downstreamMap.impact,
      evidence: [
        { label: 'Market low', text: event.frames[3].headline },
        { label: 'Liquidity stress', text: event.frames[3].policy },
      ],
      sourceId: event.source,
      relatedChart: { id: event.markets[0], type: 'market' },
    },
    {
      id: 'vulnerability',
      title: 'Balance-sheet pressure',
      label: 'Economy',
      text: event.vulnerability,
      relationships: [
        { label: 'Balance-sheet stress', text: event.vulnerability },
        { label: 'Credit transmission', text: event.channel },
      ],
      downstream: downstreamMap.vulnerability,
      evidence: [
        { label: 'Credit contraction', text: event.frames[4].policy },
        { label: 'Output drop', text: event.frames[4].headline },
      ],
      sourceId: event.source,
      relatedChart: { id: event.economies[0], type: 'economy' },
    },
    {
      id: 'policy',
      title: 'The policy response',
      label: 'Policy',
      text: event.policy,
      relationships: [
        { label: 'Liquidity support', text: event.policy },
        { label: 'Fiscal response', text: event.consequence },
      ],
      downstream: downstreamMap.policy,
      evidence: [
        { label: 'Policy pivot', text: event.frames[5].policy },
        { label: 'Stabilization', text: event.frames[5].headline },
      ],
      sourceId: event.source,
    },
    {
      id: 'consequence',
      title: 'Second-order effects',
      label: 'Feedback',
      text: event.consequence,
      relationships: [
        { label: 'Feedback loop', text: event.consequence },
        { label: 'Regime change', text: event.policy },
      ],
      downstream: downstreamMap.consequence,
      evidence: [
        { label: 'Recovery signal', text: event.frames[6].policy },
        { label: 'Structural change', text: event.frames[6].headline },
      ],
      sourceId: event.source,
      relatedChart: { id: event.markets[0], type: 'market' },
    },
  ];

  $: focus = nodes[selected] as Node;
  $: relOptions = focus.relationships ?? [];
  $: rel = relationship < relOptions.length ? relOptions[relationship] : focus;

  function setRelationship(i: number) {
    relationship = i;
  }
  function toggleExpand() {
    expanded = !expanded;
  }
  function focusNode(i: number) {
    selected = i;
    relationship = 0;
    expanded = false;
  }
</script>

<div class="causal-layout">
  <div class="causal-map">
    <svg class="connectors" viewBox="0 0 750 240" preserveAspectRatio="none" aria-hidden="true"
      ><path
        d="M115 120H255M365 120C390 120 380 45 460 45H510M365 120C390 120 380 195 460 195H510M590 45C670 45 650 120 705 120M590 195C650 195 650 120 705 120"
      /><path class="loop" d="M710 135V230H280V140" /></svg
    >
    <div class="graph-col">
      <button class:chosen={selected === 0} onclick={() => focusNode(0)}
        ><small>01 / Trigger</small><strong>{nodes[0].title}</strong></button
      >
    </div>
    <div class="graph-col">
      <button class:chosen={selected === 1} onclick={() => focusNode(1)}
        ><small>02 / Transmission</small><strong>{nodes[1].title}</strong></button
      >
    </div>
    <div class="graph-col branches">
      <button class:chosen={selected === 2} onclick={() => focusNode(2)}
        ><small>03 / Markets</small><strong>{nodes[2].title}</strong></button
      ><button class:chosen={selected === 3} onclick={() => focusNode(3)}
        ><small>04 / Economy</small><strong>{nodes[3].title}</strong></button
      >
    </div>
    <div class="graph-col branches">
      <button class:chosen={selected === 4} onclick={() => focusNode(4)}
        ><small>05 / Response</small><strong>{nodes[4].title}</strong></button
      ><button class:chosen={selected === 5} onclick={() => focusNode(5)}
        ><small>06 / Feedback</small><strong>{nodes[5].title}</strong></button
      >
    </div>
  </div>
  <div class="causal-inspector" aria-live="polite">
    <span class="eyebrow accent">{focus.label} / Selected relationship</span>
    <h3>{focus.title}</h3>
    <p>{rel.text}</p>

    <!-- Relationship selection -->
    {#if relOptions.length}
      <div class="rel-tabs">
        <small>Relationship</small>
        <div>
          {#each relOptions as opt, i (i)}<button
            class:chosen={relationship === i}
            onclick={() => setRelationship(i)}
            >{opt.label}</button
          >{/each}
        </div>
      </div>
    {/if}

    <!-- Expand path -->
    <button class="expand-toggle" onclick={toggleExpand} aria-expanded={expanded}>
      <span>{expanded ? 'Collapse' : 'Expand'} downstream effects</span>
      <svg
        class="caret"
        width="14"
        height="14"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
        ><path d={expanded ? 'M18 12H6' : 'M6 9l6 6 6-6'}></path></svg
      >
    </button>

    <!-- Downstream effects -->
    <div class="downstream" hidden={!expanded} data-testid="downstream">
      <small class="muted">Downstream effects</small>
      <ul>
        {#each (expanded ? focus.downstream ?? [] : []) as eff (eff)}<li>{eff}</li>{/each}
      </ul>
      <button class="node-link" onclick={() => (expanded = false)}>
        Dismiss path
      </button>
    </div>

    <!-- Drawers: evidence / sources and methodology -->
    <details class="drawer evidence-drawer">
      <summary>
        <span>Evidence & sources</span>
        <svg
          class="drawer-caret"
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
          ><path d="M6 9l6 6 6-6"></path></svg
        >
      </summary>
      <ul class="drawer-list">
        {#each (focus.evidence ?? []) as ev (ev.label)}<li><strong>{ev.label}</strong><p>{ev.text}</p></li>{/each}
      </ul>
      <!-- Source -->
      {#if focus.sourceId}
        <dl class="source-meta">
          <dt>Source</dt>
          <dd>{focus.sourceName || focus.sourceId}</dd>
        </dl>
        <a class="text-link" href={'/sources#' + focus.sourceId}>View source provenance ↗</a>
      {/if}
    </details>

    <details class="drawer method-drawer">
      <summary>
        <span>Show methodology</span>
        <svg
          class="drawer-caret"
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
          ><path d="M6 9l6 6 6-6"></path></svg
        >
      </summary>
      <p>{focus.methodology ?? 'No specific methodology statement for this node.'}</p>
      <a class="text-link" href="/methodology">Read the complete methodology ↗</a>
    </details>

    <!-- Related chart -->
    {#if focus.relatedChart}
      <a
        class="node-link"
        href={focus.relatedChart.type === 'market'
          ? '/markets/' + focus.relatedChart.id
          : '/economies/' + focus.relatedChart.id}
        >{focus.relatedChart.type === 'market' ? 'Open related market chart' : 'Open related economy chart'} ↗
      </a>
    {/if}

    <!-- Return navigation -->
    <div class="node-nav">
      <a class="text-link" href={'/history/' + event.id}>Return to crisis dossier ↗</a>
      <a class="text-link" href={'/economies/' + event.economies[0]}>Economy page ↗</a>
      <a class="text-link" href={'/markets/' + event.markets[0]}>Market page ↗</a>
      <a class="text-link" href="/world">Return to Chronoscape ↗</a>
    </div>
  </div>
</div>
<details>
  <summary>Read the causal chain</summary>
  <ol>
    {#each nodes as node (node.label)}<li><strong>{node.label}:</strong> {node.text}</li>{/each}
  </ol>
</details>

<style>
  .causal-map {
    min-height: 250px;
    position: relative;
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 35px;
    padding: 25px 0;
  }
  .connectors {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
    fill: none;
    stroke: var(--line);
    stroke-width: 1.3;
  }
  .connectors .loop {
    stroke-dasharray: 4 4;
  }
  .graph-col {
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .graph-col.branches {
    flex-direction: column;
    gap: 25px;
  }
  .graph-col button {
    background: var(--paper);
    border: 1px solid var(--line);
    text-align: left;
    width: 100%;
    padding: 15px 12px;
    min-height: 84px;
    cursor: pointer;
  }
  .graph-col button.chosen {
    border-color: var(--accent);
    background: var(--surface-accent, #eee3dd);
  }
  .graph-col small {
    display: block;
    color: var(--muted);
    font-size: 0.625rem;
    margin-bottom: 10px;
    text-transform: uppercase;
    letter-spacing: 0.07em;
  }
  .graph-col strong {
    font-size: 0.8125rem;
    font-weight: 500;
  }
  .causal-inspector {
    border-left: 3px solid var(--accent);
    padding: 20px 24px;
    background: var(--surface-alt, #e9e7de);
  }
  .causal-inspector h3 {
    margin-top: 12px;
  }
  .causal-inspector p {
    font-size: 0.875rem;
    margin-bottom: 12px;
  }
  .rel-tabs {
    margin: 16px 0;
  }
  .rel-tabs small {
    display: block;
    color: var(--muted);
    font-size: 0.6875rem;
    text-transform: uppercase;
    letter-spacing: 0.07em;
    margin-bottom: 6px;
  }
  .rel-tabs div {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .rel-tabs button {
    background: var(--paper);
    border: 1px solid var(--line);
    font-size: 0.75rem;
    padding: 6px 10px;
    min-height: 32px;
    cursor: pointer;
  }
  .rel-tabs button.chosen {
    border-color: var(--accent);
    background: var(--surface-accent, #eee3dd);
  }
  .expand-toggle {
    display: flex;
    align-items: center;
    gap: 6px;
    background: none;
    border: none;
    font: inherit;
    color: var(--ink);
    cursor: pointer;
    margin: 14px 0;
    font-size: 0.8125rem;
    font-weight: 500;
  }
  .expand-toggle .caret {
    transition: transform 0.2s ease;
  }
  .expand-toggle[aria-expanded='true'] .caret {
    transform: rotate(-90deg);
  }
  .expand-toggle:hover {
    color: var(--accent);
  }
  .downstream {
    margin-bottom: 16px;
  }
  .downstream .muted {
    display: block;
    color: var(--muted);
    font-size: 0.6875rem;
    text-transform: uppercase;
    letter-spacing: 0.07em;
    margin-bottom: 6px;
  }
  .downstream ul {
    list-style: none;
    margin: 0 0 12px;
    padding: 0;
  }
  .downstream li {
    padding: 4px 0;
    border-bottom: 1px dashed var(--line);
    font-size: 0.8125rem;
  }
  /* Drawers */
  .drawer {
    border-top: 1px solid var(--line);
    margin-top: 16px;
  }
  .drawer summary {
    display: flex;
    align-items: center;
    justify-content: space-between;
    cursor: pointer;
    font-size: 0.8125rem;
    font-weight: 500;
    padding: 10px 0;
  }
  .drawer summary:hover {
    color: var(--accent);
  }
  .drawer-caret {
    transition: transform 0.2s ease;
  }
  .drawer[open] summary .drawer-caret,
  details[open] summary .drawer-caret {
    transform: rotate(-90deg);
  }
  .drawer-list {
    list-style: none;
    margin: 12px 0;
    padding: 0;
  }
  .drawer-list li {
    margin-bottom: 12px;
  }
  .drawer-list strong {
    display: block;
    font-size: 0.75rem;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.07em;
    margin-bottom: 2px;
  }
  .source-meta {
    display: grid;
    grid-template-columns: 60px minmax(0, 1fr);
    gap: 6px;
    font-size: 0.8125rem;
    margin: 12px 0;
    padding: 10px 0;
    border-top: 1px dashed var(--line);
  }
  .source-meta dt {
    color: var(--muted);
  }
  .node-link {
    display: inline-block;
    margin-top: 10px;
    font-size: 0.8125rem;
    font-weight: 500;
  }
  .node-nav {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-top: 16px;
    padding-top: 14px;
    border-top: 1px solid var(--line);
    font-size: 0.8125rem;
  }
  ol {
    font-size: 0.875rem;
    line-height: 1.7;
  }
  li {
    margin: 12px 0;
  }
  @media (max-width: 700px) {
    .causal-map {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }
    .connectors {
      display: none;
    }
    .graph-col {
      display: block;
    }
    .graph-col button {
      min-height: 92px;
    }
    .graph-col.branches {
      gap: 14px;
    }
    .graph-col.branches button + button {
      margin-top: 14px;
    }
    .causal-inspector {
      padding: 18px;
    }
    .rel-tabs div {
      flex-wrap: normal;
    }
  }
</style>
