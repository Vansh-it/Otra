<script lang="ts">
  import { explanationDepth, setDepth } from '../../services/explanations';
  import type { ExplanationDepth } from '../../types/explanations';
  const options: { id: ExplanationDepth; label: string; title: string }[] = [
    { id: 'student', label: 'Student', title: 'Plain definitions, analogies and a takeaway' },
    { id: 'simple', label: 'Teacher', title: 'A structured lesson with an example and a check question' },
    { id: 'analyst', label: 'Professional', title: 'Quantitative interpretation, transmission and caveats' },
  ];
</script>

<div class="depth-selector" role="radiogroup" aria-label="Explanation audience">
  {#each options as o (o.id)}
    <button
      role="radio"
      aria-checked={$explanationDepth === o.id}
      title={o.title}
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
