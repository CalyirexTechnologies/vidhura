// Voice notes for History: a short recording of one turn (the person's words from the microphone, or Vidhura's reply
// from the call's voice), small (opus around 28 kbps). A recording that fails is simply left out; it never gets in the
// way of the conversation.

export type Recorded = { blob: Blob; seconds: number };

const TYPES = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/webm', 'audio/mp4'];
/** A turn is never recorded for longer than this. */
const LONGEST_MS = 120_000;

export class Clip {
	/** The recording once stopped, or null (too short, or it couldn't record). */
	readonly done: Promise<Recorded | null>;
	#rec: MediaRecorder | null = null;
	#finish: (r: Recorded | null) => void = () => {};
	#stopped = false;

	private constructor(stream: MediaStream) {
		this.done = new Promise((resolve) => (this.#finish = resolve));
		try {
			const type = TYPES.find((t) => MediaRecorder.isTypeSupported(t));
			const rec = new MediaRecorder(stream, { ...(type ? { mimeType: type } : {}), audioBitsPerSecond: 28_000 });
			const chunks: Blob[] = [];
			const t0 = performance.now();
			rec.ondataavailable = (e) => {
				if (e.data.size) chunks.push(e.data);
			};
			rec.onstop = () => {
				const seconds = (performance.now() - t0) / 1000;
				const blob = new Blob(chunks, { type: rec.mimeType || type || 'audio/webm' });
				this.#finish(blob.size > 800 && seconds > 0.3 ? { blob, seconds: Math.round(seconds * 10) / 10 } : null);
			};
			rec.onerror = () => this.#finish(null);
			rec.start();
			this.#rec = rec;
			setTimeout(() => this.stop(), LONGEST_MS);
		} catch {
			this.#finish(null);
		}
	}

	/** Start recording this stream (null when there is nothing to record, or no recorder in this browser). */
	static start(stream: MediaStream | null | undefined): Clip | null {
		if (!stream || typeof MediaRecorder === 'undefined' || !stream.getAudioTracks().some((t) => t.readyState === 'live')) return null;
		return new Clip(stream);
	}

	stop(): void {
		if (this.#stopped) return;
		this.#stopped = true;
		try {
			if (this.#rec && this.#rec.state !== 'inactive') this.#rec.stop();
			else this.#finish(null);
		} catch {
			this.#finish(null);
		}
	}
}
