// Marketing screen: types for the payloads the API schema leaves as plain objects (backend marketing/views.py,
// marketing/studio.py and marketing/emailing.py), and the helpers every tab shares (offers, money, returns, errors).
import { readError, type FieldErrors } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber, rupees } from '#lib/format.ts';
import { has, i18n, t } from '#lib/i18n/index.svelte.ts';

export type Offer = components['schemas']['Offer'];
export type OfferBody = components['schemas']['OfferRequest'];
export type Campaign = components['schemas']['Campaign'];
export type Post = components['schemas']['Post'];
export type Influencer = components['schemas']['Influencer'];
// Taken from the request shapes rather than the generated enum names, which change when the schema is regenerated.
export type InfluencerStatus = NonNullable<Influencer['status']>;
export type AudienceKey = components['schemas']['CampaignInRequest']['audience'];
export type Channel = components['schemas']['WriteInRequest']['channel'];
export type Quality = components['schemas']['ImageInRequest']['quality'];
export type Size = components['schemas']['ImageInRequest']['size'];
export type OfferKind = NonNullable<Offer['kind']>;
/** How a campaign goes out. */
export type SendBy = components['schemas']['CampaignInRequest']['channel'];
export type Contact = components['schemas']['ContactOut'];
export type MenuLink = components['schemas']['MenuLinkOut'];

export type Tab = 'overview' | 'campaigns' | 'email' | 'studio' | 'influencers' | 'offers';

/** One email audience (emailing.email_audiences): subscribers, table_scan, or a customer group, counting only people who said yes. */
export type EmailAudience = { key: AudienceKey; label: string; count: number };

/** GET /marketing/contacts/ (marketing/views.py ContactsView). While `email_ready` is false, emails are kept as previews. */
export type Contacts = {
	email_ready: boolean;
	total: number;
	subscribed: number;
	from_table_scan: number;
	audiences: EmailAudience[];
	contacts: Contact[];
};

/** The email audiences, in the order the builder shows them. */
export const EMAIL_AUDIENCES: AudienceKey[] = ['subscribers', 'table_scan'];

/** "1 customer" on WhatsApp; by email the list holds guests too, so "1 person". */
export const reachLabel = (n: number, by: SendBy | string | null | undefined) =>
	by === 'email' ? (n === 1 ? t('mkt.email.people_one') : t('mkt.email.people', { n: formatNumber(n) })) : peopleLabel(n);

/** Where an email came from: "Scanned the menu at Table 3", "At the counter", "Added by hand". */
export function contactSource(c: Pick<Contact, 'source' | 'resource_name' | 'location_name'>): string {
	if (c.source === 'table_scan') return c.resource_name ? t('mkt.email.src.table_at', { table: c.resource_name }) : t('mkt.email.src.table');
	if (c.source === 'bill') return t('mkt.email.src.bill');
	return t('mkt.email.src.manual');
}

/**
 * `results` on a campaign (studio.campaign_results). Only the people who got the message count: who came back inside
 * the window, their bills and spend. Bills where someone else used the code are kept apart. The cost is the messages
 * plus the discount the code gave; `return_x` is null while that is under ₹100.
 */
export type CampaignResults = {
	came_back: number;
	came_back_pct: number | null;
	bills: number;
	revenue_paise: number;
	used_code: number;
	discount_paise: number;
	cost_paise: number;
	total_cost_paise: number;
	others_used_code: number;
	others_revenue_paise: number;
	return_x: number | null;
	window_days: number;
	counting_until: string | null;
	still_counting: boolean;
	/** Older names for came_back and came_back_pct. */
	visits: number;
	conversion_pct: number | null;
};

/** "Came back: 3 of 43 (7%)". */
export function cameBack(r: Pick<CampaignResults, 'came_back' | 'came_back_pct'>, sent: number): string {
	const args = { n: formatNumber(r.came_back ?? 0), total: formatNumber(sent) };
	return r.came_back_pct === null || r.came_back_pct === undefined
		? t('mkt.res.came_back_nopct', args)
		: t('mkt.res.came_back', { ...args, pct: `${formatNumber(r.came_back_pct)}%` });
}

/** "Still counting till 5 Dec" or "Counted for 14 days". */
export function countingLabel(r: Pick<CampaignResults, 'still_counting' | 'counting_until' | 'window_days'>, sentAt: string | null): string {
	if (!r.counting_until) return '';
	if (r.still_counting) return t('mkt.res.counting', { date: dateLabel(r.counting_until) });
	const days = sentAt ? Math.round((new Date(r.counting_until).getTime() - new Date(sentAt).getTime()) / 86_400_000) : r.window_days;
	return t('mkt.res.counted', { n: formatNumber(days || r.window_days) });
}

