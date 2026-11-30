// Shapes and small helpers for the Tables screen (backend: resources/views.py, resources/services.py).
// The board is floors, then the tables on each floor, then the seats at each table.
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber } from '#lib/format.ts';
import { has, t } from '#lib/i18n/index.svelte.ts';

export type Board = components['schemas']['BoardOut'];
export type Group = components['schemas']['BoardFloorOut'];
export type Table = components['schemas']['BoardTableOut'];
export type Seat = components['schemas']['SeatOut'];
export type Status = Table['status'];
export type Kind = Table['kind'];
export type Resource = components['schemas']['Resource'];
export type Person = components['schemas']['ApproverOut'];

export const KINDS: Kind[] = ['table', 'chair', 'station', 'room', 'bed', 'bay', 'other'];

/** The group of tables without a floor has no id; it is "none" in ?floor=. */
export const groupKey = (g: Group) => g.id ?? 'none';

/** Seats only matter where more than one person fits (a salon chair is just in use or not). */
export const usesSeats = (table: { capacity: number }) => table.capacity > 1;

/** Free to seat, move to or push together: ready, not joined to another table and no open bill. */
export const isFree = (table: Table) => table.status === 'ready' && !table.joined_to && !table.bill;

/** The same as the server's seats(): the party fills the chairs in order, more people than chairs pull up extra ones. */
export function seatsFor(capacity: number, guests: number): Seat[] {
	const chairs = Math.max(capacity, 1);
	const out: Seat[] = Array.from({ length: chairs }, (_, i) => ({ n: i + 1, taken: i < guests }));
	for (let n = chairs + 1; n <= guests; n++) out.push({ n, taken: true, extra: true });
	return out;
}

/** The kind-specific words when there are any ("Guests left" at a table), else the plain ones ("Customer left"). */
export function kindText(key: string, kind: string, vars?: Record<string, string | number>): string {
	return has(`${key}.${kind}`) ? t(`${key}.${kind}`, vars) : t(key, vars);
}

export const kindLabel = (kind: string) => (has(`resource.${kind}`) ? t(`resource.${kind}`) : kind);

export const guestsText = (count: number) =>
	count === 1 ? t('floor.guests_one') : t('floor.guests_n', { count: formatNumber(count) });

/** "Just now", "24 min", "1 h 5 min". */
export function duration(minutes: number): string {
	if (minutes < 1) return t('floor.just_now');
	if (minutes < 60) return t('floor.min', { n: formatNumber(minutes) });
	return t('floor.hours', { h: formatNumber(Math.floor(minutes / 60)), m: formatNumber(minutes % 60) });
}

/** "Seated 24 min", "Waiting 6 min", or "Seated just now". */
export function sinceText(status: Status, minutes: number): string {
	const seated = status === 'in_use';
	if (minutes < 1) return t(seated ? 'floor.seated_now' : 'floor.waiting_now');
	return t(seated ? 'floor.seated_for' : 'floor.waiting_for', { time: duration(minutes) });
}

export const firstName = (name: string) => name.trim().split(/\s+/)[0] ?? '';

/** The commonest kind on the board: tables for a café, chairs for a salon. */
export function mainKind(tables: { kind: string }[]): Kind {
	const counts = new Map<string, number>();
	for (const table of tables) counts.set(table.kind, (counts.get(table.kind) ?? 0) + 1);
	let best: string = 'table';
	let most = 0;
	for (const [kind, n] of counts) if (n > most) [best, most] = [kind, n];
	return best as Kind;
}

/** "Table 7" after Table 1–6: the kind's word and the number after the highest one in use. */
export function suggestName(kind: Kind, names: string[]): string {
	const word = kindLabel(kind);
	const prefix = `${word} `.toLowerCase();
	const lower = names.map((n) => n.trim().toLowerCase());
	const numbers = lower.filter((n) => n.startsWith(prefix)).map((n) => Number(n.slice(prefix.length))).filter(Number.isInteger);
	const taken = new Set(lower);
	let n = Math.max(0, ...numbers) + 1;
	while (taken.has(`${prefix}${n}`)) n++;
	return `${word} ${n}`;
}

// ---- API calls ------------------------------------------------------------------------------------------------------

/** Await an API call without throwing: `data` when it worked, else the DRF `error` body and the HTTP status (0 = offline). */
export async function call<T>(
	request: Promise<{ data?: T; error?: unknown; response: Response }>
): Promise<{ data: T | undefined; error: unknown; status: number; ok: boolean }> {
	try {
		const { data, error, response } = await request;
		return { data: response.ok ? data : undefined, error, status: response.status, ok: response.ok };
	} catch {
		return { data: undefined, error: null, status: 0, ok: false };
	}
}

/** What to tell the person when a call failed: the server's words, or that it could not be reached. */
export function problem(result: { error: unknown; status: number }): string {
	if (!result.status || result.status === 502 || result.status === 504) return t('floor.offline');
	const { message, fields } = readError(result.error);
	const parts = [message, ...Object.entries(fields).filter(([key]) => key !== 'code').map(([, text]) => text)];
	return parts.filter(Boolean).join(' ') || t('common.error');
}
