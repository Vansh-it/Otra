<script lang="ts">
  import type { Point, Signal } from '../../types';
  import { context } from '../../services/context';
  import { available, classify, percentile, fmt } from '../../calculations';
  export let entries: { signal: Signal; points: Point[] }[];
  $: rows = entries.map(({ signal, points }) => {
    const p = available(points, $context),
      v = p.map((p) => p.value),
      last = v.at(-1);
    const rank = last === undefined ? 0 : percentile(v, last);
    let duration = 0;
    for (let i = v.length - 1; i >= 0 && classify(v[i], signal.threshold, signal.operator) === 'Active'; i--)
      duration++;
    return {
      signal,
      last,
      duration,
      status: last === undefined ? 'Unavailable' : classify(last, signal.threshold, signal.operator),
      strength: signal.operator === 'below' ? 100 - rank : rank,
      direction: v.length < 2 ? '—' : v.at(-1)! > v.at(-2)! ? 'Rising' : 'Falling',
    };
  });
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
      <p>{fmt(r.last, 1)} {r.signal.unit} · {r.status}</p>
      <p class="note">
        {r.direction} · {r.duration} active months<br />{r.last === undefined
          ? 'No available history'
          : fmt(r.strength, 0) + '/100 directional percentile'}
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
