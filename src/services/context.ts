import { writable } from 'svelte/store';
import { readContext } from '../calculations';
export const context = writable(readContext(typeof window === 'undefined' ? '' : window.location.search));
export function contextLink(path: string) {
  if (typeof window === 'undefined') return path;
  const ctx = readContext(window.location.search);
  if (!ctx.active) return path;
  const url = new URL(path, window.location.origin);
  if (!url.searchParams.has('t')) {
    url.searchParams.set('t', ctx.date);
    url.searchParams.set('mode', ctx.mode);
  }
  return url.pathname + url.search + url.hash;
}
