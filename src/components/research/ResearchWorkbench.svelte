<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { events } from '../../data/history';
  import { editions } from '../../data/editorial';
  import type { Crisis } from '../../types';
  import { context } from '../../services/context';
  import Chart from '../charts/Chart.svelte';
  import CausalGraph from '../history/CausalGraph.svelte';
  import { dateLabel } from '../../calculations';
  let question = 'Why did the global financial crisis happen?';
  let topic = 'global-financial-crisis';
  let report: Crisis = events.find((e) => e.id === topic)!;
  let comparison: Crisis | undefined;
  let error = '';
  let notice = '';
  let sourceDialog: HTMLDialogElement;
  let sourceButton: HTMLButtonElement;
  const suggestions = [
    'Why did 2008 happen?',
    'Compare 1929 and 2008.',
    'What happened during the 1970s inflation era?',
    'What caused the pandemic crash?',
  ];
  function matches(q: string) {
    const s = q.toLowerCase();
    return events.filter(
      (e) =>
        s.includes(e.id) ||
        s.includes(e.title.toLowerCase()) ||
        (s.includes('2008') && e.id === 'global-financial-crisis') ||
        (s.includes('1929') && e.id === 'great-depression') ||
        (s.includes('1970') && e.id === 'great-inflation') ||
        (s.includes('1973') && e.id === 'oil-shock') ||
        ((s.includes('covid') || s.includes('pandemic')) && e.id === 'covid-crash') ||
        (s.includes('dot-com') && e.id === 'dot-com') ||
        (s.includes('1987') && e.id === 'black-monday') ||
        (s.includes('japan') && e.id === 'japan-bubble') ||
        (s.includes('asian') && e.id === 'asian-crisis') ||
        (s.includes('banking') && e.id === 'banking-stress'),
    );
  }
  function generate(q = question, useTopic = false) {
    const found = useTopic ? [events.find((e) => e.id === topic)!] : matches(q);
    if (!found.length) {
      error =
        'This reference workbench has no authored report for that question. Choose a topic or one of the suggested questions; it will not invent an answer.';
      return false;
    }
    report = found[0];
    topic = report.id;
    comparison = q.toLowerCase().includes('compare') ? found[1] : undefined;
    error = '';
    notice = 'Report ready · ' + (comparison ? 'Comparative dossier' : 'Historical dossier');
    return true;
  }
  function choose(q: string) {
    question = q;
    generate(q);
  }
  onMount(() => {
    const q = new URLSearchParams(location.search).get('topic');
    if (q && events.some((e) => e.id === q)) {
      topic = q;
      question = 'Explain ' + events.find((e) => e.id === q)!.title + '.';
      generate(question, true);
    }
    const model = (document as any).modelContext;
    const lifecycle = new AbortController();
    if (model?.registerTool) {
      void Promise.resolve(
        model.registerTool(
          {
            name: 'prepare_research_report',
            description:
              'Prepare an OTRA reference report for a supported historical question. Updates the visible report; does not browse or generate new facts.',
            inputSchema: {
              type: 'object',
              properties: { question: { type: 'string', minLength: 3, maxLength: 500 } },
              required: ['question'],
              additionalProperties: false,
            },
            annotations: { readOnlyHint: false },
            execute: async (input: unknown) => {
              if (
                !input ||
                typeof (input as any).question !== 'string' ||
                (input as any).question.length < 3 ||
                (input as any).question.length > 500
              )
                throw new Error('Provide a question between 3 and 500 characters.');
              question = (input as any).question;
              if (!generate(question)) throw new Error(error);
              await tick();
              return {
                report: report.title,
                comparison: comparison?.title || null,
                dateContext: $context.date,
                source: 'OTRA authored reference reports',
              };
            },
          },
          { signal: lifecycle.signal },
        ),
      ).catch(() => {});
    }
    return () => lifecycle.abort();
  });
  $: frames = report.frames.filter((f) => $context.mode === 'later' || f.date <= $context.date);
  $: edition = editions.find((e) => e.event === report.id);
