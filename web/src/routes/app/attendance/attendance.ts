// Shapes the API types only as generic dicts (people/views.py, people/services.py), and small date/time helpers.
// Dates are the business's local calendar days as YYYY-MM-DD; never go through UTC.
import { i18n, t } from '#lib/i18n/index.svelte.ts';

export type ShiftToday = { start: string; end: string; location: string };
export type MonthSummary = { year: number; month: number; days_present: number; late_days: number; hours_worked: number; leave_days: number };
export type BoardShift = { start: string; end: string };
export type BoardStatus = 'not_in' | 'late' | 'in' | 'due' | 'out' | 'on_leave' | 'absent' | 'off';

/** 400 bodies from POST /api/people/clock/: {detail, code?}. */
export type ClockError = { detail?: string; code?: string };

const pad = (n: number) => String(n).padStart(2, '0');

export function isoDate(d: Date): string {
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function today(): string {
	return isoDate(new Date());
}

export function parseIso(iso: string): Date {
	const [y, m, d] = iso.split('-').map(Number);
	return new Date(y, (m || 1) - 1, d || 1);
}

export function addDays(iso: string, days: number): string {
	const d = parseIso(iso);
	d.setDate(d.getDate() + days);
	return isoDate(d);
}

/** The Monday of the week that holds this day (the rota runs Monday to Sunday). */
export function weekStart(iso: string): string {
	const d = parseIso(iso);
	return addDays(iso, -((d.getDay() + 6) % 7));
}

/** Whole calendar days from a to b (b - a). */
export function daysBetween(a: string, b: string): number {
	return Math.round((parseIso(b).getTime() - parseIso(a).getTime()) / 86_400_000);
}

/** "Mon 23 Nov" style label in the UI language. */
export function dayLabel(iso: string, opts: Intl.DateTimeFormatOptions = { weekday: 'short', day: 'numeric', month: 'short' }): string {
	return new Intl.DateTimeFormat(i18n.locale, opts).format(parseIso(iso));
}

/** "09:00" or "09:00:00" -> "9:00 am" in the UI language. */
export function clockLabel(hhmm: string | null | undefined): string {
	if (!hhmm) return '';
	const [h, m] = hhmm.split(':').map(Number);
	return new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit' }).format(new Date(2000, 0, 1, h || 0, m || 0));
}

/** An ISO timestamp -> "9:12 am". */
export function timeOf(iso: string | null | undefined): string {
	if (!iso) return '';
	return new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit' }).format(new Date(iso));
}

/** Minutes -> "3 h 05 m" or "25 min". */
export function duration(minutes: number): string {
	const total = Math.max(0, Math.floor(minutes));
	const h = Math.floor(total / 60);
	return h ? t('att.dur.hm', { h, m: pad(total % 60) }) : t('att.dur.m', { m: total });
}

/** Days like 0.5, 1, 2.5 -> "½ day", "1 day", "2.5 days". */
export function daysText(days: number): string {
	if (days === 0.5) return t('att.half_day_short');
	const n = new Intl.NumberFormat(i18n.locale, { maximumFractionDigits: 1 }).format(days);
	return days === 1 ? t('att.one_day') : t('att.n_days', { n });
}
