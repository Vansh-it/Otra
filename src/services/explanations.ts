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

/**
 * Context supplied by the entry point that opened the panel.
 *
 * The browser never supplies authoritative numbers. It can name the visible
 * subject and the canonical series IDs on the page; the AI runtime hydrates
 * every value from the published snapshot on the server.
 */
export interface ExplanationRequest {
  subject?: string;
  series?: string[];
  details?: Record<string, string>;
}

export const explanationRequest = writable<ExplanationRequest | null>(null);

/**
 * Cross-island bridge. Astro hydrates each Svelte island separately, so a
 * module-level store can be duplicated between the trigger and the panel.
 * The window event keeps them in sync; the pending value covers a click that
 * lands before the panel has hydrated.
 */
export const EXPLAIN_EVENT = 'otra:explain';
export const EXPLAIN_CLOSE_EVENT = 'otra:explain-close';

interface PendingExplanation {
  id: string;
  request: ExplanationRequest;
}

export function openExplanation(id: string, request: ExplanationRequest = {}) {
  explanationRequest.set(request);
  openExplanationId.set(id);
  if (typeof window !== 'undefined') {
    (window as unknown as { __OTRA_EXPLAIN__?: PendingExplanation }).__OTRA_EXPLAIN__ = {
      id,
      request,
    };
    window.dispatchEvent(new CustomEvent(EXPLAIN_EVENT, { detail: { id, request } }));
  }
}

export function closeExplanation() {
  openExplanationId.set(null);
  explanationRequest.set(null);
  if (typeof window !== 'undefined') {
    delete (window as unknown as { __OTRA_EXPLAIN__?: PendingExplanation }).__OTRA_EXPLAIN__;
    window.dispatchEvent(new CustomEvent(EXPLAIN_CLOSE_EVENT));
  }
}

export const LocalExplanationProvider: ExplanationProvider = {
  get(id: string): SectionExplanation | undefined {
    return explanations[id];
  },
  ids(): string[] {
    return Object.keys(explanations);
  },
};

/**
 * The three visible audience profiles. The internal ids stay \`simple\`,
 * \`student\` and \`analyst\` so the authored registry and stored session value
 * remain backward compatible; \`simple\` is presented as Teacher because it is
 * the accessible, teach-it-to-someone register.
 */
export function audienceForDepth(depth: ExplanationDepth): 'student' | 'teacher' | 'professional' {
  if (depth === 'student') return 'student';
  if (depth === 'analyst') return 'professional';
  return 'teacher';
}

/** Plain text for speech synthesis: depth body + optional notice blocks. */
export function plainTextForDepth(exp: SectionExplanation, depth: ExplanationDepth): string {
  const body = depth === 'simple' ? exp.simple : depth === 'student' ? exp.student : exp.analyst;
  const parts = [body];
  if (exp.whatShows) parts.push('What this shows. ' + exp.whatShows);
  if (exp.whyItMatters) parts.push('Why it matters. ' + exp.whyItMatters);
  if (exp.whatToNotice) parts.push('What to notice. ' + exp.whatToNotice);
  return parts.join(' ');
}
