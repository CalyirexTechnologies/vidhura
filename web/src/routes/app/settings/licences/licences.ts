// Licences & renewals (backend: compliance/views.py, compliance/catalogue.py, compliance/services.py).
import type { components } from '#lib/api/schema.ts';
import { i18n, t, tFirst } from '#lib/i18n/index.svelte.ts';

export type Licence = components['schemas']['Licence'];
export type Kind = components['schemas']['LicenceKindOut'];
export type KindKey = components['schemas']['LicenceWriteKindEnum'];
export type LicenceBody = components['schemas']['LicenceWriteRequest'];
export type Status = Licence['status'];

export const kindLabel = (key: string, fallback: string) => tFirst([`lic.kind.${key}`], fallback);
/** The licence's own name, else its kind in the UI language. */
export const licenceName = (l: Licence) => l.name || kindLabel(l.kind, l.label);
export const kindHint = (key: string, fallback: string) => tFirst([`lic.hint.${key}`], fallback);

const pad = (n: number) => String(n).padStart(2, '0');

/** Today on this device as YYYY-MM-DD. */
export function todayKey(at = new Date()): string {
	return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`;
}

function parse(key: string): Date {
	const [y, m, d] = key.split('-').map(Number);
	return new Date(y, m - 1, d);
}

/** A day some days later (or earlier), as YYYY-MM-DD. */
export function addDays(key: string, days: number): string {
	const d = parse(key);
	return todayKey(new Date(d.getFullYear(), d.getMonth(), d.getDate() + days));
}

/** The day before the same date some months later: issued 1 Apr, 12 months -> valid till 31 Mar. */
export function validTill(fromKey: string, months: number): string {
	const d = parse(fromKey);
	return todayKey(new Date(d.getFullYear(), d.getMonth() + months, d.getDate() - 1));
}

/** "2026-12-15" -> "15 Dec 2026" in the UI language. */
export function dateLabel(key: string | null | undefined): string {
	if (!key) return '';
	return new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short', year: 'numeric' }).format(parse(key));
}

/** "12 days left", "Expires today", "Expired 3 days ago", "Doesn't expire". */
export function leftLabel(daysLeft: number | null): string {
	if (daysLeft === null) return t('lic.no_expiry');
	if (daysLeft < -1) return t('lic.expired_ago', { n: -daysLeft });
	if (daysLeft === -1) return t('lic.expired_yesterday');
	if (daysLeft === 0) return t('lic.today');
	if (daysLeft === 1) return t('lic.day_left');
	return t('lic.days_left', { n: daysLeft });
}

export function validityLabel(months: number | null): string {
	if (months === null) return t('lic.no_expiry');
	if (months % 12) return t('lic.valid_months', { n: months });
	return months === 12 ? t('lic.valid_year') : t('lic.valid_years', { n: months / 12 });
}

/** Chip colours per status; words always go with them. */
export const TONE: Record<Status, string> = {
	expired: 'bg-danger-100 text-danger',
	expiring: 'bg-warning-100 text-warning',
	ok: 'bg-surface text-ink-2'
};

/** The catalogue in picking order: what this business usually needs first, "Something else" last. */
export function pickable(kinds: Kind[]): { suggested: Kind[]; others: Kind[] } {
	const custom = kinds.filter((k) => k.key === 'custom');
	return {
		suggested: kinds.filter((k) => k.suggested && k.key !== 'custom'),
		others: [...kinds.filter((k) => !k.suggested && k.key !== 'custom'), ...custom]
	};
}

export function documentForm(file: File): FormData {
	const form = new FormData();
	form.append('document', file);
	return form;
}
