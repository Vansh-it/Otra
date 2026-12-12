<script lang="ts">
  import WorldMap from '../maps/WorldMap.svelte';
  import CausalGraph from './CausalGraph.svelte';
  import type { Crisis } from '../../types';
  import { context } from '../../services/context';
  import { dateLabel } from '../../calculations';
  import { editions } from '../../data/editorial';
  export let events: Crisis[];
  // Deep link support: /world?event=<id> must win over the default selection.
  // Read synchronously at init so the reactive fallback below cannot override it.
  const deepLinkedEvent =
    typeof location !== 'undefined'
      ? new URLSearchParams(location.search).get('event')
      : null;
  let selected =
    deepLinkedEvent && events.some((e) => e.id === deepLinkedEvent)
      ? deepLinkedEvent
      : 'global-financial-crisis';
  let region = 'All';
  let category = 'All';
  let severity = 'All';
  const firstEventYear = events.length
    ? Math.min(...events.map((event) => Number(event.start.slice(0, 4))))
    : 1900;
  const lastEventYear = events.length
    ? Math.max(...events.map((event) => Number(event.start.slice(0, 4))))
    : new Date().getUTCFullYear();
  let after = firstEventYear;
  let before = lastEventYear;
  let transmission = false;
  let economy = 'All';
  let market = 'All';
  let policy = 'All';
  function policyCategory(id: string) {
    return ['oil-shock', 'great-inflation', 'volcker-shock', 'inflation-cycle'].includes(id)
      ? 'Inflation response'
      : ['japan-bubble', 'eurozone-debt'].includes(id)
        ? 'Balance-sheet repair'
        : 'Liquidity support';
  }
  $: filtered = events
    .filter(
      (e) =>
        Number(e.start.slice(0, 4)) >= after &&
        Number(e.start.slice(0, 4)) <= before &&
        (region === 'All' || e.region === region) &&
        (category === 'All' || e.type === category) &&
        (severity === 'All' || e.severity === severity) &&
        (economy === 'All' || e.economies.includes(economy)) &&
        (market === 'All' || e.markets.includes(market)) &&
        (policy === 'All' || policyCategory(e.id) === policy) &&
        ($context.mode === 'later' || e.start <= $context.date),
    )
    .sort((a, b) => a.start.localeCompare(b.start));
  $: if (filtered.length && !filtered.some((e) => e.id === selected)) selected = filtered[0].id;
  $: event = filtered.find((e) => e.id === selected);
  function reset() {
    region = category = severity = economy = market = policy = 'All';
    after = firstEventYear;
    before = lastEventYear;
  }
  // Economies and markets that actually appear in the historical archive.
  const economyOptions = [...new Set(events.flatMap((e) => e.economies))].sort();
  const marketOptions = [...new Set(events.flatMap((e) => e.markets))].sort();
</script>

