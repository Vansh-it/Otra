<script lang="ts">
  import { context } from '../../services/context';
  import { fmt } from '../../calculations';
  import { signals } from '../../data/editorial';
  import { signalReading } from '../../services/signals';
  // The three featured conditions are a fixed editorial selection, so the
  // component derives them on the client rather than receiving every point
  // of their input series inline. The scalars come from `signalReading`, which
  // adopts the published pipeline reading when the snapshot carries one, so
  // this preview can never disagree with the signal desk it links to.
  const FEATURED = ['restrictive-rates', 'credit-expansion', 'housing-contraction'];
  $: rows = signals
    .filter((s) => FEATURED.includes(s.id))
    .map((signal) => ({ signal, reading: signalReading(signal, $context) }));
</script>

<section class="signal-band" aria-label="Selected macro conditions">
  <div>
    <span class="eyebrow">Conditions to watch</span>
    <h3>The signal desk</h3>
    <a class="text-link" href="/signals">Open monitor →</a>
    <p class="note">{$context.date}</p>
  </div>
  {#each rows as r (r.signal.id)}
    <div>
      <a href={'/signals/' + r.signal.id}><strong>{r.signal.name} ↗</strong></a>
      <p>{fmt(r.reading.value, 1)} {r.signal.unit} · {r.reading.status}</p>
      <p class="note">
        {r.reading.direction === 'Unavailable' ? '—' : r.reading.direction} · {r.reading.duration}
        active {r.reading.periodUnit}<br />{r.reading.value === undefined
          ? 'No published observation'
          : fmt(r.reading.strength, 0) + '/100 directional percentile'}
      </p>
      <div class="signal-links">
        <a href={'/economies/' + r.signal.economy}>{r.signal.economy.replaceAll('-', ' ')}</a><a
          href={'/markets/' + r.signal.market}>{r.signal.market.toUpperCase()} ↗</a
        >
      </div>
    </div>{/each}
</section>

<style>
  .signal-links {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    font-size: 0.75rem;
    text-transform: capitalize;
  }
  .signal-links a {
    text-decoration: underline;
    text-underline-offset: 3px;
  }
  .signal-band .note {
    font-size: 0.75rem;
    margin-bottom: 9px;
  }
</style>
