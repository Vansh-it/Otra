<script lang="ts">
  // ViewportPreview — renders a single route at a selectable set of viewport widths.
  // Used on the /showcase page to demonstrate how OTRA surfaces respond at each breakpoint.
  // When `route` changes, the iframe navigates to that route. When `width` changes,
  // the iframe element resizes so the page's own responsive CSS takes effect.

  interface Props {
    /** Route to display in the preview (must start with `/`) */
    route?: string;
    /** Set of widths (px) offered as options */
    widths?: number[];
    /** Initial width selected on mount */
    initialWidth?: number;
  }

  let {
    route = '/',
    widths = [1440, 1280, 1024, 768, 430, 390, 360],
    initialWidth = 390,
  }: Props = {};

  let width = initialWidth;

  function labelFor(w: number): string {
    if (w >= 1440) return `${w}+ (desktop)`;
    if (w === 1280) return `${w} (laptop)`;
    if (w === 1024) return `${w} (tablet landscape)`;
    if (w === 768) return `${w} (tablet portrait)`;
    if (w === 430) return `${w} (large phone)`;
    if (w === 390) return `${w} (phone)`;
    if (w === 360) return `${w} (small phone)`;
    return `${w}px`;
  }

  // Re-key the iframe whenever route or width changes so the page reloads at the new size.
  $: iframeSrc = route + `?vpw=${width}`;
</script>

<div class="vp-root">
  <div class="vp-controls">
    <label class="vp-route">
      <span>Surface</span>
      <select bind:value={route} aria-label="Product surface">
        <option value="/">Observatory</option>
        <option value="/markets">Markets</option>
        <option value="/economies">Economies</option>
        <option value="/world">Chronoscape</option>
        <option value="/times">Times</option>
        <option value="/compare">Compare</option>
        <option value="/signals">Signals</option>
        <option value="/labs">Labs</option>
        <option value="/research">Research</option>
      </select>
    </label>
    <label class="vp-width">
      <span>Viewport</span>
      <select bind:value={width} aria-label="Viewport width">
        {#each widths as w (w)}
          <option value={w}>{labelFor(w)}</option>
        {/each}
      </select>
    </label>
    <a class="button" href={route} target="_blank" rel="noopener noreferrer">Open full page ↗</a>
  </div>

  <p class="note">
    A working view of OTRA at different screen widths. Use the preview to inspect navigation, reading and
    analytical controls at each breakpoint.
  </p>

  <div class="frame-scroll">
    <div class="frame-label">{labelFor(width)}</div>
    <iframe
      src={iframeSrc}
      title="OTRA responsive preview"
      style:width={width + 'px'}
      width={width}
      height="960"
    ></iframe>
  </div>
</div>

<style>
  .vp-controls {
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
    align-items: flex-end;
    margin: 24px 0;
  }
  .vp-controls label {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 0.75rem;
    color: var(--muted);
    min-width: 140px;
  }
  .vp-controls select {
    font-size: 0.8125rem;
    min-height: 38px;
  }
  .vp-controls .button {
    margin-left: auto;
  }
  .note {
    font-size: 0.8125rem;
    color: var(--muted);
    line-height: 1.6;
  }
  .frame-scroll {
    overflow-x: auto;
    border: 1px solid var(--line);
    background: #dddcd4;
    padding: 20px;
    max-width: 100%;
    margin-top: 16px;
  }
  .frame-label {
    font-size: 0.75rem;
    color: var(--muted);
    margin-bottom: 8px;
  }
  iframe {
    display: block;
    border: 1px solid var(--line);
    max-width: none;
    margin: 0 auto;
    background: var(--paper);
    border-radius: 2px;
  }
</style>
