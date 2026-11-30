// Server voice (through our API): record a short question, turn it into text (Sarvam), and read replies aloud in
// OpenAI's marin voice, louder than a plain audio element. Without server voice, callers use the browser's own speech.
import { costOf, type Cost } from '#lib/ai/shared.ts';
import { api } from '#lib/api/client.ts';

export const serverVoice = $state({ checked: false, available: false });

let checking: Promise<void> | null = null;

/** Ask the server once whether voice is set up. */
export function checkServerVoice(): Promise<void> {
	checking ??= api
		.GET('/api/ai/voice/')
		.then(({ data }) => {
			serverVoice.available = !!data?.available;
		})
		.catch(() => {})
		.finally(() => {
			serverVoice.checked = true;
		});
	return checking;
}

export function canRecord(): boolean {
	return typeof window !== 'undefined' && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined';
}

export type Recording = {
	/** Stop and send what was said. */
	stop(): void;
	/** Stop and throw it away. */
	abort(): void;
};

type RecordOptions = {
	onLevel?: (level: number) => void;
	onDone: (clip: Blob, seconds: number) => void;
	onError: (kind: 'blocked' | 'no_speech' | 'error') => void;
};

const MAX_MS = 30_000; // the quick speech-to-text API takes clips up to 30 seconds
const SILENCE_MS = 1400; // stop this long after the person stops talking
const NO_SPEECH_MS = 7000;

/** Record from the microphone until the person stops talking (or taps stop). */
export async function record({ onLevel, onDone, onError }: RecordOptions): Promise<Recording | null> {
	unlockVoice(); // this runs from a tap: the reply can then play through the louder path, phones included
	let stream: MediaStream;
	try {
		stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
	} catch (e) {
		onError(e instanceof DOMException && (e.name === 'NotAllowedError' || e.name === 'SecurityError') ? 'blocked' : 'error');
		return null;
	}
	const type = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'].find((m) =>
		MediaRecorder.isTypeSupported(m)
	);
	const recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
	const chunks: Blob[] = [];
	const started = performance.now();
	let spoke = false;
	let lastSound = started;
	let discard = false;
	let done = false;

	// Listen to the level, to stop on its own after a pause and to show the person they're being heard.
	let ctx: AudioContext | null = null;
	let raf = 0;
	try {
		ctx = new AudioContext();
		const analyser = ctx.createAnalyser();
		analyser.fftSize = 1024;
		ctx.createMediaStreamSource(stream).connect(analyser);
		const data = new Uint8Array(analyser.fftSize);
		const tick = () => {
			analyser.getByteTimeDomainData(data);
			let sum = 0;
			for (const v of data) sum += ((v - 128) / 128) ** 2;
			const level = Math.sqrt(sum / data.length);
			onLevel?.(Math.min(1, level * 6));
			const now = performance.now();
			if (level > 0.04) {
				spoke = true;
				lastSound = now;
			}
			if ((spoke && now - lastSound > SILENCE_MS) || now - started > MAX_MS) finish(false);
			else if (!spoke && now - started > NO_SPEECH_MS) finish(true, 'no_speech');
			else raf = requestAnimationFrame(tick);
		};
		raf = requestAnimationFrame(tick);
	} catch {
		ctx = null; // no level meter: the person taps stop, or it stops at 30 seconds
		setTimeout(() => finish(false), MAX_MS);
	}

	function cleanup() {
		cancelAnimationFrame(raf);
		stream.getTracks().forEach((track) => track.stop());
		ctx?.close().catch(() => {});
		onLevel?.(0);
	}

	function finish(throwAway: boolean, reason?: 'no_speech') {
		if (done) return;
		done = true;
		discard = throwAway;
		if (reason) onError(reason);
		if (recorder.state !== 'inactive') recorder.stop();
		else cleanup();
	}

	recorder.ondataavailable = (e) => {
		if (e.data.size) chunks.push(e.data);
	};
	recorder.onstop = () => {
		cleanup();
		if (discard || !chunks.length) return;
		onDone(new Blob(chunks, { type: recorder.mimeType || type || 'audio/webm' }), (performance.now() - started) / 1000);
	};
	recorder.start(250);
	return { stop: () => finish(false), abort: () => finish(true) };
}

export type Heard = { text: string; language: string | null };
export type VoiceProblem = { code: 'no_credits' | 'voice_unavailable' | 'error'; detail: string };