/** `results` on a collaboration (studio.influencer_results): visits and sales from their code, and what reach cost. */
export type CreatorResults = {
	visits: number;
	revenue_paise: number;
	return_x: number | null;
	views?: number | null;
	reach?: number | null;
	engagement_pct?: number | null;
	cost_per_1000_views_paise?: number | null;
	cost_per_visit_paise?: number | null;
	visits_per_1000_views?: number | null;
};

/** The post numbers a collaboration carries (typed, read from a screenshot, or fetched from YouTube). */
export const METRICS = ['views', 'reach', 'likes', 'comments', 'shares', 'saves'] as const;
export type Metric = (typeof METRICS)[number];

export type Audience = { key: AudienceKey; label: string; count: number; customers: number; opted_in: number };

export type Overview = {
	campaigns: (CampaignResults & { name: string; sent_at: string | null; sent: number })[];
	influencers: (CreatorResults & { name: string; handle: string; fee_paise: number })[];
	spend_paise: number;
	revenue_paise: number;
	return_x: number | null;
	posts: number;
	audiences: Audience[];
};

/** One of the three AI drafts (POST /marketing/write/). */
export type Draft = { text: string; hashtags: string[]; image_idea: string };

export const AUDIENCES: AudienceKey[] = ['all', 'regular', 'occasional', 'new', 'slipping', 'lapsed', 'birthday', 'big_spenders', 'loyalty'];
export const PLATFORMS = ['instagram', 'youtube', 'facebook', 'other'] as const;
export const STATUSES: InfluencerStatus[] = ['planned', 'posted', 'done'];
export const QUALITIES: Quality[] = ['low', 'medium', 'high'];

/** Languages the AI can write in (studio.LANG_NAMES), each named in its own script. */
export const WRITE_LANGS: { code: string; native: string }[] = [
	{ code: 'en', native: 'English' },
	{ code: 'hi', native: 'हिन्दी' },
	{ code: 'kn', native: 'ಕನ್ನಡ' },
	{ code: 'te', native: 'తెలుగు' },
	{ code: 'ta', native: 'தமிழ்' },
	{ code: 'ml', native: 'മലയാളം' },
	{ code: 'mr', native: 'मराठी' },
	{ code: 'bn', native: 'বাংলা' },
	{ code: 'gu', native: 'ગુજરાતી' }
];

/** "Hindi · हिन्दी" in the UI language, or just "English". */
export function langOption(code: string): string {
	const lang = WRITE_LANGS.find((l) => l.code === code);
	const name = t(`mkt.lang.${code}`);
	return !lang || lang.native === name ? name : `${name} · ${lang.native}`;
}

// ---- words and numbers -------------------------------------------------------------------------------------------------

export const audienceLabel = (key: string, fallback = '') => (has(`mkt.aud.${key}`) ? t(`mkt.aud.${key}`) : fallback || key);
export const audienceHint = (key: string) => (has(`mkt.aud.${key}.hint`) ? t(`mkt.aud.${key}.hint`) : '');
/** Whole rupees, for summaries: ₹14,200. */
export const roundRupees = (paise: number | null | undefined) => rupees(Math.round((paise ?? 0) / 100) * 100);

/** "79×", or a dash when nothing was spent. */
export const timesBack = (x: number | null | undefined) => (x === null || x === undefined ? '—' : t('mkt.times', { x: formatNumber(x, 1) }));

export const visitsLabel = (n: number) => (n === 1 ? t('mkt.visits_one') : t('mkt.visits', { n: formatNumber(n) }));
export const peopleLabel = (n: number) => (n === 1 ? t('mkt.people_one') : t('mkt.people', { n: formatNumber(n) }));

/** Big counts the short way, in the UI language: 12K, 1.2L. A dash when unknown. */
export function compact(n: number | null | undefined): string {
	if (n === null || n === undefined) return '—';
	return new Intl.NumberFormat(i18n.locale, { notation: 'compact', maximumFractionDigits: 1 }).format(n);
}

/** "₹403", or a dash. Costs per view or visit, rounded to the rupee. */
export const costLabel = (paise: number | null | undefined) => (paise === null || paise === undefined ? '—' : roundRupees(paise));

/** "2 hours ago", "yesterday", "just now", in the UI language. */
export function timeAgo(iso: string | null | undefined): string {
	if (!iso) return '';
	const seconds = (new Date(iso).getTime() - Date.now()) / 1000;
	if (Number.isNaN(seconds)) return '';
	if (Math.abs(seconds) < 60) return t('mkt.ago.now');
	const rtf = new Intl.RelativeTimeFormat(i18n.locale, { numeric: 'auto', style: 'short' });
	const steps: [Intl.RelativeTimeFormatUnit, number][] = [
		['minute', 60],
		['hour', 3600],
		['day', 86400],
		['week', 604800],
		['month', 2629800],
		['year', 31557600]
	];
	let unit: Intl.RelativeTimeFormatUnit = 'minute';
	let size = 60;
	for (const [u, s] of steps) if (Math.abs(seconds) >= s) [unit, size] = [u, s];
	return rtf.format(Math.round(seconds / size), unit);
}