<div class="filters">
  <label
    >Region<select bind:value={region}
      ><option>All</option><option>Global</option><option>Americas</option><option>Europe</option><option
        >Asia</option
      ></select
    ></label
  ><label
    >Event type<select bind:value={category}
      ><option>All</option>{#each [...new Set(events.map((e) => e.type))] as type (type)}<option
          >{type}</option
        >{/each}</select
    ></label
  ><label
    >Severity<select bind:value={severity}
      ><option>All</option><option>Systemic</option><option>High</option></select
    ></label
  ><label>From year<input type="number" bind:value={after} min={firstEventYear} max={before} /></label><label
    >Through year<input type="number" bind:value={before} min={after} max={lastEventYear} /></label
  ><button class="button" onclick={reset}>Reset</button>
</div>
<details>
  <summary>Economy and market filters</summary>
  <div class="filters">
    <label
      >Policy category<select bind:value={policy}
        ><option>All</option><option>Inflation response</option><option>Balance-sheet repair</option><option
          >Liquidity support</option
        ></select
      ></label
    >
    <label
      >Affected economy<select bind:value={economy}
        ><option>All</option>{#each economyOptions as id (id)}<option value={id}
            >{id.replaceAll('-', ' ')}</option
          >{/each}</select
      ></label
    ><label
      >Affected market<select bind:value={market}
        ><option>All</option>{#each marketOptions as id (id)}<option value={id}>{id.toUpperCase()}</option
        >{/each}</select
      ></label
    >
  </div>
</details>
<div class="chronoscape">
  <div>
    <WorldMap events={filtered} {selected} {transmission} onselect={(id) => (selected = id)} />
    <div class="timeline-track" aria-label="Historical event timeline">
      {#each filtered as e (e.id)}<button
          class:chosen={e.id === selected}
          onclick={() => (selected = e.id)}
          aria-pressed={e.id === selected}
          ><span>{e.start.slice(0, 4)}</span><i></i><small>{e.title}</small></button
        >{/each}
    </div>
  </div>
  <aside class="event-inspector" aria-live="polite">
    {#if event}<div class="section-head">
        <span class="eyebrow accent">Event dossier</span><span class="tag">{event.severity}</span>
      </div>
      <h2>{event.title}</h2>
      <p class="event-date">{dateLabel(event.start)} · {event.region}</p>
      <p data-hindsight>{event.summary}</p>
      <p class="then-only note">
        Retrospective interpretation is hidden. The event index and reconstruction frames are filtered to your
        selected date.
      </p>
      <dl data-hindsight>
        <dt>Trigger</dt>
        <dd>{event.trigger}</dd>
        <dt>Transmission</dt>
        <dd>{event.channel}</dd>
        <dt>Policy response</dt>
        <dd>{event.policy}</dd>
      </dl>
      <label class="layer-toggle"
        ><input type="checkbox" bind:checked={transmission} /> Show transmission routes</label
      >
      <p class="note">Routes are schematic connections, not measured capital flows.</p>
      <div class="affected-links" data-hindsight>
        <strong>Affected markets & economies</strong>
        <div>
          {#each event.markets as id (id)}<a href={'/markets/' + id}>{id.toUpperCase()} ↗</a
            >{/each}{#each event.economies as id (id)}<a href={'/economies/' + id}
              >{id.replaceAll('-', ' ')} ↗</a
            >{/each}
        </div>
        <a href="/compare">Compare a historical analogue →</a
        >{#each editions.filter((e) => e.event === event.id) as edition (edition.id)}<a
            href={'/times/' + edition.id}>Times: {edition.name} ↗</a
          >{/each}<a href="/sources#fed-history">Historical sources ↗</a>
      </div>
      <div class="button-row">
        <a class="button primary" href={'/history/' + event.id}>Read the dossier →</a>{#if event.tier === 1}<a
            class="button"
            href={'/history/' + event.id + '/replay'}>Replay ↗</a
          >{/if}
      </div>{:else}<h2>No events match.</h2>
      <p>Widen the date range or reset the filters to restore the historical index.</p>
      <button class="button" onclick={reset}>Reset filters</button>{/if}
  </aside>
</div>
{#if event}<section class="section" data-hindsight>
    <div class="section-head">
      <div>
        <span class="eyebrow muted">The transmission map</span>
        <h2>From trigger to consequence.</h2>
      </div>
      <a href="/compare">Compare episodes ↗</a>
    </div>
    <CausalGraph {event} />
  </section>{/if}
<details>
  <summary>Accessible event index · {filtered.length} events</summary>
  <ul class="event-index">
    {#each filtered as e (e.id)}<li>
        <button onclick={() => (selected = e.id)}>{e.start} — {e.title}</button><a href={'/history/' + e.id}
          >Dossier ↗</a
        >
      </li>{/each}
  </ul>
</details>

<style>
  .affected-links {
    font-size: 0.8125rem;
    display: flex;
    flex-direction: column;
    gap: 12px;
    margin: 20px 0;
  }
  .affected-links > div {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
  }
  .affected-links a {
    text-transform: capitalize;
    text-decoration: underline;
    text-underline-offset: 3px;
  }
  .chronoscape {
    display: grid;
    grid-template-columns: minmax(0, 2.1fr) minmax(280px, 1fr);
    gap: 30px;
    padding-top: 20px;
  }
  .chronoscape > div {
    min-width: 0;
  }
  .event-inspector {
    border-top: 3px solid var(--accent);
    padding-top: 20px;
  }
  .event-inspector h2 {
    font-size: 2rem;
    margin: 20px 0 10px;
  }
  .event-date {
    font-size: 0.75rem;
    color: var(--muted);
  }
  .event-inspector p {
    font-size: 0.875rem;
  }
  .event-inspector dl {
    font-size: 0.8125rem;
    line-height: 1.6;
  }
  .event-inspector dt {
    font-weight: 600;
    margin: 17px 0 5px;
  }
  .event-inspector dd {
    margin: 0;
    color: var(--muted);
  }
  .layer-toggle {
    flex-direction: row;
    align-items: center;
    margin-top: 18px;
  }
  .layer-toggle input {
    min-height: auto;
    accent-color: var(--accent);
  }
  .timeline-track {
    display: flex;
    gap: 0;
    overflow-x: auto;
    scroll-snap-type: x mandatory;
    padding: 16px 0;
  }
  .timeline-track button {
    min-width: 125px;
    max-width: 140px;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    text-align: left;
    scroll-snap-align: start;
    padding: 0 12px 0 0;
  }
  .timeline-track span {
    font-family: var(--serif);
    font-size: 1.5rem;
    color: var(--muted);
  }
  .timeline-track i {
    height: 12px;
    width: 100%;
    border-top: 1px solid var(--line);
    margin-top: 12px;
    position: relative;
  }
  .timeline-track i:before {
    content: '';
    position: absolute;
    left: 0;
    top: -4px;
    border-radius: 50%;
    background: var(--line);
    height: 7px;
    width: 7px;
  }
  .timeline-track .chosen i:before {
    background: var(--accent);
    width: 9px;
    height: 9px;
  }
  .timeline-track .chosen span {
    color: var(--accent);
  }
  .timeline-track small {
    font-size: 0.6875rem;
    line-height: 1.4;
    max-width: 110px;
  }
  .event-index {
    padding: 0;
    list-style: none;
  }
  .event-index li {
    display: flex;
    justify-content: space-between;
    gap: 20px;
    font-size: 0.8125rem;
    border-bottom: 1px solid var(--line);
  }
  .event-index button {
    text-align: left;
  }
  .event-index a {
    white-space: nowrap;
    align-self: center;
  }
  @media (max-width: 900px) {
    .chronoscape {
      grid-template-columns: 1fr;
    }
    .event-inspector {
      display: block;
    }
    .timeline-track {
      padding-bottom: 22px;
    }
    .event-inspector dl {
      columns: 2;
      column-gap: 30px;
    }
  }
  @media (max-width: 600px) {
    .event-inspector dl {
      columns: auto;
    }
    .filters input {
      width: 100%;
    }
  }
</style>
