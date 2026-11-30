// Shapes and small helpers for the Credits & usage screen (backend: metering/views.py, metering/purchases.py).
// Credits come as decimal strings; money is integer paise.
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber } from '#lib/format.ts';
import { t, tFirst } from '#lib/i18n/index.svelte.ts';

export type Summary = components['schemas']['CreditsSummary'];
export type Pack = components['schemas']['PackOut'];
export type Packs = components['schemas']['PacksOut'];
export type Purchase = components['schemas']['CreditPurchase'];
export type PackKey = components['schemas']['PackEnum'];
export type PurchaseStatus = components['schemas']['OnlinePaymentStatusEnum'];

/** Await an API call without throwing: `data` when it worked, else the error body and HTTP status (0 = offline). */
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

/** What to tell the person when a call failed: the server's words, or that it could not be reached. */
export function problem(result: { error: unknown; status: number }): string {
	if (!result.status || result.status === 502 || result.status === 504) return t('credits.offline');
	const { message, fields } = readError(result.error);
	return [message, ...Object.entries(fields).filter(([k]) => k !== 'code').map(([, v]) => v)].filter(Boolean).join(' ') || t('common.error');
}

/**
 * Whole days the balance lasts at this month's pace (credits used so far ÷ days gone, today included).
 * null when nothing has been used this month, so there is no pace yet.
 */
export function daysLeft(summary: Summary, now = new Date()): number | null {
	const used = Number(summary.used_this_month);
	const balance = Number(summary.balance);
	if (!(used > 0)) return null;
	const perDay = used / Math.max(1, now.getDate());
	return Math.max(0, Math.floor(balance / perDay));
}

/** A typical AI answer (about 3,000 words of context in, 500 out) and one WhatsApp offer, in credits. */
export function unitCosts(rates: Summary['rates'] | undefined): { answer: number; offer: number } {
	const chat = rates?.find((r) => r.feature === 'ai.chat')?.per_unit;
	const answer = chat ? 3000 * Number(chat.input_tokens ?? 0) + 500 * Number(chat.output_tokens ?? 0) : 0;
	const offer = Number(rates?.find((r) => r.feature === 'whatsapp.marketing')?.per_unit.messages ?? 0);
	return { answer: answer > 0 ? answer : 2.2, offer: offer > 0 ? offer : 1 };
}

/** Round to a number people say out loud: 227 -> 230, 1,091 -> 1,100. */
export function roundish(n: number): number {
	if (n < 100) return Math.max(1, Math.round(n / 5) * 5);
	if (n < 1000) return Math.round(n / 10) * 10;
	return Math.round(n / 50) * 50;
}

/** How much more a pack gives than the smallest one, in whole percent (0 for the smallest). */
export function extraPercent(pack: Pack, packs: Pack[]): number {
	const base = Math.max(...packs.map((p) => p.price_paise / p.credits));
	return Math.max(0, Math.round(((pack.credits * base) / pack.price_paise - 1) * 100));
}

/** The pack with the lowest price per credit (only worth a badge when there is a choice). */
export function bestPack(packs: Pack[]): string {
	if (packs.length < 2) return '';
	return [...packs].sort((a, b) => a.price_paise / a.credits - b.price_paise / b.credits)[0].key;
}

/** A purchase still marked pending after its QR ran out is, for the person, expired. */
export function shownStatus(p: Purchase, now = Date.now()): PurchaseStatus {
	const status = p.status ?? 'pending';
	if (status === 'pending' && p.expires_at && Date.parse(p.expires_at) <= now) return 'expired';
	return status;
}

export const mmss = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

// ---- the usage log (GET /api/credits/usage/) ----------------------------------------------------------------------------

export type UsagePage = components['schemas']['UsagePageOut'];
export type UsageRow = components['schemas']['UsageRowOut'];
export type UsageQuery = { since: string; until: string; person: string; feature: string };

/** The person filter for uses nobody asked for, and the "what" filter for credits that came in (metering/usage.py). */
export const AUTO = 'auto';
export const ADDED = 'added';

const pad = (n: number) => String(n).padStart(2, '0');
export const isoDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const monthStart = (d = new Date()) => isoDate(new Date(d.getFullYear(), d.getMonth(), 1));

/** The filters as query parameters; empty ones are left out. */
export function usageParams(q: UsageQuery) {
	return {
		...(q.since ? { since: q.since } : {}),
		...(q.until ? { until: q.until } : {}),
		...(q.person ? { person: q.person } : {}),
		...(q.feature ? { feature: q.feature } : {})
	};
}

/** What a row is, in the UI language: "AI answer", "WhatsApp offer", "Credits bought"… */
export function usageWhat(row: Pick<UsageRow, 'kind' | 'feature' | 'what'>): string {
	return row.kind === 'consume' ? tFirst([`credits.use.${row.feature}`], row.what) : tFirst([`credits.kind.${row.kind}`], row.what);
}

/** A "what" filter option in the UI language. */
export function usageOption(option: { key: string; label: string }): string {
	return option.key === ADDED ? t('credits.usage.added_filter') : tFirst([`credits.use.${option.key}`], option.label);
}

/** Who a row was for: the person, "Vidhura (automatic)", or a dash when nobody is known (an older purchase). */
export function usageWho(row: Pick<UsageRow, 'who' | 'automatic'>): string {
	return row.who || (row.automatic ? t('credits.usage.auto') : '—');
}

/** "−2.4" for a use, "+500" for credits that came in (two decimals under one credit). */
export function signedCredits(value: string | number): string {
	const n = Number(value);
	const size = Math.abs(n);
	const text = formatNumber(size, size < 1 ? 2 : 1);
	return `${n < 0 ? '−' : '+'}${text}`;
}