/** "Read from screenshot · 2 hr. ago". Empty when there are no numbers yet. */
export function metricsSource(source: string | null | undefined, at: string | null | undefined): string {
	if (!source || !has(`mkt.src.${source}`)) return '';
	const when = timeAgo(at);
	return when ? t('mkt.src.line', { source: t(`mkt.src.${source}`), when }) : t(`mkt.src.${source}`);
}

/** A YouTube video or Short link (the server can fetch its public numbers). */
export const isYouTube = (url: string | null | undefined) => /(?:youtube\.com\/(?:watch\?.*v=|shorts\/|embed\/)|youtu\.be\/)[A-Za-z0-9_-]{11}/.test(url ?? '');

/** "10% off" or "₹50 off". */
export function offerValue(offer: Pick<Offer, 'kind' | 'value'>): string {
	return offer.kind === 'flat' ? t('mkt.off.flat', { amount: rupees(offer.value) }) : t('mkt.off.percent', { n: formatNumber(offer.value) });
}

/** "10% off · bills of ₹300 or more · up to ₹100". */
export function offerRules(offer: Pick<Offer, 'kind' | 'value' | 'min_bill_paise' | 'max_discount_paise'>): string {
	const parts = [offerValue(offer)];
	if (offer.min_bill_paise) parts.push(t('mkt.off.min', { amount: rupees(offer.min_bill_paise) }));
	if (offer.kind !== 'flat' && offer.max_discount_paise) parts.push(t('mkt.off.max', { amount: rupees(offer.max_discount_paise) }));
	return parts.join(' · ');
}

/** Whether an offer works at the counter today. */
export function offerLive(offer: Offer): boolean {
	const day = today();
	if (offer.is_active === false) return false;
	if (offer.valid_from && day < offer.valid_from) return false;
	if (offer.valid_until && day > offer.valid_until) return false;
	if (offer.max_uses !== null && offer.max_uses !== undefined && offer.uses >= offer.max_uses) return false;
	return true;
}

/** The customer's first name in place of {name}, as the server does it. */
export const personalise = (message: string, name: string) => message.replaceAll('{name}', name);

const pad = (n: number) => String(n).padStart(2, '0');

/** Today on this device, as YYYY-MM-DD. */
export function today(): string {
	const d = new Date();
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** "18 Nov" (or with options) for a date or a date-time. */
export function dateLabel(iso: string | null | undefined, options: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short' }): string {
	if (!iso) return '';
	const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
	return Number.isNaN(d.getTime()) ? '' : new Intl.DateTimeFormat(i18n.locale, options).format(d);
}

/** A typed number: "1,000" and " 2.5 " both read; blank is null; anything else is NaN. */
export function readNumber(text: string | number | null | undefined): number | null {
	if (text === null || text === undefined) return null;
	const clean = String(text).replace(/[,₹\s]/g, '');
	if (!clean) return null;
	return /^\d*\.?\d+$/.test(clean) ? Number(clean) : NaN;
}

/** Rupees typed by a person, as paise. Null when blank, NaN when not a number. */
export function readPaise(text: string | number | null | undefined): number | null {
	const n = readNumber(text);
	return n === null || Number.isNaN(n) ? n : Math.round(n * 100);
}

/** Paise as rupees for an input box: "56", "1.2". */
export const paiseInput = (paise: number | null | undefined) => (paise === null || paise === undefined ? '' : String(Math.round(Number(paise)) / 100));

/** What a customer types at the counter: capitals and digits, no spaces, at most 20 characters. */
export const cleanCode = (text: string) => text.toUpperCase().replace(/[^A-Z0-9_-]/g, '').slice(0, 20);

/** A code made from a creator's handle: "@blr.foodie" -> "BLRFOODIE10". */
export function codeFromHandle(handle: string, value: number): string {
	const base = handle.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 16);
	return base ? `${base}${value || ''}`.slice(0, 20) : '';
}

