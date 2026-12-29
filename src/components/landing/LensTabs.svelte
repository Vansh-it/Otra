<script lang="ts">
  interface MarketRow {
    id: string;
    name: string;
    ticker: string;
    color: string;
    unit: string;
    latest: number;
    latestPeriod: string;
    source: string;
    points: number[];
  }
  interface EconomyRow {
    id: string;
    name: string;
    code: string;
    growth: number | null;
    inflation: number | null;
    growthSourced: boolean;
    inflationSourced: boolean;
  }
  interface EventRow {
    id: string;
    title: string;
    year: string;
    region: string;
    type: string;
    severity: string;
    summary: string;
    replay: boolean;
  }
  interface ResearchExample {
    question: string;
    eventTitle: string;
    eventHref: string;
    answer: string[];
    source: string;
    sourceHref: string;
  }

  export let markets: MarketRow[] = [];
  export let economies: EconomyRow[] = [];
  export let events: EventRow[] = [];
  export let research: ResearchExample;
  export let replayCount = 0;

  type TabId = 'markets' | 'economies' | 'history' | 'research';
  const tabs: { id: TabId; label: string }[] = [
    { id: 'markets', label: 'Markets' },
    { id: 'economies', label: 'Economies' },
    { id: 'history', label: 'History' },
    { id: 'research', label: 'Research' },
  ];
  let active: TabId = 'markets';

  function onTabKey(event: KeyboardEvent, index: number) {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    event.preventDefault();
    const next = event.key === 'ArrowRight' ? (index + 1) % tabs.length : (index - 1 + tabs.length) % tabs.length;
    active = tabs[next].id;
    const el = document.getElementById(`lens-tab-${tabs[next].id}`);
    el?.focus();
  }

  const W = 460;
  const H = 190;
  function linePath(values: number[]) {
    if (values.length < 2) return '';
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    return values
      .map((v, i) => {
        const x = 14 + (i / (values.length - 1)) * (W - 28);
        const y = H - 20 - ((v - min) / span) * (H - 44);
        return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(' ');
  }
  function fmt(v: number, d = 2) {
    return new Intl.NumberFormat('en-US', { maximumFractionDigits: d, minimumFractionDigits: d }).format(v);
  }
  const selectedEvents = events.filter((e) =>
    ['great-depression', 'oil-shock', 'black-monday', 'dot-com', 'global-financial-crisis', 'covid-crash', 'banking-stress'].includes(e.id),
  );
  const timelineEvents = selectedEvents.length ? selectedEvents : events.slice(-7);
</script>

<section class="lens-section" id="lenses" aria-label="Explore the world through different lenses">
  <div class="l-wrap">
    <div class="section-intro" data-reveal>
      <span class="kicker">02 / Four lenses</span>
      <h2>One global economy.<br /><em>Different ways to understand it.</em></h2>
      <p>
        Switch between markets, economies, history and research. Each lens uses the same published
        evidence, read from a different angle.
      </p>
    </div>

    <div class="tabs" role="tablist" aria-label="OTRA lenses">
      {#each tabs as tab, i (tab.id)}
        <button
          id={`lens-tab-${tab.id}`}
          role="tab"
          aria-selected={active === tab.id}
          aria-controls={`lens-panel-${tab.id}`}
          tabindex={active === tab.id ? 0 : -1}
          class:active={active === tab.id}
          onclick={() => (active = tab.id)}
          onkeydown={(e) => onTabKey(e, i)}
        >
          <span class="tab-no">0{i + 1}</span>
          {tab.label}
        </button>
      {/each}
    </div>

    <div class="panel-shell" data-reveal>
      {#if active === 'markets'}
        <div class="lens-panel" id="lens-panel-markets" role="tabpanel" aria-labelledby="lens-tab-markets">
          <div class="panel-copy">
            <span class="panel-kicker">Markets lens</span>
            <h3>Cross-asset movement, on one scale.</h3>
            <p>
              Compare performance, drawdown, volatility and correlation across asset classes. Sourced
              instruments keep their provider cadence; illustrative references are marked wherever they
              appear.
            </p>
            <ul class="panel-points">
              <li>Rebased cross-asset comparison</li>
              <li>Drawdown and recovery episodes</li>
              <li>Rolling volatility and correlation</li>
            </ul>
            <a class="panel-link" href="/markets">Explore markets <span aria-hidden="true">↗</span></a>
          </div>
          <div class="panel-visual">
            <div class="visual-head">
              <span>Cross-asset index · base 100</span>
              <span>Source series: recent window</span>
            </div>
            <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Recent sourced market trajectories rebased to 100">
              <g stroke="rgba(38,51,55,0.12)" stroke-width="1">
                <line x1="14" x2={W - 14} y1="38" y2="38" />
                <line x1="14" x2={W - 14} y1="86" y2="86" />
                <line x1="14" x2={W - 14} y1="134" y2="134" />
              </g>
              {#each markets as m (m.id)}
                <path d={linePath(m.points)} fill="none" stroke={m.color} stroke-width="2" stroke-linejoin="round" />
              {/each}
            </svg>
            <div class="visual-legend">
              {#each markets as m (m.id)}
                <a href={`/markets/${m.id}`}>
                  <i style={`background:${m.color}`}></i>
                  <span>{m.ticker}</span>
                  <small>{fmt(m.latest)} {m.unit} · {m.source}</small>
                </a>
              {/each}
            </div>
          </div>
        </div>
      {:else if active === 'economies'}
        <div class="lens-panel" id="lens-panel-economies" role="tabpanel" aria-labelledby="lens-tab-economies">
          <div class="panel-copy">
            <span class="panel-kicker">Economies lens</span>
            <h3>Growth, prices and policy in six economies.</h3>
            <p>
              Read each dossier through growth, inflation, policy, labour, liquidity and other dimensions.
              A high reading that is falling means something different from a low reading that is rising.
            </p>
            <ul class="panel-points">
              <li>Growth and inflation quadrant</li>
              <li>Policy transmission and credit</li>
              <li>Country DNA against its own history</li>
            </ul>
            <a class="panel-link" href="/economies">Explore economies <span aria-hidden="true">↗</span></a>
          </div>
          <div class="panel-visual">
            <div class="visual-head">
              <span>Latest growth vs inflation · % YoY</span>
              <span>Filled = both dimensions sourced</span>
            </div>
            <div class="econ-bars">
              {#each economies as e (e.id)}
                <a class="econ-row" href={`/economies/${e.id}`}>
                  <span class="econ-name">{e.name}</span>
                  <span class="econ-track">
                    {#if e.growth !== null}
                      <span
                        class="econ-bar growth"
                        class:ring={!e.growthSourced}
                        style={`width:${Math.max(2, Math.min(100, Math.abs(e.growth) * 12))}%`}
                        title={`Growth ${fmt(e.growth, 1)}% ${e.growthSourced ? '(sourced)' : '(illustrative)'}`}
                      ></span>
                    {/if}
                  </span>
                  <span class="econ-val">{e.growth !== null ? fmt(e.growth, 1) : '—'}</span>
                  <span class="econ-track">
                    {#if e.inflation !== null}
                      <span
                        class="econ-bar inflation"
                        class:ring={!e.inflationSourced}
                        style={`width:${Math.max(2, Math.min(100, Math.abs(e.inflation) * 12))}%`}
                        title={`Inflation ${fmt(e.inflation, 1)}% ${e.inflationSourced ? '(sourced)' : '(illustrative)'}`}
                      ></span>
                    {/if}
                  </span>
                  <span class="econ-val">{e.inflation !== null ? fmt(e.inflation, 1) : '—'}</span>
                </a>
              {/each}
              <div class="econ-axis">
                <span></span><span>Growth</span><span></span><span>Inflation</span><span></span>
              </div>
            </div>
          </div>
        </div>
      {:else if active === 'history'}
        <div class="lens-panel" id="lens-panel-history" role="tabpanel" aria-labelledby="lens-tab-history">
          <div class="panel-copy">
            <span class="panel-kicker">History lens</span>
            <h3>Chronoscape: where the shock began, how it travelled.</h3>
            <p>
              Follow historical crisis episodes through trigger, transmission, impact and policy response.
              {replayCount} tier-one dossiers include an interactive replay, clearly labelled as a
              reconstructed path.
            </p>
            <ul class="panel-points">
              <li>Historical crisis dossiers</li>
              <li>Causal transmission graphs</li>
              <li>Comparative historical episodes</li>
            </ul>
            <a class="panel-link" href="/world">Open Chronoscape <span aria-hidden="true">↗</span></a>
          </div>
          <div class="panel-visual">
            <div class="visual-head">
              <span>Selected episodes · 1929–2023</span>
              <span>Replays are reconstructed paths</span>
            </div>
            <div class="lens-timeline">
              {#each timelineEvents as e (e.id)}
                <a href={`/history/${e.id}`}>
                  <span class="lens-year">{e.year}</span>
                  <span class="lens-dot"></span>
                  <strong>{e.title}</strong>
                  <small>{e.type} · {e.severity}</small>
                </a>
              {/each}
            </div>
            <p class="visual-foot">
              Replay paths use authored phases and coherent illustrations. They are not observed historical
              market prices.
            </p>
          </div>
        </div>
      {:else}
        <div class="lens-panel" id="lens-panel-research" role="tabpanel" aria-labelledby="lens-tab-research">
          <div class="panel-copy">
            <span class="panel-kicker">Research lens</span>
            <h3>Ask a question. Follow the evidence.</h3>
            <p>
              Ask OTRA and the research workbench turn a financial question into a structured answer with
              charts, historical context and sources. Chat is grounded in the published snapshot, not open
              web browsing.
            </p>
            <ul class="panel-points">
              <li>Ask OTRA streaming chat</li>
              <li>Explain This at student, teacher and professional depth</li>
              <li>Evidence, sources and historical comparisons</li>
            </ul>
            <a class="panel-link" href="/research">Explore research <span aria-hidden="true">↗</span></a>
          </div>
          <div class="panel-visual">
            <div class="research-mock">
              <div class="mock-question">
                <span>ASK OTRA</span>
                <strong>{research.question}</strong>
              </div>
              <div class="mock-answer">
                <span class="mock-label">Structured answer · {research.eventTitle}</span>
                {#each research.answer as line, i (i)}
                  <p>{line}</p>
                {/each}
                <div class="mock-source">
                  <a href={research.eventHref}>Open dossier ↗</a>
                  <a href={research.sourceHref}>{research.source} ↗</a>
                </div>
              </div>
              <p class="visual-foot">
                Explain responses carry numeric-integrity checks against the snapshot. Streaming chat is
                grounded in the same evidence, with its limits stated.
              </p>
            </div>
          </div>
        </div>
      {/if}
    </div>
  </div>
</section>

<style>
  .lens-section {
    background: #ece8de;
    color: #263337;
    padding: 104px 0 108px;
    border-bottom: 1px solid #d5d3c9;
  }
  .l-wrap {
    max-width: 1320px;
    width: calc(100% - 64px);
    margin-inline: auto;
  }
  .section-intro {
    max-width: 700px;
    margin-bottom: 46px;
  }
  .kicker {
    display: block;
    font-size: 0.6875rem;
    letter-spacing: 0.16em;
    font-weight: 600;
    color: #7f2d43;
    text-transform: uppercase;
    margin-bottom: 18px;
  }
  h2 {
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: clamp(2.1rem, 3.4vw, 3.3rem);
    font-weight: 450;
    line-height: 1.06;
    letter-spacing: -0.03em;
    margin: 0 0 18px;
  }
  h2 em {
    font-style: italic;
    color: #7f2d43;
  }
  .section-intro p {
    color: #5a615e;
    font-size: 1rem;
    line-height: 1.7;
    max-width: 600px;
    margin: 0;
  }
  .tabs {
    display: flex;
    gap: 0;
    border-bottom: 1px solid #c9c5ba;
    margin-bottom: 0;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .tabs::-webkit-scrollbar {
    display: none;
  }
  .tabs button {
    appearance: none;
    background: none;
    border: 0;
    border-bottom: 2px solid transparent;
    padding: 14px 26px 14px 0;
    margin-right: 18px;
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: 1.2rem;
    color: #6c726e;
    display: inline-flex;
    align-items: baseline;
    gap: 8px;
    white-space: nowrap;
    min-height: 48px;
    transition:
      color 0.25s ease,
      border-color 0.25s ease;
  }
  .tabs button:hover {
    color: #263337;
  }
  .tabs button.active {
    color: #7f2d43;
    border-bottom-color: #7f2d43;
  }
  .tab-no {
    font-family: 'IBM Plex Sans', Arial, sans-serif;
    font-size: 0.625rem;
    letter-spacing: 0.1em;
    color: #8a8f8b;
  }
  .panel-shell {
    background: #fcfaf5;
    border: 1px solid #d5d3c9;
    border-top: 0;
    min-height: 430px;
  }
  .lens-panel {
    display: grid;
    grid-template-columns: minmax(0, 0.85fr) minmax(0, 1.15fr);
    gap: 0;
    animation: panelIn 0.45s cubic-bezier(0.2, 0.7, 0.2, 1);
  }
  @keyframes panelIn {
    from {
      opacity: 0;
      transform: translateY(8px);
    }
    to {
      opacity: 1;
      transform: none;
    }
  }
  .panel-copy {
    padding: 36px 34px 32px;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
  }
  .panel-kicker {
    font-size: 0.625rem;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    font-weight: 600;
    color: #7f2d43;
    margin-bottom: 14px;
  }
  .panel-copy h3 {
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: clamp(1.6rem, 2.2vw, 2.1rem);
    font-weight: 450;
    line-height: 1.12;
    letter-spacing: -0.02em;
    margin: 0 0 16px;
  }
  .panel-copy p {
    color: #5a615e;
    font-size: 0.875rem;
    line-height: 1.7;
    margin: 0 0 18px;
  }
  .panel-points {
    list-style: none;
    padding: 0;
    margin: 0 0 24px;
    width: 100%;
  }
  .panel-points li {
    font-size: 0.8125rem;
    padding: 9px 0 9px 18px;
    border-top: 1px solid #e2ded3;
    position: relative;
  }
  .panel-points li:last-child {
    border-bottom: 1px solid #e2ded3;
  }
  .panel-points li::before {
    content: '';
    position: absolute;
    left: 2px;
    top: 15px;
    width: 5px;
    height: 5px;
    background: #ac8d51;
    transform: rotate(45deg);
  }
  .panel-link {
    margin-top: auto;
    font-size: 0.75rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    font-weight: 600;
    color: #7f2d43;
    border-bottom: 1px solid rgba(127, 45, 67, 0.35);
    padding-bottom: 4px;
  }
  .panel-link span {
    margin-left: 4px;
  }
  .panel-visual {
    border-left: 1px solid #d5d3c9;
    padding: 32px 30px 28px;
    min-width: 0;
    display: flex;
    flex-direction: column;
    justify-content: center;
  }
  .visual-head {
    display: flex;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    font-size: 0.625rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #7b817d;
    margin-bottom: 14px;
  }
  .panel-visual svg {
    display: block;
    width: 100%;
    height: auto;
  }
  .visual-legend {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px 16px;
    margin-top: 14px;
    border-top: 1px solid #e2ded3;
    padding-top: 12px;
  }
  .visual-legend a {
    display: flex;
    align-items: center;
    gap: 7px;
    font-size: 0.695rem;
    color: #263337;
  }
  .visual-legend i {
    width: 12px;
    height: 2px;
    flex: none;
  }
  .visual-legend small {
    color: #7b817d;
    margin-left: auto;
    font-size: 0.625rem;
  }
  .econ-bars {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-top: 6px;
  }
  .econ-row {
    display: grid;
    grid-template-columns: 86px minmax(0, 1fr) 42px minmax(0, 1fr) 42px;
    align-items: center;
    gap: 8px;
    font-size: 0.75rem;
    color: #263337;
    padding: 4px 0;
  }
  .econ-name {
    font-size: 0.6875rem;
    color: #5a615e;
  }
  .econ-track {
    height: 8px;
    background: #ece8de;
    display: block;
  }
  .econ-bar {
    display: block;
    height: 100%;
  }
  .econ-bar.growth {
    background: #7f2d43;
  }
  .econ-bar.inflation {
    background: #ac8d51;
  }
  .econ-bar.ring {
    background: transparent;
    border: 1.5px solid #ac8d51;
    height: 8px;
  }
  .econ-val {
    text-align: right;
    font-variant-numeric: tabular-nums;
    font-size: 0.6875rem;
  }
  .econ-axis {
    display: grid;
    grid-template-columns: 86px minmax(0, 1fr) 42px minmax(0, 1fr) 42px;
    gap: 8px;
    font-size: 0.5625rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #7b817d;
    margin-top: 4px;
  }
  .lens-timeline {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0 22px;
    margin-top: 4px;
  }
  .lens-timeline a {
    display: grid;
    grid-template-columns: 44px 10px minmax(0, 1fr);
    grid-template-rows: auto auto;
    column-gap: 8px;
    padding: 10px 0;
    border-bottom: 1px solid #e2ded3;
    font-size: 0.75rem;
    color: #263337;
  }
  .lens-year {
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: 1rem;
    color: #7f2d43;
    grid-row: 1 / 3;
  }
  .lens-dot {
    width: 7px;
    height: 7px;
    background: #ac8d51;
    border-radius: 50%;
    margin-top: 3px;
    grid-row: 1 / 3;
  }
  .lens-timeline strong {
    font-weight: 500;
    line-height: 1.3;
  }
  .lens-timeline small {
    color: #7b817d;
    font-size: 0.625rem;
    margin-top: 2px;
  }
  .visual-foot {
    font-size: 0.6875rem;
    line-height: 1.55;
    color: #7b817d;
    margin: 14px 0 0;
  }
  .research-mock {
    border: 1px solid #d5d3c9;
  }
  .mock-question {
    padding: 16px 18px;
    border-bottom: 1px solid #d5d3c9;
    background: #f4f1e9;
  }
  .mock-question span {
    display: block;
    font-size: 0.5625rem;
    letter-spacing: 0.14em;
    color: #7f2d43;
    font-weight: 600;
    margin-bottom: 6px;
  }
  .mock-question strong {
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: 1.15rem;
    font-weight: 450;
    line-height: 1.25;
  }
  .mock-answer {
    padding: 16px 18px;
  }
  .mock-label {
    display: block;
    font-size: 0.625rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #7b817d;
    margin-bottom: 10px;
  }
  .mock-answer p {
    font-size: 0.75rem;
    line-height: 1.55;
    color: #454b50;
    margin: 0 0 7px;
    padding-left: 12px;
    border-left: 2px solid #e2ded3;
  }
  .mock-source {
    display: flex;
    gap: 16px;
    flex-wrap: wrap;
    margin-top: 12px;
  }
  .mock-source a {
    font-size: 0.6875rem;
    color: #7f2d43;
    border-bottom: 1px solid rgba(127, 45, 67, 0.3);
    padding-bottom: 2px;
  }
  .research-mock .visual-foot {
    padding: 12px 18px;
    margin: 0;
    border-top: 1px solid #d5d3c9;
    background: #f4f1e9;
  }
  @media (max-width: 1000px) {
    .lens-panel {
      grid-template-columns: 1fr;
    }
    .panel-copy {
      padding: 28px 24px 22px;
    }
    .panel-visual {
      border-left: 0;
      border-top: 1px solid #d5d3c9;
      padding: 24px 24px 22px;
    }
    .panel-shell {
      min-height: 0;
    }
  }
  @media (max-width: 720px) {
    .lens-section {
      padding: 70px 0 76px;
    }
    .l-wrap {
      width: calc(100% - 36px);
    }
    .tabs button {
      padding: 12px 16px 12px 0;
      margin-right: 10px;
      font-size: 1.05rem;
    }
    .panel-copy {
      padding: 24px 18px 18px;
    }
    .panel-visual {
      padding: 20px 16px 18px;
    }
    .visual-legend {
      grid-template-columns: 1fr;
    }
    .econ-row,
    .econ-axis {
      grid-template-columns: 66px minmax(0, 1fr) 34px minmax(0, 1fr) 34px;
      gap: 5px;
    }
    .lens-timeline {
      grid-template-columns: 1fr;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .lens-panel {
      animation: none;
    }
  }
</style>
