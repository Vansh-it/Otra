import { writable } from 'svelte/store';
import type { ExplanationDepth, ExplanationProvider, SectionExplanation } from '../types/explanations';
import { explanations } from '../data/explanations';

const DEPTH_KEY = 'otra-depth';

function initialDepth(): ExplanationDepth {
  if (typeof window === 'undefined') return 'simple';
  const v = window.sessionStorage.getItem(DEPTH_KEY);
  return v === 'student' || v === 'analyst' ? v : 'simple';
}

export const explanationDepth = writable<ExplanationDepth>(initialDepth());

export function setDepth(d: ExplanationDepth) {
  explanationDepth.set(d);
  try {
    window.sessionStorage.setItem(DEPTH_KEY, d);
  } catch {
    /* session memory is optional */
  }
}

/** Which explanation panel is open (single global instance in Layout). */
export const openExplanationId = writable<string | null>(null);

export function openExplanation(id: string) {
  openExplanationId.set(id);
}

export function closeExplanation() {
  openExplanationId.set(null);
}

export const LocalExplanationProvider: ExplanationProvider = {
  get(id: string): SectionExplanation | undefined {
    return explanations[id];
  },
  ids(): string[] {
    return Object.keys(explanations);
  },
};

/** Plain text for speech synthesis: depth body + optional notice blocks. */
export function plainTextForDepth(exp: SectionExplanation, depth: ExplanationDepth): string {
  const body = depth === 'simple' ? exp.simple : depth === 'student' ? exp.student : exp.analyst;
  const parts = [body];
  if (exp.whatShows) parts.push('What this shows. ' + exp.whatShows);
  if (exp.whyItMatters) parts.push('Why it matters. ' + exp.whyItMatters);
  if (exp.whatToNotice) parts.push('What to notice. ' + exp.whatToNotice);
  return parts.join(' ');
}
