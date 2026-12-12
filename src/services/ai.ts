/** Client for the OTRA AI runtime. No provider credential ever reaches the browser. */

export type Audience = 'student' | 'teacher' | 'professional';

export interface ExplanationSections {
  main: string;
  whatThisShows: string;
  whyItMatters: string;
  whatToNotice: string;
  keyTakeaway: string;
  caveats: string;
}

export interface AIExplanation {
  explanation: ExplanationSections;
  meta: {
    provider: string;
    model: string;
    latency_ms: number;
    cached: boolean;
    fallback_used: boolean;
    prompt_version: string;
  };
  context: {
    snapshot_generated_at: string;
    snapshot_digest: string;
    series: string[];
    sources: { id: string; label: string; url?: string }[];
  };
  disclaimer: string;
}

export interface AIStatus {
  enabled: boolean;
  kill_switch: boolean;
  chat_ready?: boolean;
  providers_configured?: number;
  snapshot: { available: boolean; generated_at?: string; series?: number };
  tts: { enabled: boolean; configured: boolean; provider: string | null };
  providers: Record<string, { configured: boolean; available: boolean }>;
}

const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env ?? {};

/**
 * Resolve the AI runtime at request time, not build time.
 *
 * A remote deployment must never send a visitor's browser to 127.0.0.1. The
 * order is: host-injected runtime value (meta tag or global), build-time public
 * URL, then a local development default only when this page is actually local.
 * Everything else uses the page origin so a same-origin reverse proxy can serve
 * `/api/v1/ai/*` without a hardcoded production host.
 */
export function aiBaseUrl(): string {
  let runtime = '';
  if (typeof window !== 'undefined') {
    const globalValue = (window as unknown as { __OTRA_AI_API_URL__?: string }).__OTRA_AI_API_URL__;
    const metaValue = document.querySelector('meta[name="otra-ai-api"]')?.getAttribute('content');
    runtime = (globalValue || metaValue || '').trim();
  }
  const configured = (runtime || env.PUBLIC_AI_API_URL || '').trim();
  if (configured) return configured.replace(/\/$/, '');
  if (typeof window === 'undefined') return 'http://127.0.0.1:8787';
  const { protocol, hostname } = window.location;
  if (hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '[::1]') {
    // The local runtime binds 127.0.0.1. Always dial that exact host so the
    // request matches the build-time CSP and never resolves to a different
    // loopback address that nothing is listening on.
    return `${protocol}//127.0.0.1:8787`;
  }
  return '';
}

const SESSION_KEY = 'otra-ai-session';

