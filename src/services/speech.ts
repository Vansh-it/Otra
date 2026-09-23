/** Browser Web Speech API provider. Replaced (not fallback-chained) by ApiTTSProvider later. */

export interface SpeechProvider {
  speak(text: string, onEnd?: () => void): void;
  pause(): void;
  resume(): void;
  stop(): void;
  isSpeaking(): boolean;
  isPaused(): boolean;
  supported(): boolean;
}

function synth(): SpeechSynthesis | undefined {
  if (typeof window === 'undefined') return undefined;
  return window.speechSynthesis;
}

class BrowserSpeechProvider implements SpeechProvider {
  private current: SpeechSynthesisUtterance | null = null;

  supported(): boolean {
    return !!synth();
  }

  speak(text: string, onEnd?: () => void): void {
    const s = synth();
    if (!s) return;
    // Prevent overlap: always cancel before a new utterance.
    s.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = 'en-US';
    u.rate = 1;
    u.pitch = 1;
    this.current = u;
    // Natural end (or error) releases the utterance. The guard keeps a stale
    // onend from a cancelled utterance from firing a newer caller's callback.
    const finish = () => {
      if (this.current === u) {
        this.current = null;
        onEnd?.();
      }
    };
    u.onend = finish;
    u.onerror = finish;
    s.speak(u);
  }

  pause(): void {
    const s = synth();
    if (s && s.speaking && !s.paused) s.pause();
  }

  resume(): void {
    const s = synth();
    if (s && s.paused) s.resume();
  }

  stop(): void {
    synth()?.cancel();
    this.current = null;
  }

  isSpeaking(): boolean {
    const s = synth();
    return !!s && s.speaking;
  }

  isPaused(): boolean {
    const s = synth();
    return !!s && s.paused;
  }
}

export const SpeechService: SpeechProvider = new BrowserSpeechProvider();

/** Global cleanup hook for Layout inline script (route change / panel transitions). */
export function stopAllSpeech(): void {
  try {
    window.speechSynthesis?.cancel();
  } catch {
    /* speech is optional */
  }
}

if (typeof window !== 'undefined') {
  (window as unknown as { __otraStopSpeech?: () => void }).__otraStopSpeech = stopAllSpeech;
}
