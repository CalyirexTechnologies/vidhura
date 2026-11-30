// Small helpers shared by the customer list and the customer sheet.
import { i18n, t, tFirst } from '#lib/i18n/index.svelte.ts';
import { ownWord } from '#lib/labels.ts';
import { app } from '#lib/state.svelte.ts';

/** What the add and edit forms hold; credit limit is typed in rupees. */
export type Draft = {
	phone: string;
	name: string;
	email: string;
	birthday_day: number | null;
	birthday_month: number | null;
	marketing_opt_in: boolean | null;
	notes: string;
	credit_limit: number | null;
	/** Numbers after the main one (a second mobile, a WhatsApp number). */
	other_phones: OtherPhone[];
};

export type PhoneLabel = 'mobile' | 'whatsapp' | 'home' | 'work' | 'other';
export type OtherPhone = { phone: string; label: PhoneLabel };
export const PHONE_LABELS: PhoneLabel[] = ['mobile', 'whatsapp', 'home', 'work', 'other'];

export const blankDraft = (): Draft => ({
	phone: '',
	name: '',
	email: '',
	birthday_day: null,
	birthday_month: null,
	marketing_opt_in: null,
	notes: '',
	credit_limit: null,
	other_phones: []
});

/** A message's status chip: orange for how far it got, amber for held back, red for failed (never green). */
export const MSG_STATUS_STYLE: Record<string, string> = {
	queued: 'bg-surface text-ink-2',
	sent: 'bg-success-100 text-success',
	delivered: 'bg-success-100 text-success',
	read: 'bg-success text-paper',
	held: 'bg-warning-100 text-warning',
	failed: 'bg-danger-100 text-danger'
};

export const SEGMENTS = ['new', 'regular', 'occasional', 'slipping', 'lapsed', 'prospect'] as const;

export const SEGMENT_STYLE: Record<string, string> = {
	new: 'bg-info-100 text-info',
	regular: 'bg-success-100 text-success',
	occasional: 'bg-surface text-ink-2',
	slipping: 'bg-warning-100 text-warning',
	lapsed: 'bg-danger-100 text-danger',
	prospect: 'bg-wash text-slate ring-1 ring-rule'
};

export const FLAG_STYLE: Record<string, string> = {
	big_spender: 'bg-accent-100 text-accent-txt',
	birthday_week: 'bg-info-100 text-info'
};

/** The business's own word ("Guests", "Clients") in English; the translated menu word in other languages. */
export function customerWord(plural: boolean): string {
	const vocab = app.session?.tenant.vocabulary ?? {};
	const own = plural ? vocab.customers : vocab.customer;
	if (i18n.lang === 'en' && own) return own;
	const chosen = ownWord(plural ? 'customers' : 'customer'); // a "Not listed" business's own word, in any language
	if (chosen) return chosen;
	const key = plural ? 'customers.word_plural' : 'customers.word';
	return tFirst([`${key}.${app.template}`, key], own ?? '');
}

/** +919876543210 -> "+91 98765 43210". Masked numbers (no contact permission) come back as "+91 ••••• 43210". */
export function phoneText(phone: string): string {
	if (/^\+91\d{10}$/.test(phone)) return `+91 ${phone.slice(3, 8)} ${phone.slice(8)}`;
	return phone;
}

export const isMasked = (phone: string) => phone.includes('•');

/** "today", "yesterday", "12 days ago", "3 months ago" in the chosen language. */
export function since(iso: string | null | undefined): string {
	if (!iso) return t('customers.never');
	const then = new Date(iso);
	const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
	const days = Math.round((start(new Date()) - start(then)) / 86_400_000);
	const rtf = new Intl.RelativeTimeFormat(i18n.locale, { numeric: 'auto' });
	if (days < 45) return rtf.format(-days, 'day');
	if (days < 365) return rtf.format(-Math.round(days / 30), 'month');
	return rtf.format(-Math.round(days / 365), 'year');
}

export function shortDate(iso: string | null | undefined): string {
	if (!iso) return '';
	return new Intl.DateTimeFormat(i18n.locale, { dateStyle: 'medium' }).format(new Date(iso));
}

export function monthName(m: number): string {
	return new Intl.DateTimeFormat(i18n.locale, { month: 'long' }).format(new Date(2000, m - 1, 1));
}

export function birthday(day: number | null | undefined, month: number | null | undefined): string {
	if (!day || !month) return '';
	return new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'long' }).format(new Date(2000, month - 1, day));
}

/** "250" or "249.50" typed in rupees -> paise. Null when empty or not a number. */
export function toPaise(rupees: string | number | null | undefined): number | null {
	if (rupees === null || rupees === undefined || String(rupees).trim() === '') return null;
	const n = Number(String(rupees).replace(/[,\s₹]/g, ''));
	return Number.isFinite(n) ? Math.round(n * 100) : null;
}

export const toRupees = (paise: number | null | undefined) => (paise === null || paise === undefined ? null : paise / 100);

/** What a customer owes, against their limit (the server's `udhaar` object on every customer). */
export type Udhaar = {
	balance_paise: number;
	owed_since: string | null;
	days_owed: number;
	credit_limit_paise: number | null;
	credit_left_paise: number | null;
	over_limit: boolean;
};

/** Udhaar older than this many days is shown in the warning colour. */
export const OLD_DEBT_DAYS = 30;

export function udhaarOf(c: { udhaar?: unknown; udhaar_paise: number; credit_limit_paise?: number | null }): Udhaar {
	const u = (c.udhaar ?? {}) as Partial<Udhaar>;
	const limit = u.credit_limit_paise ?? c.credit_limit_paise ?? null;
	const balance = u.balance_paise ?? c.udhaar_paise ?? 0;
	return {
		balance_paise: balance,
		owed_since: u.owed_since ?? null,
		days_owed: u.days_owed ?? 0,
		credit_limit_paise: limit,
		credit_left_paise: u.credit_left_paise ?? (limit === null ? null : Math.max(0, limit - Math.max(balance, 0))),
		over_limit: u.over_limit ?? (limit !== null && balance > limit)
	};
}

/** "for 12 days", "since today". */
export function owedFor(days: number): string {
	if (days <= 0) return t('customers.owed_today');
	return days === 1 ? t('customers.owed_days_one') : t('customers.owed_days', { n: days });
}

export type CustomerSort = 'recent' | 'most_owed' | 'oldest_debt';