function newId(): string {
  try {
    if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  } catch {
    /* fall through */
  }
  return `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

/** Session-scoped identifier used only for rate limiting; never sent anywhere else. */
export function aiSessionId(): string {
  try {
    const existing = sessionStorage.getItem(SESSION_KEY);
    if (existing && existing.length >= 8 && existing.length <= 64) return existing;
    const id = newId();
    sessionStorage.setItem(SESSION_KEY, id);
    return id;
  } catch {
    return newId();
  }
}

export class AIRequestError extends Error {
  constructor(
    public code: string,
    message?: string,
  ) {
    super(message || code);
    this.name = 'AIRequestError';
  }
}

async function errorDetail(response: Response): Promise<{ code: string; message: string }> {
  try {
    const body = await response.json();
    const code = body?.error?.code;
    const message = body?.error?.message;
    return {
      code: typeof code === 'string' ? code : `http_${response.status}`,
      message: typeof message === 'string' ? message : '',
    };
  } catch {
    return { code: `http_${response.status}`, message: '' };
  }
}

async function errorCode(response: Response): Promise<string> {
  return (await errorDetail(response)).code;
}

function deadline(signal: AbortSignal | undefined, ms: number) {
  const controller = new AbortController();
  let expired = false;
  const abort = () => controller.abort();
  const timer = setTimeout(() => {
    expired = true;
    controller.abort();
  }, ms);
  signal?.addEventListener('abort', abort, { once: true });
  return {
    signal: controller.signal,
    expired: () => expired,
    done() {
      clearTimeout(timer);
      signal?.removeEventListener('abort', abort);
    },
  };
}

/**
 * Keep a conversation inside the server's per-request input budget.
 * Newest turns win, the last user message is always kept, and a dangling
 * assistant turn at the front is dropped so the history starts on a question.
 */
export function trimHistory(messages: ChatTurn[], budget = 3800, maxTurns = 8): ChatTurn[] {
  const recent = messages.slice(-maxTurns);
  const kept: ChatTurn[] = [];
  let used = 0;
  for (let i = recent.length - 1; i >= 0; i--) {
    const message = recent[i];
    const isLast = i === recent.length - 1;
    if (!isLast && used + message.content.length > budget) break;
    kept.unshift(message);
    used += message.content.length;
  }
  while (kept.length > 1 && kept[0].role === 'assistant') kept.shift();
  return kept;
}

export async function fetchAIStatus(): Promise<AIStatus | null> {
  const bound = deadline(undefined, 2500);
  try {
    const response = await fetch(`${aiBaseUrl()}/api/v1/ai/status`, {
      signal: bound.signal,
      headers: { Accept: 'application/json' },
    });
    if (!response.ok) return null;
    return (await response.json()) as AIStatus;
  } catch {
    return null;
  } finally {
    bound.done();
  }
}

export async function fetchExplanation(
  input: {
    id: string;
    route: string;
    section: string;
    audience: Audience;
    series?: string[];
    subject?: string;
    details?: Record<string, string>;
  },
  signal?: AbortSignal,
): Promise<AIExplanation> {
  const bound = deadline(signal, 50000);
  try {
    const response = await fetch(`${aiBaseUrl()}/api/v1/ai/explain`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'X-OTRA-Session': aiSessionId(),
      },
      body: JSON.stringify({
        id: input.id,
        route: input.route,
        section: input.section,
        audience: input.audience,
        series: input.series ?? [],
        subject: input.subject ?? '',
        details: input.details ?? {},
      }),
      signal: bound.signal,
    });
    if (!response.ok) throw new AIRequestError(await errorCode(response));
    return (await response.json()) as AIExplanation;
  } catch (error) {
    if (error instanceof AIRequestError) throw error;
    if (signal?.aborted) throw new AIRequestError('cancelled');
    if (bound.expired()) throw new AIRequestError('ai_timeout');
    throw new AIRequestError('ai_unreachable');
  } finally {
    bound.done();
  }
}

export interface ResearchSource {
  ref: string;
  kind: 'otra' | 'external';
  type?: string;
  title: string;
  source: string;
  publisher?: string;
  url?: string;
  publishedAt?: string | null;
  retrievedAt?: string;
  seriesId?: string;
  official?: boolean;
  /** Short passage the citation actually supports. */
  evidence?: string;
  category?: string;
  verification?: string;
  relevance?: number | null;
  freshness?: {
    status?: string;
    scope?: string;
    detail?: string;
    publishedAt?: string | null;
    period?: string[];
  };
}

export interface ResearchChart {
  title: string;
  subtitle?: string;
  unit: string;
  seriesId: string;
  source: string;
  latestDate: string | null;
  points: { date: string; value: number }[];
  note?: string;
}

export interface ResearchProviderOutcome {
  provider: string;
  ok: boolean;
  /** Still working when the discovery budget expired; not a failure. */
  pending?: boolean;
  count: number;
  latency_ms: number;
  error?: string | null;
}

export interface ResearchDone {
  externalUsed: boolean;
  externalAttempted: boolean;
  /** "used" | "no_results" | "failed" | "not_attempted" */
  externalStatus?: string;
  externalError?: string | null;
  internalError?: string | null;
  providers?: ResearchProviderOutcome[];
  coverage?: {
    internalSources?: number;
    externalSources?: number;
    corroboratedTopics?: string[];
    gaps?: string[];
  };
  freshness?: { generated_at?: string; age_days?: number | null; status?: string };
  reason?: string;
  intent?: string;
  timings?: { internal_ms?: number; external_ms?: number; total_ms?: number };
  sources?: number;
}

export interface ChatHandlers {
  onMeta?: (meta: { attempt: number; fallback: boolean; cached?: boolean }) => void;
  onPhase?: (phase: { phase: string; label: string; evidence?: Record<string, unknown> }) => void;
  onDelta: (text: string) => void;
  onReset?: () => void;
  onSources?: (sources: ResearchSource[]) => void;
  onChart?: (chart: ResearchChart) => void;
  onResearchDone?: (meta: ResearchDone) => void;
  onDone?: () => void;
  onError: (code: string, message: string) => void;
}

export interface ChatTurn {
  role: 'user' | 'assistant';
  content: string;
}

/** Streams an answer. A reset event means any partial text must be discarded. */
export async function streamChat(
  input: { messages: ChatTurn[]; route: string; series?: string[] },
  handlers: ChatHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const bound = deadline(signal, 90000);
  try {
    const response = await fetch(`${aiBaseUrl()}/api/v1/ai/chat`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        'X-OTRA-Session': aiSessionId(),
      },
      body: JSON.stringify({
        messages: input.messages,
        route: input.route,
        series: input.series ?? [],
      }),
      signal: bound.signal,
    });

    if (!response.ok) {
      const detail = await errorDetail(response);
      handlers.onError(
        detail.code,
        detail.message || 'The assistant is unavailable right now.',
      );
      return;
    }
    if (!response.body) {
      handlers.onError('ai_unavailable', 'The assistant returned no response.');
      return;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let settled = false;

    const dispatch = (block: string) => {
      let event = 'message';
      const data: string[] = [];
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) data.push(line.slice(5).trim());
      }
      if (!data.length) return;
      let payload: Record<string, unknown> = {};
      try {
        payload = JSON.parse(data.join('\n'));
      } catch {
        return;
      }
      if (event === 'delta') handlers.onDelta(String(payload.text ?? ''));
      else if (event === 'meta')
        handlers.onMeta?.({
          attempt: Number(payload.attempt ?? 1),
          fallback: Boolean(payload.fallback),
          cached: Boolean(payload.cached),
        });
      else if (event === 'phase')
        handlers.onPhase?.({
          phase: String(payload.phase ?? ''),
          label: String(payload.label ?? ''),
          evidence:
            payload.evidence && typeof payload.evidence === 'object'
              ? (payload.evidence as Record<string, unknown>)
              : undefined,
        });
      else if (event === 'sources')
        handlers.onSources?.(
          Array.isArray(payload.sources) ? (payload.sources as ResearchSource[]) : [],
        );
      else if (event === 'chart')
        handlers.onChart?.(payload as unknown as ResearchChart);
      else if (event === 'done_research')
        handlers.onResearchDone?.(payload as unknown as ResearchDone);
      else if (event === 'reset') handlers.onReset?.();
      else if (event === 'done') {
        settled = true;
        handlers.onDone?.();
      } else if (event === 'error') {
        settled = true;
        handlers.onError(
          String(payload.code ?? 'ai_unavailable'),
          String(payload.message ?? 'The assistant is unavailable right now.'),
        );
      }
    };

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
      let index = buffer.indexOf('\n\n');
      while (index !== -1) {
        const block = buffer.slice(0, index);
        buffer = buffer.slice(index + 2);
        dispatch(block);
        index = buffer.indexOf('\n\n');
      }
    }
    // A stream that closes without `done` or `error` is not a success.
    if (!settled && !signal?.aborted) {
      handlers.onError(
        'ai_unavailable',
        'The response ended before it was complete. Try again.',
      );
    }
  } catch (error) {
    if (signal?.aborted) return;
    if (bound.expired()) {
      handlers.onError('ai_timeout', 'The assistant took too long to respond. Try again.');
      return;
    }
    if (error instanceof DOMException && error.name === 'AbortError') return;
    handlers.onError('ai_unreachable', 'The assistant is unreachable. Check that the AI service is running.');
  } finally {
    bound.done();
  }
}

