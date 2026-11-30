// Ads: shapes, words and small helpers shared by the Ads page, its cards and the add/edit sheet.
import { readError, type FieldErrors } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import type { AdBrief } from '#lib/display/ad.ts';
import { rupees } from '#lib/format.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';

export type Ad = components['schemas']['Ad'];
export type AdBody = components['schemas']['AdRequest'];
export type Category = components['schemas']['BlockedEnum'];
export type Pay = components['schemas']['PayEnum'];
export type Kind = components['schemas']['AdKindEnum'];
export type Status = components['schemas']['AdStatusEnum'];
export type Slot = 'customer_screen' | 'receipt' | 'ebill';

export const SLOTS: Slot[] = ['customer_screen', 'receipt', 'ebill'];
export const CATEGORIES: Category[] = ['food', 'drinks', 'fitness', 'beauty', 'education', 'finance', 'retail', 'services', 'events', 'other'];
export const PAYS: Pay[] = ['per_month', 'per_1000_views', 'free'];
export const LIMITS = { title: 60, body: 160, cta: 30, code: 20, advertiser: 120, contact: 120 } as const;
export const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
export const IMAGE_MAX = 8_000_000;

export type Settings = { enabled: boolean; partners: boolean; blocked: Category[] };
/** GET /api/ads/: this month's numbers and the settings (the schema calls it a plain object). */
export type Overview = {
	live: number;
	pending: number;
	views_month: number;
	views_by_slot: Record<Slot, number>;
	earned_month_paise: number;
	settings: Settings;
	slots: Slot[];
	categories: Category[];
};

/** What a card says about an ad right now: its status, or why a live ad is not showing. */
export type Showing = 'live' | 'paused' | 'pending' | 'rejected' | 'scheduled' | 'ended' | 'blocked' | 'off' | 'partners_off';

export const slotsOf = (ad: Pick<Ad, 'slots'>): Slot[] =>
	Array.isArray(ad.slots) ? SLOTS.filter((s) => (ad.slots as unknown[]).includes(s)) : [];

/** Today on this device, as the server writes dates (yyyy-mm-dd). */
export function today(): string {
	const d = new Date();
	return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function showing(ad: Ad, settings: Settings | null, day = today()): Showing {
	const status = ad.status ?? 'live';
	if (status !== 'live') return status;
	if (settings && !settings.enabled) return 'off';
	if (settings && ad.kind === 'partner' && !settings.partners) return 'partners_off';
	if (settings && ad.category && settings.blocked.includes(ad.category as Category)) return 'blocked';
	if (ad.starts_on && ad.starts_on > day) return 'scheduled';
	if (ad.ends_on && ad.ends_on < day) return 'ended';
	return 'live';
}

export const SHOWING_STYLE: Record<Showing, string> = {
	live: 'bg-success-100 text-success ring-success/25',
	paused: 'bg-surface text-ink-2 ring-rule-2',
	pending: 'bg-warning-100 text-warning ring-warning/25',
	rejected: 'bg-danger-100 text-danger ring-danger/25',
	scheduled: 'bg-info-100 text-info ring-info/25',
	ended: 'bg-surface text-slate ring-rule-2',
	blocked: 'bg-surface text-ink-2 ring-rule-2',
	off: 'bg-surface text-ink-2 ring-rule-2',
	partners_off: 'bg-surface text-ink-2 ring-rule-2'
};

export function showingLabel(state: Showing, ad: Ad): string {
	if (state === 'scheduled' && ad.starts_on) return t('ads.state.scheduled', { date: shortDate(ad.starts_on) });
	return t(`ads.state.${state}`);
}

/** Whole rupees for the numbers people glance at: "₹1,159", not "₹1,159.25". */
export const roundRupees = (paise: number | null | undefined) => rupees(Math.round((paise ?? 0) / 100) * 100);

/** "₹250 per 1,000 views", "₹2,000 a month", "No charge". */
export function payLabel(pay: Pay | undefined, ratePaise: number | undefined): string {
	if (!pay || pay === 'free' || !ratePaise) return t('ads.pay.free_label');
	return t(pay === 'per_month' ? 'ads.pay.per_month_label' : 'ads.pay.per_1000_label', { amount: rupees(ratePaise) });
}

export function shortDate(iso: string): string {
	const d = new Date(`${iso}T00:00:00`);
	return Number.isNaN(d.getTime()) ? iso : new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short' }).format(d);
}

/** "Always", "From 1 Dec", "Till 30 Nov", "1 Dec to 31 Dec". */
export function runsLabel(ad: Pick<Ad, 'starts_on' | 'ends_on'>): string {
	const from = ad.starts_on ? shortDate(ad.starts_on) : '';
	const till = ad.ends_on ? shortDate(ad.ends_on) : '';
	if (from && till) return t('ads.runs.between', { from, till });
	if (till) return t('ads.runs.till', { date: till });
	if (from) return t('ads.runs.from', { date: from });
	return t('ads.runs.always');
}

export const slotLabel = (slot: Slot) => t(`ads.slot.${slot}`);
export const categoryLabel = (c: string) => t(`ads.cat.${c}`);

/** The ad as the customer sees it (for the previews). */
export function briefOf(ad: Pick<Ad, 'kind' | 'advertiser' | 'title' | 'body' | 'cta' | 'code' | 'url'> & { id?: string; image_url?: string }): AdBrief {
	return {
		id: ad.id ?? 'draft',
		kind: ad.kind === 'partner' ? 'partner' : 'own',
		advertiser: ad.advertiser ?? '',
		title: ad.title || t('ads.f.title_placeholder'),
		body: ad.body ?? '',
		cta: ad.cta ?? '',
		code: ad.code ?? '',
		url: ad.url ?? '',
		image_url: ad.image_url ?? ''
	};
}

/** "2,000" or "2000.50" typed in rupees, to paise; null when it is not a number. */
export function toPaise(text: string): number | null {
	const clean = text.replace(/[₹,\s]/g, '');
	if (!clean) return 0;
	if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null;
	return Math.round(Number(clean) * 100);
}

export const rupeeText = (paise: number | undefined) => (paise ? String(paise / 100) : '');

// ---- talking to the server ------------------------------------------------------------------------------------------
export type Problem = { message: string; fields: FieldErrors };
export type Result<T> = { data: T; problem: null; status: number } | { data: null; problem: Problem; status: number };

export async function run<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<Result<T>> {
	try {
		const { data, error, response } = await request;
		if (response.ok) return { data: (data ?? null) as T, problem: null, status: response.status };
		const { message, fields } = readError(error);
		const fallback = response.status === 403 ? t('ads.not_allowed') : response.status >= 502 && response.status <= 504 ? t('ads.offline') : t('common.error');
		return { data: null, problem: { message: message || (Object.keys(fields).length ? '' : fallback), fields }, status: response.status };
	} catch {
		return { data: null, problem: { message: t('ads.offline'), fields: {} }, status: 0 };
	}
}

/** Everything the server said, as one sentence for a notice. */
export function sayProblem(problem: Problem | null): string {
	if (!problem) return '';
	return [problem.message, ...Object.values(problem.fields)].filter(Boolean).join(' ') || t('common.error');
}

export function fileForm(field: string, file: File): FormData {
	const form = new FormData();
	form.append(field, file);
	return form;
}
