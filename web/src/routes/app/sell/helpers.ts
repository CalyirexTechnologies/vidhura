// Small helpers for the Sell screen. Money stays in integer paise; the server prices every bill.
import { readError } from '#lib/api/errors.ts';
import { t } from '#lib/i18n/index.svelte.ts';

export type Method = 'cash' | 'upi' | 'card' | 'udhaar' | 'other';
export const METHODS: Method[] = ['cash', 'upi', 'card', 'udhaar', 'other'];
export const DEFAULT_METHODS: Method[] = ['cash', 'upi', 'card', 'udhaar'];
export const isMethod = (value: string): value is Method => (METHODS as string[]).includes(value);

/** Rupees typed by a person ("120.50", "1,200") -> paise. Anything unreadable or below zero -> 0. */
export function toPaise(value: string | number): number {
	const n = typeof value === 'number' ? value : Number(String(value).replace(/[,\s₹]/g, ''));
	return Number.isFinite(n) && n > 0 ? Math.round(n * 100) : 0;
}

/** Paise -> plain rupees for an input box: 12050 -> "120.50", 12000 -> "120". */
export function rupeeInput(paise: number): string {
	return paise % 100 ? (paise / 100).toFixed(2) : String(paise / 100);
}

/**
 * Await an API call without throwing: `data` when it worked, else the DRF `error` body and the HTTP `status`
 * (status 0 = the server could not be reached).
 */
export async function call<T>(
	request: Promise<{ data?: T; error?: unknown; response: Response }>
): Promise<{ data: T | undefined; error: unknown; status: number }> {
	try {
		const { data, error, response } = await request;
		return { data: response.ok ? data : undefined, error, status: response.status };
	} catch {
		return { data: undefined, error: null, status: 0 };
	}
}

/** Every message in a DRF error as one line (the machine-readable `code` is left out). */
export function messageOf(error: unknown): string {
	const { message, fields } = readError(error);
	const parts = [message, ...Object.entries(fields).filter(([key]) => key !== 'code').map(([, text]) => text)];
	return parts.filter(Boolean).join(' ');
}

/** What to tell the person when a call failed: the server's words, or that it could not be reached. */
export function problem(result: { error: unknown; status: number }): string {
	if (!result.status) return t('sell.offline');
	return messageOf(result.error) || t('common.error');
}

/** The `code` the server puts on some errors, e.g. "discount_needs_approval". */
export function errorCode(error: unknown): string {
	const code = (error as { code?: unknown } | null | undefined)?.code;
	const first = Array.isArray(code) ? code[0] : code;
	return typeof first === 'string' ? first : '';
}

/** A full Indian mobile number: 10 digits, or with a leading 0 or 91. */
export function isFullPhone(raw: string): boolean {
	const d = raw.replace(/\D/g, '');
	return d.length === 10 || (d.length === 11 && d.startsWith('0')) || (d.length === 12 && d.startsWith('91'));
}

/** The UPI intent link a payment app reads from the QR code (same encoding as the printed bill). */
export function upiUri(vpa: string, name: string, paise: number): string {
	return `upi://pay?pa=${encodeURIComponent(vpa)}&pn=${encodeURIComponent(name)}&am=${(paise / 100).toFixed(2)}&cu=INR`;
}

// ---- add-ons and combos -------------------------------------------------------------------------------------------
// The item list carries these as loose JSON; these are their shapes.
export type Modifier = { id: string; name: string; price_delta_paise: number };
/** `max_select` 0 = any number. */
export type ModifierGroup = { id: string; name: string; min_select: number; max_select: number; modifiers: Modifier[] };
export type ComboPart = { item: string; item_name: string; variant: string | null; qty: string };
export type ComboOption = { id: string; item: string; item_name: string; variant: string | null; surcharge_paise: number };
export type ComboChoice = { id: string; name: string; choose: number; options: ComboOption[] };
export type Combo = { parts: ComboPart[]; choices: ComboChoice[] };
export type LineChoice = { choice: string; options: string[] };
/** What the options sheet hands back for one bill line. `staff` is who served it (a membership id). */
export type Selection = {
	variant: string | null;
	open: number | null;
	modifiers: string[];
	choices: LineChoice[];
	note: string;
	qty: number;
	staff: string | null;
};
/** What a sold line remembers (order lines and kitchen tickets). */
export type LineExtras = {
	modifiers?: { id: string; group?: string; name: string; price_delta_paise?: number }[];
	combo?: { name: string; qty: string | number; choice?: string }[];
};

