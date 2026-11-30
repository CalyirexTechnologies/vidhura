// Two-way voice with Vidhura (OpenAI Realtime over WebRTC). Our server mints a short-lived key with Vidhura's
// instructions, tools and voice already set; the browser connects to OpenAI with it, sends the microphone and plays
// Vidhura's voice. Both directions are open at once, so the person can talk over Vidhura and it stops to listen.
// Events arrive as JSON on the "oai-events" data channel; the Focus session decides what they mean on screen.
import { louder } from '#lib/ai/voice.svelte.ts';
import { api } from '#lib/api/client.ts';
import type { components } from '#lib/api/schema.ts';

export type ServerEvent = { type: string } & Record<string, unknown>;
export type RealtimeFailure = 'unavailable' | 'no_credits' | 'mic_blocked' | 'unsupported' | 'network';

export class RealtimeError extends Error {
	kind: RealtimeFailure;
	constructor(kind: RealtimeFailure, message: string = kind) {
		super(message);
		this.kind = kind;
	}
}

const CALLS_URL = 'https://api.openai.com/v1/realtime/calls';
const CONNECT_TIMEOUT_MS = 15_000;

export function canRealtime(): boolean {
	return typeof window !== 'undefined' && typeof RTCPeerConnection !== 'undefined' && !!navigator.mediaDevices?.getUserMedia;
}

/** `gain`: how much to lift the reading for the orb (less for the louder path, which is already lifted). */
type Meter = { analyser: AnalyserNode; data: Uint8Array<ArrayBuffer>; gain: number };

/** A loudness meter on a node (or a stream). Measured only: the analyser is not connected to the speakers. */
function meter(ctx: AudioContext | null, from: MediaStream | AudioNode, gain: number): Meter | null {
	if (!ctx) return null;
	try {
		const analyser = ctx.createAnalyser();
		analyser.fftSize = 1024;
		analyser.smoothingTimeConstant = 0.5;
		(from instanceof AudioNode ? from : ctx.createMediaStreamSource(from)).connect(analyser);
		return { analyser, data: new Uint8Array(new ArrayBuffer(analyser.fftSize)), gain };
	} catch {
		return null;
	}
}

function loudness(m: Meter | null): number {
	if (!m) return 0;
	m.analyser.getByteTimeDomainData(m.data);
	let sum = 0;
	for (const v of m.data) sum += ((v - 128) / 128) ** 2;
	return Math.min(1, Math.sqrt(sum / m.data.length) * m.gain);
}

export class RealtimeLink {
	model = '';
	voice = '';
	#pc: RTCPeerConnection | null = null;
	#dc: RTCDataChannel | null = null;
	#mic: MediaStream | null = null;
	/** Vidhura's voice as it arrives. */
	#remote: MediaStream | null = null;
	#audio: HTMLAudioElement | null = null;
	#micMeter: Meter | null = null;
	#voiceMeter: Meter | null = null;
	/** The louder path's nodes, let go of on hang-up. */
	#voiceNodes: AudioNode[] = [];
	#closed = false;
	#open = false;

	onEvent: (event: ServerEvent) => void;
	/** The connection dropped (not when we closed it ourselves). */
	onLost: (why: string) => void;

	constructor(onEvent: (event: ServerEvent) => void, onLost: (why: string) => void) {
		this.onEvent = onEvent;
		this.onLost = onLost;
	}

	/** Mint a key, open the microphone and connect. Throws RealtimeError; cleans up after itself on failure. */
	async connect(language: string, ctx: AudioContext | null): Promise<void> {
		try {
			await this.#connect(language, ctx);
		} catch (e) {
			this.close();
			throw e instanceof RealtimeError ? e : new RealtimeError('network', e instanceof Error ? e.message : String(e));
		}
	}