</script>

<section class="research-input">
  <form
    onsubmit={(e) => {
      e.preventDefault();
      generate();
    }}
  >
    <label for="research-question">Research question</label>
    <div class="question-row">
      <input
        id="research-question"
        bind:value={question}
        maxlength="500"
        required
        placeholder="What would you like to understand?"
      /><button class="button primary" type="submit">Prepare report →</button>
    </div>
  </form>
  <div class="suggested">
    {#each suggestions as q (q)}<button onclick={() => choose(q)}>{q} ↗</button>{/each}
  </div>
  <div class="topic-row">
    <label class="inline-label"
      >Or select a dossier<select bind:value={topic}
        >{#each events as e (e.id)}<option value={e.id}>{e.title}</option>{/each}</select
      ></label
    ><button
      class="button"
      onclick={() => {
        question = 'Explain ' + events.find((e) => e.id === topic)!.title + '.';
        generate(question, true);
      }}>Open dossier</button
    ><span class="note">Authored local reports · no AI-generated claims</span>
  </div>
  {#if error}<p class="empty-state" role="alert">{error}</p>{/if}{#if notice}<p class="note" role="status">
      {notice}
    </p>{/if}
</section>
<div class="report-layout">
  <aside class="report-outline">
    <details open class="outline-menu">
      <summary class="eyebrow muted">Report outline</summary>
      <nav aria-label="Report sections">
        {#each [['answer', 'Executive answer'], ['drivers', 'Key drivers'], ['evidence', 'Evidence'], ['transmission', 'Transmission'], ['policy', 'Policy response'], ['comparison', 'Historical lens'], ['watch', 'Conditions to watch'], ['report-sources', 'Sources & method']] as s (s[0])}<a
            href={'#' + s[0]}>{s[1]}</a
          >{/each}
      </nav>
    </details>
    <p class="note">Reference report<br />Historical reconstruction<br />As of {$context.date}</p>
  </aside>
  <article class="report">
    <header>
      <span class="eyebrow accent">OTRA Research / Institutional brief</span>
      <h2>{comparison ? report.title + ' / ' + comparison.title : report.title}</h2>
      <p class="report-deck" data-hindsight>{report.summary}</p>
      <div class="report-meta">
        OTRA Research Desk · {report.start.slice(0, 4)}–{report.end.slice(0, 4)} · {$context.mode === 'then'
          ? 'Visible Then'
          : 'Known Later / Retrospective'}
      </div>
    </header>
    <div class="then-only empty-state">
      Retrospective interpretation is hidden in Visible Then. Dated reconstruction frames below are filtered
      to the selected date. Actual historical release vintages are not available in this reference dataset.
    </div>
    <section id="answer" data-hindsight>
      <span class="eyebrow muted">01 / Executive answer</span>
      <h3>The trigger was only the beginning.</h3>
      <p>{report.trigger} {report.channel}</p>
      {#if comparison}<p>{comparison.title} followed a different initial path: {comparison.trigger}</p>{/if}
      <p class="note">
        The connection to the real economy ran through funding, spending and confidence: {report.impact}
      </p>
    </section>
    <section id="drivers" data-hindsight>
      <span class="eyebrow muted">02 / Key drivers</span>
      <div class="driver-row">
        <span>01</span>
        <div>
          <h3>Initial vulnerability</h3>
          <p>{report.vulnerability}</p>
        </div>
      </div>
      <div class="driver-row">
        <span>02</span>
        <div>
          <h3>The transmission channel</h3>
          <p>{report.channel}</p>
        </div>
      </div>
      <div class="driver-row">
        <span>03</span>
        <div>
          <h3>The policy constraint</h3>
          <p>{report.policy}</p>
        </div>
      </div>
    </section>
    <section id="evidence">
      <span class="eyebrow muted">03 / Evidence & chronology</span>
      <h3>Read the path, not just the endpoint.</h3>
      <Chart
        retrospective
        height={320}
        unit="index"
        series={[
          { name: report.title, data: frames.map((f) => [Date.parse(f.date), f.value]), color: '#7f2d43' },
        ]}
        summary="Illustrative reconstruction of the event trajectory. The path is explanatory and does not reproduce actual market prices."
      />
      <div class="table-wrap">
        <table>
          <thead
            ><tr><th>Reconstruction date</th><th>Milestone</th><th class="number">Illustrative index</th></tr
            ></thead
          ><tbody
            >{#each frames as f (f.date)}<tr
                ><td>{dateLabel(f.date)}</td><td>{f.headline}</td><td class="number">{f.value.toFixed(1)}</td
                ></tr
              >{:else}<tr><td colspan="3">No frames precede the selected date.</td></tr>{/each}</tbody
          >
        </table>
      </div>
    </section>
    <section id="transmission" data-hindsight>
      <span class="eyebrow muted">04 / Causal transmission</span>
      <h3>How the shock became a system problem</h3>
      <CausalGraph event={report} />
    </section>
    <section id="policy" data-hindsight>
      <span class="eyebrow muted">05 / Policy, market & economic impact</span>
      <h3>The response changed the next phase.</h3>
      <p>{report.policy}</p>
      <p>{report.impact}</p>
      <p>{report.consequence}</p>
    </section>
    <section id="comparison" data-hindsight>
      <span class="eyebrow muted">06 / Historical comparison</span>
      <h3>{comparison ? comparison.title : 'Mechanisms can recur. Outcomes need not.'}</h3>
      <p>
        {comparison
          ? comparison.summary
          : 'Funding fragility and balance-sheet repair recur across crises, but the initial source of losses and the available policy instruments differ.'}
      </p>
      <p class="note">
        Structural differences include leverage, market institutions, reserve-currency roles and fiscal
        capacity. Similarity cannot establish a forecast.
      </p>
      <a class="text-link" href="/compare">Measure the comparative paths →</a>
    </section>
    <section id="watch" data-hindsight>
      <span class="eyebrow muted">07 / Conditions to watch</span>
      <ul class="plain-list">
        <li>
          <strong>Funding access</strong>
          <p>Does liquidity remain available as collateral values change?</p>
        </li>
        <li>
          <strong>Credit and activity</strong>
          <p>Do financing conditions begin to constrain investment and labour demand?</p>
        </li>
        <li>
          <strong>Policy transmission</strong>
          <p>Does support reach the balance sheets under the most pressure?</p>
        </li>
      </ul>
    </section>
    <section id="report-sources">
      <span class="eyebrow muted">08 / Sources, editorial context & methodology</span>
      <p>
        Historical narrative reference: Federal Reserve History. Numerical paths: original OTRA illustrative
        reconstructions, not downloaded observations or contemporaneous releases.
      </p>
      <div class="button-row">
        <button bind:this={sourceButton} class="button" onclick={() => sourceDialog.showModal()}
          >Inspect source notes ↗</button
        >{#if edition}<a class="button" href={'/times/' + edition.id}>Read the Times edition →</a>{/if}<a
          class="button"
          href={'/history/' + report.id}>Full crisis dossier ↗</a
        >
      </div>
    </section>
  </article>
</div>
<dialog bind:this={sourceDialog} class="source-drawer" onclose={() => sourceButton?.focus()}>
  <div class="dialog-top">
    <span class="eyebrow">Research source notes</span><button
      aria-label="Close source notes"
      onclick={() => sourceDialog.close()}>×</button
    >
  </div>
  <h2>Evidence, not certainty.</h2>
  <p>
    This report combines a concise authored historical interpretation with deterministic paths for exploring
    transmission.
  </p>
  <ul class="plain-list">
    <li>
      <a href="/sources#fed-history"><strong>Federal Reserve History ↗</strong></a>
      <p>Historical essay reference; not a provider of the displayed synthetic values.</p>
    </li>
    <li>
      <a href="/sources#otra-reference"><strong>OTRA reference dataset ↗</strong></a>
      <p>Version 1.0. Frozen illustrative numbers with no revisions or release vintages.</p>
    </li>
    <li>
      <a href="/methodology"><strong>Methodology & boundaries ↗</strong></a>
      <p>Normalization, comparison, time context and interpretation limits.</p>
    </li>
  </ul>
  <p class="note">No investment advice. No live data. No claim of predictive validity.</p>
</dialog>

<style>
  .research-input {
    padding: 26px 0;
    border-bottom: 1px solid var(--line);
  }
  .question-row {
    display: flex;
    gap: 12px;
    margin-top: 10px;
  }
  .question-row input {
    flex: 1;
    min-width: 0;
    font-size: 1rem;
    padding: 15px;
  }
  .suggested {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 22px;
    padding: 15px 0;
  }
  .suggested button {
    font-size: 0.75rem;
    color: var(--accent);
    text-align: left;
  }
  .topic-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 15px;
  }
  .topic-row > .note {
    margin: 0 0 0 auto;
  }
  .report-layout {
    display: grid;
    grid-template-columns: 210px minmax(0, 1fr);
    gap: 55px;
    padding: 40px 0;
  }
  .report-outline {
    align-self: start;
    position: sticky;
    top: 25px;
  }
  .report-outline nav {
    display: flex;
    flex-direction: column;
    gap: 17px;
    margin: 24px 0 30px;
    font-size: 0.8125rem;
  }
  .outline-menu {
    border: 0;
    padding: 0;
  }
  .report header {
    border-bottom: 3px double var(--ink);
    padding-bottom: 24px;
  }
  .report header h2 {
    font-size: 2.5rem;
    margin: 18px 0;
  }
  .report-deck {
    font-family: var(--serif);
    font-size: 1.4rem;
    line-height: 1.4;
    max-width: 720px;
  }
  .report-meta {
    font-size: 0.75rem;
    color: var(--muted);
  }
  .report > section {
    padding: 28px 0;
    border-bottom: 1px solid var(--line);
    scroll-margin-top: 20px;
  }
  .report > section > .eyebrow {
    display: block;
    margin-bottom: 20px;
  }
  .report section > p {
    max-width: 760px;
  }
  .driver-row {
    display: flex;
    gap: 25px;
    margin-top: 22px;
  }
  .driver-row > span {
    font-family: var(--serif);
    color: var(--accent);
    font-size: 1.4rem;
  }
  .driver-row h3 {
    font-size: 1.35rem;
  }
  .driver-row p {
    font-size: 0.875rem;
    color: var(--muted);
  }
  .source-drawer {
    position: fixed;
    inset: 0 0 0 auto;
    height: 100dvh;
    max-height: 100dvh;
    width: min(480px, 95vw);
    margin: 0;
    padding: 30px;
    background: var(--surface);
    border: 0;
    border-left: 1px solid var(--line);
    color: var(--ink);
  }
  .source-drawer::backdrop {
    background: #17272e80;
  }
  .source-drawer p {
    font-size: 0.875rem;
  }
  .source-drawer .note {
    margin-top: 30px;
  }
  @media (max-width: 900px) {
    .report-layout {
      grid-template-columns: 160px minmax(0, 1fr);
      gap: 30px;
    }
    .topic-row > .note {
      margin: 0;
    }
  }
  @media (max-width: 720px) {
    .question-row {
      flex-direction: column;
    }
    .report-layout {
      display: block;
      padding-top: 25px;
    }
    .report-outline {
      position: static;
      border-bottom: 1px solid var(--line);
      margin-bottom: 25px;
    }
    .report-outline nav {
      flex-direction: column;
      gap: 15px;
      white-space: normal;
      margin: 15px 0;
    }
    .report-outline > p {
      display: none;
    }
    .report header h2 {
      font-size: 2.2rem;
    }
    .topic-row label {
      flex-direction: column;
      align-items: flex-start;
    }
    .topic-row select {
      max-width: 100%;
    }
  }
</style>
