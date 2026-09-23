<script lang="ts">
  import { explanationDepth, setDepth } from '../../services/explanations';
  import type { ExplanationDepth } from '../../types/explanations';
  const options: { id: ExplanationDepth; label: string }[] = [
    { id: 'simple', label: 'Simple' },
    { id: 'student', label: 'Student' },
    { id: 'analyst', label: 'Analyst' },
  ];
</script>

<div class="depth-selector" role="radiogroup" aria-label="Explanation depth">
  {#each options as o (o.id)}
    <button
      role="radio"
      aria-checked={$explanationDepth === o.id}
      class:selected={$explanationDepth === o.id}
      onclick={() => setDepth(o.id)}
    >
      {o.label}
    </button>
  {/each}
</div>

<style>
  .depth-selector {
    display: inline-flex;
    border: 1px solid var(--line);
    border-radius: 3px;
    overflow: hidden;
  }
  .depth-selector > button {
    font-size: 0.75rem;
    font-weight: 600;
    padding: 8px 14px;
    min-height: 36px;
    color: var(--muted);
    background: var(--surface);
  }
  .depth-selector > button + button {
    border-left: 1px solid var(--line);
  }
  .depth-selector > button.selected {
    background: var(--accent);
    color: #fff;
  }
</style>