/** Speech to text on the server. The language is detected, so people can speak whichever language they like. */
export async function transcribe(clip: Blob, seconds: number): Promise<Heard | VoiceProblem> {
	const ext = clip.type.includes('mp4') ? 'm4a' : clip.type.includes('ogg') ? 'ogg' : 'webm';
	const form = new FormData();
	form.append('audio', clip, `question.${ext}`);
	form.append('seconds', String(Math.round(seconds * 10) / 10));
	try {
		const { data, error, response } = await api.POST('/api/ai/voice/transcribe/', {
			body: { audio: '', language: '' },
			bodySerializer: () => form
		});
		if (data) return data;
		const err = (error ?? {}) as { code?: string; detail?: string };
		return {
			code: response.status === 402 ? 'no_credits' : response.status === 503 ? 'voice_unavailable' : 'error',
			detail: err.detail ?? ''
		};
	} catch {
		return { code: 'error', detail: '' };
	}
}

let playing: HTMLAudioElement | null = null;
let playingUrl = '';

/** How much louder replies play than a plain audio element can (its volume stops at 100%). */
export const VOICE_GAIN = 2.2;
let playCtx: AudioContext | null = null;

/** Call from a tap (the mic, send, a payment) so phones let replies play through the louder path later. */
export function unlockVoice(): AudioContext | null {
	try {
		playCtx ??= new AudioContext();
		if (playCtx.state !== 'running') void playCtx.resume().catch(() => {});
		return playCtx;
	} catch {
		return null;
	}
}

/**
 * Make a voice louder without crackling: even out soft and loud words, lift it, then a limiter catches the peaks.
 * Returns the last node, already playing to the speakers; connect an analyser to it to watch the level.
 */
export function louder(ctx: AudioContext, source: AudioNode, gain = VOICE_GAIN): AudioNode {
	const even = ctx.createDynamicsCompressor();
	even.threshold.value = -26;
	even.knee.value = 10;
	even.ratio.value = 4;
	even.attack.value = 0.004;
	even.release.value = 0.18;
	const lift = ctx.createGain();
	lift.gain.value = gain;
	const limit = ctx.createDynamicsCompressor();
	limit.threshold.value = -1.5;
	limit.knee.value = 0;
	limit.ratio.value = 20;
	limit.attack.value = 0.001;
	limit.release.value = 0.08;
	source.connect(even);
	even.connect(lift);
	lift.connect(limit);
	limit.connect(ctx.destination);
	return limit;
}

export function stopVoice(): void {
	if (playing) {
		playing.pause();
		playing.onended = null;
		playing = null;
	}
	if (playingUrl) {
		URL.revokeObjectURL(playingUrl);
		playingUrl = '';
	}
}

/**
 * Read text aloud with the server voice. Resolves to false if it couldn't (the caller may use the browser voice).
 * It plays louder than a plain audio element (see `louder`) whenever the page's audio is unlocked.
 * `onAudio` (optional) gets the audio element just before it plays, and the boosted output node (null when it plays
 * plainly) to measure its loudness, e.g. Focus mode's orb. Don't call createMediaElementSource on that element again.
 * `ctx` (optional): the AudioContext to play through, so a caller's analyser lives in the same one.
 * `onCredits` (optional): what reading it aloud used (from the X-Credits-* headers), so a reply can show its cost.
 * `onClip` (optional): the reply's audio (MP3) as it came back, e.g. to keep it as a voice note in the history.
 */
export async function speakServer(
	text: string,
	language: string,
	onEnd: () => void,
	onAudio?: (audio: HTMLAudioElement, out: AudioNode | null) => void,
	ctx?: AudioContext | null,
	onCredits?: (cost: Cost) => void,
	onClip?: (mp3: Blob) => void
): Promise<boolean> {
	stopVoice();
	try {
		const { data, response } = await api.POST('/api/ai/voice/speak/', { body: { text, language }, parseAs: 'blob' });
		if (!response.ok || !(data instanceof Blob)) return false;
		const cost = costOf({ credits_used: response.headers.get('X-Credits-Used'), credits_value_paise: response.headers.get('X-Credits-Value-Paise') });
		if (cost) onCredits?.(cost);
		onClip?.(data);
		playingUrl = URL.createObjectURL(data);
		const audio = new Audio(playingUrl);
		playing = audio;
		// Through the louder path only when audio is running; a suspended context would play nothing at all.
		let out: AudioNode | null = null;
		const graph = ctx && ctx.state === 'running' ? ctx : unlockVoice();
		if (graph && graph.state === 'running') {
			try {
				out = louder(graph, graph.createMediaElementSource(audio));
			} catch {
				out = null;
			}
		}
		const finished = () => {
			if (playing === audio) stopVoice();
			onEnd();
		};
		audio.onended = finished;
		audio.onerror = finished;
		onAudio?.(audio, out);
		await audio.play();
		return true;
	} catch {
		stopVoice();
		return false;
	}
}