	async #connect(language: string, ctx: AudioContext | null): Promise<void> {
		// 1. A short-lived key from our server.
		const lang = language as components['schemas']['ReplyLanguageEnum'];
		const { data, response } = await api.POST('/api/ai/realtime/session/', { body: { language: lang }, signal: AbortSignal.timeout(CONNECT_TIMEOUT_MS + 10_000) });
		const key = typeof data?.client_secret === 'string' ? data.client_secret : '';
		if (!data || !key) {
			throw new RealtimeError(response.status === 402 ? 'no_credits' : 'unavailable', `session ${response.status}`);
		}
		this.model = String(data.model ?? '');
		this.voice = String(data.voice ?? '');
		if (this.#closed) throw new RealtimeError('network', 'closed while connecting');

		// 2. The microphone, with echo cancellation so Vidhura's own voice isn't taken for the person's.
		try {
			this.#mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: false } });
		} catch (e) {
			const blocked = e instanceof DOMException && (e.name === 'NotAllowedError' || e.name === 'SecurityError');
			throw new RealtimeError(blocked ? 'mic_blocked' : 'unsupported', e instanceof Error ? e.message : 'no microphone');
		}
		if (this.#closed) throw new RealtimeError('network', 'closed while connecting');

		// 3. The call: microphone out, Vidhura's voice in, events both ways.
		const pc = new RTCPeerConnection();
		this.#pc = pc;
		const audio = document.createElement('audio');
		audio.autoplay = true;
		this.#audio = audio;
		pc.ontrack = (event) => {
			const stream = event.streams[0] ?? new MediaStream([event.track]);
			this.#remote = stream;
			// The element must hold the stream (Chrome only feeds WebRTC audio into Web Audio then). With audio
			// running, Vidhura plays through the louder path and the element is muted; otherwise the element plays it.
			audio.srcObject = stream;
			let out: AudioNode | null = null;
			if (ctx && ctx.state === 'running') {
				try {
					const source = ctx.createMediaStreamSource(stream);
					out = louder(ctx, source);
					this.#voiceNodes.push(source, out);
					audio.muted = true;
				} catch {
					out = null;
					audio.muted = false;
				}
			}
			audio.play().catch(() => {});
			this.#voiceMeter = out ? meter(ctx, out, 2) : meter(ctx, stream, 4.2);
		};
		const track = this.#mic.getAudioTracks()[0];
		pc.addTrack(track, this.#mic);
		this.#micMeter = meter(ctx, this.#mic, 6);

		const dc = pc.createDataChannel('oai-events');
		this.#dc = dc;
		dc.onmessage = (message) => {
			let event: ServerEvent | null = null;
			try {
				event = JSON.parse(String(message.data)) as ServerEvent;
			} catch {
				return;
			}
			if (event && typeof event.type === 'string') this.onEvent(event);
		};
		const opened = new Promise<void>((resolve, reject) => {
			const timer = setTimeout(() => reject(new RealtimeError('network', 'timed out')), CONNECT_TIMEOUT_MS);
			dc.onopen = () => {
				clearTimeout(timer);
				this.#open = true;
				resolve();
			};
		});
		dc.onclose = () => this.#lost('channel closed');
		pc.onconnectionstatechange = () => {
			if (pc.connectionState === 'failed' || pc.connectionState === 'closed') this.#lost(`connection ${pc.connectionState}`);
		};

		const offer = await pc.createOffer();
		await pc.setLocalDescription(offer);
		let answer = '';
		try {
			const res = await fetch(`${CALLS_URL}?model=${encodeURIComponent(this.model)}`, {
				method: 'POST',
				body: offer.sdp,
				headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/sdp' },
				signal: AbortSignal.timeout(CONNECT_TIMEOUT_MS)
			});
			answer = await res.text();
			if (!res.ok) throw new RealtimeError('unavailable', `calls ${res.status}: ${answer.slice(0, 200)}`);
		} catch (e) {
			throw e instanceof RealtimeError ? e : new RealtimeError('network', 'could not reach the voice service');
		}
		if (this.#closed) throw new RealtimeError('network', 'closed while connecting');
		await pc.setRemoteDescription({ type: 'answer', sdp: answer });
		await opened;
	}

	get connected(): boolean {
		return this.#open && !this.#closed;
	}

	/** The microphone and Vidhura's voice, for voice notes (null once hung up). */
	get micStream(): MediaStream | null {
		return this.#closed ? null : this.#mic;
	}

	get voiceStream(): MediaStream | null {
		return this.#closed ? null : this.#remote;
	}

	send(event: Record<string, unknown>): boolean {
		if (!this.#dc || this.#dc.readyState !== 'open') return false;
		try {
			this.#dc.send(JSON.stringify(event));
			return true;
		} catch {
			return false;
		}
	}

	/** Mute: the microphone track stops sending (the call stays up). */
	setMuted(muted: boolean): void {
		this.#mic?.getAudioTracks().forEach((t) => (t.enabled = !muted));
	}

	micLevel(): number {
		return loudness(this.#micMeter);
	}

	voiceLevel(): number {
		return loudness(this.#voiceMeter);
	}

	#lost(why: string): void {
		if (this.#closed) return;
		const wasOpen = this.#open;
		this.close();
		if (wasOpen) this.onLost(why);
	}

	/** Hang up: close the call, stop the microphone and the voice. */
	close(): void {
		if (this.#closed) return;
		this.#closed = true;
		this.#open = false;
		try {
			this.#dc?.close();
		} catch {
			// already closed
		}
		try {
			this.#pc?.close();
		} catch {
			// already closed
		}
		this.#mic?.getTracks().forEach((t) => t.stop());
		if (this.#audio) {
			this.#audio.pause();
			this.#audio.srcObject = null;
		}
		for (const node of this.#voiceNodes) {
			try {
				node.disconnect();
			} catch {
				// already disconnected
			}
		}
		this.#voiceNodes = [];
		this.#dc = null;
		this.#pc = null;
		this.#mic = null;
		this.#remote = null;
		this.#audio = null;
		this.#micMeter = null;
		this.#voiceMeter = null;
	}
}
