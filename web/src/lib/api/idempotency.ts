// Safe retries for actions that move money (checkout, refunds, drawer close, khata collect, ...).
// The server honours an `Idempotency-Key` header: the first request with a key does the work, a repeat with the same
// key gets the same answer back (header `Idempotent-Replay: true`) instead of doing it twice, and a repeat that
// arrives while the first is still running gets a 409.

export const IDEMPOTENCY_HEADER = 'Idempotency-Key';

/** A fresh random key: crypto.randomUUID where the browser has it (secure pages), else random bytes. */
export function newKey(): string {
	const c = typeof crypto !== 'undefined' ? crypto : undefined;
	if (c && typeof c.randomUUID === 'function') return c.randomUUID();
	const bytes = new Uint8Array(16);
	if (c && typeof c.getRandomValues === 'function') c.getRandomValues(bytes);
	else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
	bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
	bytes[8] = (bytes[8] & 0x3f) | 0x80; // variant
	const hex = [...bytes].map((b) => b.toString(16).padStart(2, '0')).join('');
	return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/**
 * One key per attempt. Sending the same thing again (a retry after a network error, a double tap) reuses the key;
 * anything different gets a new one. Call `done()` after a success so the next action starts fresh.
 */
export function attempts() {
	let key = '';
	let sig = '';
	return {
		keyFor(body: unknown): string {
			const next = JSON.stringify(body ?? null);
			if (!key || next !== sig) {
				key = newKey();
				sig = next;
			}
			return key;
		},
		done(): void {
			key = '';
			sig = '';
		}
	};
}

/** True when the server answered from an earlier request with the same key (treat it as success). */
export const isReplay = (response: Response | undefined): boolean => response?.headers.get('Idempotent-Replay') === 'true';

/**
 * Send with the key. A 409 means the first request is still being worked on: wait a second and ask once more,
 * which then gets the finished answer.
 */
export async function sendOnce<R extends { response: Response }>(key: string, send: (headers: Record<string, string>) => Promise<R>): Promise<R> {
	const headers = { [IDEMPOTENCY_HEADER]: key };
	const first = await send(headers);
	if (first.response.status !== 409) return first;
	await new Promise((resolve) => setTimeout(resolve, 1000));
	return send(headers);
}
