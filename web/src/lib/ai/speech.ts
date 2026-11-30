// Browser voice: speech-to-text (Web Speech API, not in TypeScript's DOM types) and picking a read-aloud voice.
import type { Lang } from '#lib/i18n/index.svelte.ts';

export const SPEECH_LANG: Record<Lang, string> = { en: 'en-IN', hi: 'hi-IN', kn: 'kn-IN', te: 'te-IN' };

type Alternative = { readonly transcript: string };
type Result = { readonly isFinal: boolean; readonly length: number; readonly [index: number]: Alternative };

export type RecognitionResultEvent = Event & {
	readonly resultIndex: number;
	readonly results: { readonly length: number; readonly [index: number]: Result };
};
export type RecognitionErrorEvent = Event & { readonly error: string };

export interface Recognition extends EventTarget {
	lang: string;
	continuous: boolean;
	interimResults: boolean;
	maxAlternatives: number;
	start(): void;
	stop(): void;
	abort(): void;
	onresult: ((event: RecognitionResultEvent) => void) | null;
	onerror: ((event: RecognitionErrorEvent) => void) | null;
	onend: (() => void) | null;
}

type RecognitionCtor = new () => Recognition;

export function recognitionCtor(): RecognitionCtor | null {
	if (typeof window === 'undefined') return null;
	const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
	return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function ttsSupported(): boolean {
	return typeof window !== 'undefined' && 'speechSynthesis' in window && typeof SpeechSynthesisUtterance !== 'undefined';
}

/** An installed voice for the language: the Indian one first, then any voice whose lang starts with the code. */
export function pickVoice(voices: SpeechSynthesisVoice[], lang: Lang): SpeechSynthesisVoice | null {
	const tag = (v: SpeechSynthesisVoice) => v.lang.toLowerCase().replace('_', '-');
	return voices.find((v) => tag(v) === `${lang}-in`) ?? voices.find((v) => tag(v).startsWith(lang)) ?? null;
}

/** Text to read aloud: no markdown symbols or list bullets. */
export function speakable(text: string): string {
	return text
		.replace(/[*_#`]/g, '')
		.replace(/^\s*[-•]\s+/gm, '')
		.trim();
}
