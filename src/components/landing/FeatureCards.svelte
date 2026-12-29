<script lang="ts">
  interface MarketRow {
    id: string;
    name: string;
    ticker: string;
    color: string;
    unit: string;
    latest: number;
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
  interface SignalRow {
    id: string;
    name: string;
    economy: string;
    status: string;
    available: boolean;
    strength: number | null;
    duration: number;
    unit: string;
    threshold: number | null;
    operator: string;
  }

  export let markets: MarketRow[] = [];
  export let illustrative: string[] = [];
  export let economies: EconomyRow[] = [];
  export let signals: SignalRow[] = [];
  export let signalSummary = { total: 0, available: 0, unavailable: 0 };

  const W = 280;
  const H = 110;

  function linePath(values: number[]) {
    if (values.length < 2) return '';
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    return values
      .map((v, i) => {
        const x = (i / (values.length - 1)) * W;
        const y = H - 10 - ((v - min) / span) * (H - 26);
        return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(' ');
  }

  function fmt(v: number, d = 2) {
    return new Intl.NumberFormat('en-US', { maximumFractionDigits: d, minimumFractionDigits: d }).format(v);
  }

  const quad = (() => {
    const rows = economies.filter((e) => e.growth !== null && e.inflation !== null);
    if (!rows.length) return { dots: [] as { x: number; y: number; r: number; row: EconomyRow }[] };
    const gs = rows.map((r) => r.growth as number);
    const is = rows.map((r) => r.inflation as number);
    const gMin = Math.min(...gs) - 1;
    const gMax = Math.max(...gs) + 1;
    const iMin = Math.min(0, ...is) - 0.5;
    const iMax = Math.max(...is) + 0.5;
    return {
      dots: rows.map((row) => ({
        row,
        x: ((row.growth! - gMin) / (gMax - gMin)) * 180 + 36,
        y: 96 - ((row.inflation! - iMin) / (iMax - iMin)) * 78,
        r: 4,
      })),
    };
  })();
</script>

<section class="feature-section" id="platform" aria-label="One platform, multiple intelligence layers">
  <div class="l-wrap">
    <div class="section-intro" data-reveal>
      <span class="kicker">01 / The platform</span>
      <h2>One platform.<br /><em>Multiple intelligence layers.</em></h2>
      <p>
        OTRA brings markets, economies, conditions and history into one research environment. Each layer
        can be inspected on its own, then read against the others.
      </p>
    </div>

    <div class="feature-grid">
      <a class="feature-card" href="/markets" data-reveal>
        <div class="card-top">
          <span class="card-index">01 / Markets</span>
          <span class="card-tag">Sourced + illustrative</span>
        </div>
        <h3>See the markets as a connected system.</h3>
        <p>
          Explore cross-asset instruments, performance, volatility, drawdowns and correlations across
          global financial markets.
        </p>
        <div class="card-visual market-visual" aria-hidden="true">
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none">
            <g stroke="rgba(38,51,55,0.12)" stroke-width="1">
              <line x1="0" y1="28" x2={W} y2="28" />
              <line x1="0" y1="58" x2={W} y2="58" />
              <line x1="0" y1="88" x2={W} y2="88" />
              <line x1="70" y1="0" x2="70" y2={H} />
              <line x1="140" y1="0" x2="140" y2={H} />
              <line x1="210" y1="0" x2="210" y2={H} />
            </g>
            {#each markets.slice(0, 3) as m, i (m.id)}
              <path
                d={linePath(m.points)}
                fill="none"
                stroke={m.color}
                stroke-width={i === 0 ? 2 : 1.5}
                stroke-linecap="round"
                stroke-linejoin="round"
                class="spark-path"
                style={`--delay:${i * 120}ms`}
              />
            {/each}
          </svg>
          <div class="mini-legend">
            {#each markets.slice(0, 3) as m (m.id)}
              <span><i style={`background:${m.color}`}></i>{m.ticker} <small>{m.source}</small></span>
            {/each}
          </div>
        </div>
        <div class="asset-list">
          {#each ['Equity', 'Commodity', 'FX', 'Digital assets', 'Rates'] as item (item)}
            <span>{item}</span>
          {/each}
        </div>
        {#if illustrative.length}
          <p class="card-footnote">
            Sourced instruments carry provider observations. Illustrative references: {illustrative.join(', ')}.
          </p>
        {/if}
        <span class="card-action">Open markets <b aria-hidden="true">↗</b></span>
      </a>

      <a class="feature-card" href="/economies" data-reveal>
        <div class="card-top">
          <span class="card-index">02 / Economies</span>
          <span class="card-tag">Six dossiers</span>
        </div>
        <h3>Understand the economic forces behind markets.</h3>
        <p>
          Explore the changing economic conditions of six major economies through growth, inflation,
          monetary policy, labour, credit and other dimensions.
        </p>
        <div class="card-visual economy-visual" aria-hidden="true">
          <svg viewBox="0 0 260 108" preserveAspectRatio="xMidYMid meet">
            <g stroke="rgba(38,51,55,0.14)" stroke-width="1">
              <line x1="36" y1="8" x2="36" y2="98" />
              <line x1="36" y1="98" x2="236" y2="98" />
              <line x1="36" y1="52" x2="236" y2="52" stroke-dasharray="2 4" />
              <line x1="136" y1="8" x2="136" y2="98" stroke-dasharray="2 4" />
            </g>
            {#each quad.dots as d (d.row.id)}
              <g class="quad-dot">
                <circle
                  cx={d.x}
                  cy={d.y}
                  r={d.r}
                  fill={d.row.growthSourced && d.row.inflationSourced ? '#7f2d43' : 'none'}
                  stroke={d.row.growthSourced && d.row.inflationSourced ? '#7f2d43' : '#ac8d51'}
                  stroke-width="1.5"
                >
                  <title>{d.row.name}: growth {d.row.growth?.toFixed(1)}%, inflation {d.row.inflation?.toFixed(1)}%</title>
                </circle>
                <text x={d.x + 7} y={d.y + 3} font-size="7.5" fill="#263337">{d.row.code}</text>
              </g>
            {/each}
            <text x="40" y="16" font-size="6.5" fill="#6c726e">INFLATION ↑</text>
            <text x="160" y="105" font-size="6.5" fill="#6c726e">GROWTH →</text>
          </svg>
          <div class="mini-legend">
            <span><i class="dot-solid"></i>Both sourced</span>
            <span><i class="dot-ring"></i>Mixed / illustrative dimension</span>
          </div>
        </div>
        <div class="asset-list">
          {#each economies as e (e.id)}
            <span>{e.name}</span>
          {/each}
        </div>
        <span class="card-action">Open economies <b aria-hidden="true">↗</b></span>
      </a>

      <a class="feature-card" href="/signals" data-reveal>
        <div class="card-top">
          <span class="card-index">03 / Signals</span>
          <span class="card-tag">{signalSummary.available} active conditions · {signalSummary.unavailable} unavailable</span>
        </div>
        <h3>Find the conditions shaping the bigger picture.</h3>
        <p>
          Explore macroeconomic conditions through structured signals, thresholds, strength, duration and
          their underlying evidence.
        </p>
        <div class="card-visual signal-visual" aria-hidden="true">
          {#each signals as s (s.id)}
            <div class="signal-row" class:unavailable={!s.available}>
              <div class="signal-head">
                <span class="signal-name">{s.name}</span>
                <span class="signal-state">{s.status}</span>
              </div>
              <div class="signal-track">
                <span
                  class="signal-fill"
                  style={`width:${s.available ? Math.max(4, Math.min(100, s.strength ?? 0)) : 0}%`}
                ></span>
                <span class="signal-threshold"></span>
              </div>
              <div class="signal-meta">
                {#if s.available}
                  strength {fmt(s.strength ?? 0, 0)}/100 · {s.duration} observed · threshold {s.operator} {s.threshold}{s.unit}
                {:else}
                  Unavailable · no published observation · never zero-filled
                {/if}
              </div>
            </div>
          {/each}
        </div>
        <div class="asset-list">
          {#each ['Threshold', 'Strength', 'Duration', 'Evidence'] as item (item)}
            <span>{item}</span>
          {/each}
        </div>
        <span class="card-action">Open signals <b aria-hidden="true">↗</b></span>
      </a>
    </div>
  </div>
</section>

<style>
  .feature-section {
    background: #f4f1e9;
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
    max-width: 720px;
    margin-bottom: 52px;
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
  .feature-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 20px;
    align-items: stretch;
  }
  .feature-card {
    display: flex;
    flex-direction: column;
    background: #fcfaf5;
    border: 1px solid #d5d3c9;
    padding: 28px 26px 24px;
    color: inherit;
    transition:
      transform 0.35s cubic-bezier(0.2, 0.7, 0.2, 1),
      border-color 0.35s ease,
      box-shadow 0.35s ease;
    min-width: 0;
  }
  .feature-card:hover {
    transform: translateY(-4px);
    border-color: #b9a27b;
    box-shadow: 0 14px 34px rgba(38, 51, 55, 0.09);
    color: inherit;
  }
  .card-top {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 10px;
    margin-bottom: 22px;
  }
  .card-index {
    font-size: 0.6875rem;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    font-weight: 600;
    color: #7f2d43;
  }
  .card-tag {
    font-size: 0.625rem;
    color: #6c726e;
    text-align: right;
    line-height: 1.35;
  }
  h3 {
    font-family: 'Newsreader Variable', Georgia, serif;
    font-size: clamp(1.45rem, 2vw, 1.85rem);
    font-weight: 450;
    line-height: 1.14;
    letter-spacing: -0.02em;
    margin: 0 0 14px;
  }
  .feature-card > p {
    color: #5a615e;
    font-size: 0.875rem;
    line-height: 1.65;
    margin: 0 0 22px;
    min-height: 72px;
  }
  .card-visual {
    border-top: 1px solid #d5d3c9;
    border-bottom: 1px solid #d5d3c9;
    padding: 16px 0 12px;
    margin-bottom: 18px;
  }
  .market-visual svg {
    display: block;
    width: 100%;
    height: 118px;
    overflow: visible;
  }
  .spark-path {
    stroke-dasharray: 460;
    stroke-dashoffset: 460;
    animation: drawline 1.8s ease forwards;
    animation-delay: var(--delay, 0ms);
  }
  .feature-card:hover .spark-path {
    stroke-width: 2.4;
  }
  @keyframes drawline {
    to {
      stroke-dashoffset: 0;
    }
  }
  .mini-legend {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 16px;
    margin-top: 10px;
    font-size: 0.6875rem;
    color: #5a615e;
  }
  .mini-legend span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .mini-legend i {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
  }
  .mini-legend small {
    color: #8a8f8b;
  }
  .dot-solid {
    background: #7f2d43;
  }
  .dot-ring {
    border: 1.5px solid #ac8d51;
  }
  .economy-visual svg {
    display: block;
    width: 100%;
    height: 120px;
  }
  .quad-dot {
    transition: transform 0.3s ease;
  }
  .feature-card:hover .quad-dot circle {
    filter: drop-shadow(0 0 3px rgba(127, 45, 67, 0.45));
  }
  .signal-visual {
    display: flex;
    flex-direction: column;
    gap: 10px;
    max-height: 250px;
    overflow: hidden;
  }
  .signal-row {
    font-size: 0.6875rem;
  }
  .signal-head {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    color: #263337;
    margin-bottom: 4px;
  }
  .signal-state {
    color: #376e5e;
    font-weight: 500;
  }
  .signal-row.unavailable .signal-state {
    color: #8a8f8b;
  }
  .signal-track {
    position: relative;
    height: 4px;
    background: #e5e1d7;
  }
  .signal-fill {
    display: block;
    height: 100%;
    background: linear-gradient(90deg, #7f2d43, #ac8d51);
    transition: width 0.5s ease;
  }
  .signal-threshold {
    position: absolute;
    top: -2px;
    left: 50%;
    width: 1px;
    height: 8px;
    background: #263337;
    opacity: 0.45;
  }
  .signal-meta {
    color: #7b817d;
    margin-top: 3px;
    font-size: 0.625rem;
  }
  .signal-row.unavailable .signal-fill {
    background: transparent;
  }
  .asset-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 18px;
  }
  .asset-list span {
    font-size: 0.625rem;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    border: 1px solid #d5d3c9;
    padding: 4px 7px;
    color: #5a615e;
  }
  .card-footnote {
    font-size: 0.6875rem;
    color: #7b817d;
    line-height: 1.5;
    margin: 0 0 16px;
    min-height: 0 !important;
  }
  .card-action {
    margin-top: auto;
    padding-top: 16px;
    border-top: 1px solid #e2ded3;
    font-size: 0.75rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    font-weight: 600;
    color: #7f2d43;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .card-action b {
    font-weight: 400;
    transition: transform 0.3s ease;
  }
  .feature-card:hover .card-action b {
    transform: translate(3px, -3px);
  }
  @media (max-width: 1080px) {
    .feature-grid {
      grid-template-columns: 1fr;
      gap: 16px;
    }
    .feature-card > p {
      min-height: 0;
    }
    .signal-visual {
      max-height: none;
    }
  }
  @media (max-width: 720px) {
    .feature-section {
      padding: 70px 0 76px;
    }
    .l-wrap {
      width: calc(100% - 36px);
    }
    .feature-card {
      padding: 22px 18px 20px;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .spark-path {
      stroke-dashoffset: 0;
      animation: none;
    }
    .feature-card,
    .feature-card:hover {
      transform: none;
    }
  }
</style>