type ItemLike = {
	id: string;
	name: string;
	price_paise: number;
	is_combo?: boolean;
	variants?: { id?: string; name: string; price_paise: number; is_active?: boolean }[];
	modifier_groups?: unknown;
	combo?: unknown;
	location_prices?: unknown;
	available_from?: string | null;
	available_until?: string | null;
};

/** The item's add-on groups that have something to pick. */
export const groupsOf = (item: ItemLike): ModifierGroup[] =>
	((item.modifier_groups ?? []) as ModifierGroup[]).filter((g) => (g.modifiers ?? []).length);

export const comboOf = (item: ItemLike): Combo | null => (item.is_combo && item.combo ? (item.combo as Combo) : null);

/** Items that open the options sheet: add-ons to pick, or a combo. */
export const hasOptions = (item: ItemLike): boolean => groupsOf(item).length > 0 || !!comboOf(item);

/** Catalogue price for one item (and size) at a location; a location price wins, as on the server. */
export function basePrice(item: ItemLike, variant: string | null, location: string): number {
	const prices = (item.location_prices ?? []) as { location: string; variant: string | null; price_paise: number }[];
	const hit = prices.find((p) => p.location === location && (p.variant ?? null) === (variant ?? null));
	if (hit) return hit.price_paise;
	const v = variant ? item.variants?.find((x) => x.id === variant) : undefined;
	return v ? v.price_paise : item.price_paise;
}

/** "Lime soda (Large)": a combo option's item, with its size when it has one. */
export function optionName(option: { item: string; item_name: string; variant: string | null }, items: ItemLike[]): string {
	if (!option.variant) return option.item_name;
	const size = items.find((i) => i.id === option.item)?.variants?.find((v) => v.id === option.variant)?.name;
	return size ? `${option.item_name} (${size})` : option.item_name;
}

/** Same item, size, price, add-ons, combo picks, note and person who served it = the same bill line. */
export function lineKey(item: string, sel: Pick<Selection, 'variant' | 'open' | 'modifiers' | 'choices' | 'note' | 'staff'>): string {
	const mods = [...sel.modifiers].sort().join(',');
	const picks = sel.choices
		.filter((c) => c.options.length)
		.map((c) => `${c.choice}:${[...c.options].sort().join('+')}`)
		.sort()
		.join(',');
	return `${item}|${sel.variant ?? ''}|${sel.open ?? ''}|${mods}|${picks}|${sel.note.trim()}|${sel.staff ?? ''}`;
}

/** "07:30:00" -> "07:30". */
export const hhmm = (time: string | null | undefined): string => (time ?? '').slice(0, 5);

/** Current wall-clock time ("HH:MM:SS") in the business's time zone. */
export function clockIn(timeZone: string): string {
	try {
		return new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).format(new Date());
	} catch {
		const d = new Date();
		return [d.getHours(), d.getMinutes(), d.getSeconds()].map((n) => String(n).padStart(2, '0')).join(':');
	}
}

/** Off sale right now because of its selling hours (the server checks the same: only when both are set). */
export function outsideHours(item: ItemLike, now: string): boolean {
	const from = item.available_from;
	const until = item.available_until;
	return !!from && !!until && !(from <= now && now <= until);
}

/** A GSTIN as typed ("27abcde 1234f1z0") -> "27ABCDE1234F1Z0". The server checks format, state and check digit. */
export const cleanGstin = (raw: string): string => raw.replace(/[\s-]/g, '').toUpperCase();