/** Hashtags typed as "#chai #coffee, filter" -> ["chai", "coffee", "filter"]. */
export function readHashtags(text: string): string[] {
	return [...new Set(text.split(/[\s,]+/).map((h) => h.replace(/^#+/, '').trim()).filter(Boolean))].slice(0, 30);
}

export const hashtagText = (tags: string[]) => tags.map((h) => `#${h}`).join(' ');

// ---- offers ------------------------------------------------------------------------------------------------------------

export type OfferDraft = {
	code: string;
	name: string;
	kind: OfferKind;
	value: string;
	min_bill: string;
	max_discount: string;
	valid_from: string;
	valid_until: string;
	max_uses: string;
	is_active: boolean;
};

export function blankOffer(code = ''): OfferDraft {
	return { code, name: '', kind: 'percent', value: '10', min_bill: '', max_discount: '', valid_from: '', valid_until: '', max_uses: '', is_active: true };
}

export function offerDraft(o: Offer): OfferDraft {
	return {
		code: o.code,
		name: o.name,
		kind: o.kind ?? 'percent',
		value: o.kind === 'flat' ? paiseInput(o.value) : String(o.value),
		min_bill: o.min_bill_paise ? paiseInput(o.min_bill_paise) : '',
		max_discount: o.max_discount_paise ? paiseInput(o.max_discount_paise) : '',
		valid_from: o.valid_from ?? '',
		valid_until: o.valid_until ?? '',
		max_uses: o.max_uses ? String(o.max_uses) : '',
		is_active: o.is_active !== false
	};
}

/** The request body for an offer, or the problems with what was typed (keyed like the server's fields). */
export function offerBody(d: OfferDraft): { body: OfferBody | null; errors: FieldErrors } {
	const errors: FieldErrors = {};
	const code = cleanCode(d.code);
	if (!code) errors.code = t('mkt.offer.code_needed');
	let value = readNumber(d.value);
	if (d.kind === 'percent') {
		if (value === null || Number.isNaN(value) || !Number.isInteger(value) || value < 1 || value > 100) errors.value = t('mkt.offer.percent_bad');
	} else {
		value = readPaise(d.value);
		if (value === null || Number.isNaN(value) || value < 100) errors.value = t('mkt.offer.flat_bad');
	}
	const min = readPaise(d.min_bill);
	if (min !== null && Number.isNaN(min)) errors.min_bill_paise = t('mkt.f.number');
	const max = d.kind === 'percent' ? readPaise(d.max_discount) : null;
	if (max !== null && (Number.isNaN(max) || max <= 0)) errors.max_discount_paise = t('mkt.f.number');
	const uses = readNumber(d.max_uses);
	if (uses !== null && (Number.isNaN(uses) || !Number.isInteger(uses) || uses < 1)) errors.max_uses = t('mkt.f.whole');
	if (d.valid_from && d.valid_until && d.valid_until < d.valid_from) errors.valid_until = t('mkt.offer.dates_bad');
	if (Object.keys(errors).length) return { body: null, errors };
	const body: OfferBody = {
		code,
		name: d.name.trim() || offerValue({ kind: d.kind, value: value ?? 0 }),
		kind: d.kind,
		value: value ?? 0,
		min_bill_paise: min ?? 0,
		max_discount_paise: max,
		valid_from: d.valid_from || null,
		valid_until: d.valid_until || null,
		max_uses: uses,
		is_active: d.is_active
	};
	return { body, errors };
}

// ---- calling the API ---------------------------------------------------------------------------------------------------

export type Problem = { message: string; fields: FieldErrors };
export type Result<T> = { data: T; problem: null; status: number } | { data: null; problem: Problem; status: number };

/** One API call: the data, or the server's words (detail and field errors), or "can't reach the server". */
export async function run<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<Result<T>> {
	try {
		const { data, error, response } = await request;
		if (response.ok && data !== undefined) return { data: data as T, problem: null, status: response.status };
		const { message, fields } = readError(error);
		const fallback = response.status === 403 ? t('mkt.not_allowed') : response.status >= 502 && response.status <= 504 ? t('mkt.offline') : t('common.error');
		return { data: null, problem: { message: message || (Object.keys(fields).length ? '' : fallback), fields }, status: response.status };
	} catch {
		return { data: null, problem: { message: t('mkt.offline'), fields: {} }, status: 0 };
	}
}

/** Everything the server said, as one sentence for a notice. */
export function sayProblem(problem: Problem | null): string {
	if (!problem) return '';
	return [problem.message, ...Object.entries(problem.fields).filter(([k]) => k !== 'code').map(([, v]) => v)].filter(Boolean).join(' ') || t('common.error');
}

/** A multipart body with one file (openapi-fetch passes FormData through untouched). */
export function fileForm(field: string, file: File): FormData {
	const form = new FormData();
	form.append(field, file);
	return form;
}

export type AiProblem = { kind: 'credits' | 'down' | 'other'; message: string };

/** 402 = out of credits, 503 = the AI can't be reached; anything else in the server's words. */
export function aiProblem(res: { status: number; problem: Problem | null }, down = t('mkt.ai_down')): AiProblem {
	if (res.status === 402) return { kind: 'credits', message: t('mkt.ai_credits') };
	if (res.status === 503) return { kind: 'down', message: down };
	return { kind: 'other', message: sayProblem(res.problem) };
}
