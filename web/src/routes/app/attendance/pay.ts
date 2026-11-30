// Salaries from attendance (backend: people/payroll.py, people/views.py PayrollView and PayProfilesView).
// Money is integer paise; months are YYYY-MM in the business's calendar.
import { readError } from '#lib/api/errors.ts';
import { formatNumber, rupees } from '#lib/format.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';
import { today } from './attendance.ts';

export type Basis = 'monthly' | 'daily' | 'hourly';
export const BASES: Basis[] = ['monthly', 'daily', 'hourly'];

/** One person in GET /api/people/payroll/. */
export type PayRow = {
	membership_id: string;
	name: string;
	role: string;
	basis: Basis;
	rate_paise: number;
	working_days: number;
	days_present: number;
	paid_leave_days: number;
	late_days: number;
	hours_worked: number;
	earned_paise: number;
	paid: boolean;
	expense_id: string | null;
};
export type Payroll = { month: string; people: PayRow[]; total_paise: number; unpaid_paise: number };
export type PayProfile = { membership: string; basis: Basis; amount_paise: number; working_days: number; commission_pct?: string | number | null };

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

export function problem(result: { error: unknown; status: number }): string {
	if (!result.status || result.status === 502 || result.status === 504) return t('att.pay.offline');
	const { message, fields } = readError(result.error);
	return [message, ...Object.entries(fields).filter(([key]) => key !== 'code').map(([, text]) => text)].filter(Boolean).join(' ') || t('common.error');
}

// ---- months ---------------------------------------------------------------------------------------------------------

export const thisMonth = () => today().slice(0, 7);

export function shiftMonth(key: string, by: number): string {
	const [y, m] = key.split('-').map(Number);
	const d = new Date(y, m - 1 + by, 1);
	return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

export function monthLabel(key: string, opts: Intl.DateTimeFormatOptions = { month: 'long', year: 'numeric' }): string {
	const [y, m] = key.split('-').map(Number);
	return new Intl.DateTimeFormat(i18n.locale, opts).format(new Date(y, (m || 1) - 1, 1));
}

// ---- the maths in words ---------------------------------------------------------------------------------------------

const days = (n: number) => formatNumber(n, 1);

/** "24 of 26 days present + 1 paid leave → ₹19,038 of ₹20,000". */
export function maths(r: PayRow): string {
	const earned = rupees(r.earned_paise);
	const rate = rupees(r.rate_paise);
	const leave = r.paid_leave_days ? t('att.pay.plus_leave', { n: days(r.paid_leave_days) }) : '';
	if (r.basis === 'monthly') {
		return t('att.pay.maths_monthly', { present: days(r.days_present), working: formatNumber(r.working_days), leave, earned, rate });
	}
	if (r.basis === 'daily') return t('att.pay.maths_daily', { present: days(r.days_present), leave, rate, earned });
	return t('att.pay.maths_hourly', { hours: formatNumber(r.hours_worked, 1), rate, earned });
}

/** Rupees typed by a person ("20,000", "800.50") -> paise. Anything unreadable or below zero -> NaN. */
export function toPaise(value: string): number {
	const n = Number(String(value).replace(/[,\s₹]/g, ''));
	return Number.isFinite(n) && n >= 0 ? Math.round(n * 100) : NaN;
}

export const rupeeInput = (paise: number | null | undefined) => (!paise ? '' : paise % 100 ? (paise / 100).toFixed(2) : String(paise / 100));
