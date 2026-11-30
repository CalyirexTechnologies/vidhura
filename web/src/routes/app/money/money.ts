// Shapes and small helpers for the Expenses & profit screen (backend: money/views.py, money/services.py).
// Money is integer paise. Dates are the business's local calendar days (YYYY-MM-DD); months are YYYY-MM.
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { has, i18n, t } from '#lib/i18n/index.svelte.ts';

export type Expense = components['schemas']['Expense'];
export type Category = components['schemas']['ExpenseCategory'];
export type Recurring = components['schemas']['Recurring'];
export type Main = components['schemas']['MainEnum'];
export type Kind = components['schemas']['ExpenseKindEnum'];
export type Status = components['schemas']['ExpenseStatusEnum'];
export type PaidBy = components['schemas']['ExpensePaidByEnum'];
export type Frequency = components['schemas']['RecurringFrequencyEnum'];

/** GET /api/money/recurring/status/ (typed as a loose object in the schema). */
export type BillState = 'overdue' | 'due_soon' | 'upcoming' | 'paid_up';
export type RecurringStatus = {
	id: string;
	name: string;
	amount_paise: number;
	frequency: Frequency;
	category: string;
	location: string;
	category_id: string;
	location_id: string;
	next_due: string | null;
	state: BillState;
	overdue_count: number;
};

/** One expense group in the monthly profit and loss. Amounts are before GST. */
export type ExpenseLine = {
	main: Main;
	label: string;
	amount_paise: number;
	budget_paise: number | null;
	counted_in_cost_of_goods: boolean;
};

/** One month of GET /api/money/profit/ (money/services.py profit_and_loss). */
export type ProfitMonth = {
	year: number;
	month: number;
	bills: number;
	sales_paise: number;
	net_sales_paise: number;
	cost_of_goods_paise: number;
	cost_coverage_pct: number | null;
	gross_profit_paise: number;
	expenses: ExpenseLine[];
	operating_expenses_paise: number;
	net_profit_paise: number;
	net_margin_pct: number | null;
	monthly_fixed_costs_paise: number;
	break_even_sales_paise: number | null;
};

/** POST /api/money/expenses/read-receipt/: what the AI read off the photo. Nothing is saved yet. */
export type ReceiptDraft = {
	vendor?: string;
	vendor_gstin?: string;
	bill_number?: string;
	spent_on?: string | null;
	amount_paise?: number;
	gst_paise?: number;
	main_category?: Main;
	note?: string;
	category?: string | null;
};

export const MAINS: Main[] = ['rent', 'salaries', 'utilities', 'supplies', 'packaging', 'repairs', 'marketing', 'admin'];
export const PAID_BY: PaidBy[] = ['upi', 'cash', 'card', 'bank', 'owner'];
export const FREQUENCIES: Frequency[] = ['monthly', 'weekly', 'quarterly', 'yearly'];

// The starter sub-categories carry the English group name (money/services.py install_starter). Show those in the UI
// language; names the owner typed stay as they are.
const MAIN_EN: Record<Main, string> = {
	rent: 'Rent',
	salaries: 'Salaries and wages',
	utilities: 'Electricity, water, gas, internet',
	supplies: 'Ingredients and supplies',
	packaging: 'Packaging',
	repairs: 'Repairs and maintenance',
	marketing: 'Marketing',
	admin: 'Admin, fees and other'
};

export const mainLabel = (main: string, fallback = ''): string => (has(`money.main.${main}`) ? t(`money.main.${main}`) : fallback || main);

export function categoryLabel(name: string, main: string): string {
	return MAIN_EN[main as Main] === name ? mainLabel(main, name) : name;
}

// ---- API calls ------------------------------------------------------------------------------------------------------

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
	// 0 = no connection; 502/504 = the dev proxy or a gateway couldn't reach the API.
	if (!result.status || result.status === 502 || result.status === 504) return t('money.offline');
	return messageOf(result.error) || t('common.error');
}

// ---- money ----------------------------------------------------------------------------------------------------------

/** Rupees typed by a person ("120.50", "1,200") -> paise. Anything unreadable or below zero -> 0. */
export function toPaise(value: string | number): number {
	const n = typeof value === 'number' ? value : Number(String(value).replace(/[,\s₹]/g, ''));
	return Number.isFinite(n) && n > 0 ? Math.round(n * 100) : 0;
}

/** Paise -> plain rupees for an input box: 12050 -> "120.50", 12000 -> "120", 0 -> "". */
export function rupeeInput(paise: number | null | undefined): string {
	if (!paise) return '';
	return paise % 100 ? (paise / 100).toFixed(2) : String(paise / 100);
}

/** Short money for chart axes: ₹500, ₹1.2K, ₹2.5L (Indian grouping). */
export function compactRupees(paise: number): string {
	const value = paise / 100;
	const sign = value < 0 ? '-' : '';
	const abs = Math.abs(value);
	if (abs < 1000) return `${sign}₹${Math.round(abs)}`;
	return `${sign}₹${new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 }).format(abs)}`;
}

/** Big totals read better in whole rupees. */
export const whole = (paise: number) => Math.round(paise / 100) * 100;

// ---- dates ----------------------------------------------------------------------------------------------------------

const pad = (n: number) => String(n).padStart(2, '0');

export function isoDate(d: Date): string {
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export const today = () => isoDate(new Date());

export function parseIso(iso: string): Date {
	const [y, m, d] = iso.split('-').map(Number);
	return new Date(y, (m || 1) - 1, d || 1);
}

/** "Sat 21 Nov" style label in the UI language. */
export function dayLabel(iso: string, opts: Intl.DateTimeFormatOptions = { weekday: 'short', day: 'numeric', month: 'short' }): string {
	return new Intl.DateTimeFormat(i18n.locale, opts).format(parseIso(iso));
}

export const thisMonth = () => today().slice(0, 7);

export function monthKey(year: number, month: number): string {
	return `${year}-${pad(month)}`;
}

export function shiftMonth(key: string, by: number): string {
	const [y, m] = key.split('-').map(Number);
	const d = new Date(y, m - 1 + by, 1);
	return monthKey(d.getFullYear(), d.getMonth() + 1);
}

/** "November 2026" (or "Nov" with { month: 'short' }) in the UI language. */
export function monthLabel(key: string, opts: Intl.DateTimeFormatOptions = { month: 'long', year: 'numeric' }, locale = i18n.locale): string {
	const [y, m] = key.split('-').map(Number);
	return new Intl.DateTimeFormat(locale, opts).format(new Date(y, (m || 1) - 1, 1));
}

// ---- locations ------------------------------------------------------------------------------------------------------

/** The location the Sell screen last used on this device: where the open cash drawer most likely is. */
export function counterLocation(ids: string[]): string {
	let saved: string | null = null;
	try {
		saved = localStorage.getItem('eq.sell.location');
	} catch {
		// per-device convenience only
	}
	return ids.find((id) => id === saved) ?? ids[0] ?? '';
}

// ---- receipt photos -------------------------------------------------------------------------------------------------

const READABLE = ['image/jpeg', 'image/png', 'image/webp'];
const MAX_SIDE = 2000;

/**
 * Phone photos can be huge or HEIC. The AI reads JPEG, PNG or WEBP under 5 MB, so anything else (or anything big)
 * is redrawn as a JPEG no wider than 2000 px. Falls back to the original file if the browser can't draw it.
 */
export async function receiptPhoto(file: File): Promise<File> {
	if (READABLE.includes(file.type) && file.size < 3_500_000) return file;
	try {
		const url = URL.createObjectURL(file);
		const img = new Image();
		img.src = url;
		await img.decode();
		const scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
		const canvas = document.createElement('canvas');
		canvas.width = Math.round(img.naturalWidth * scale);
		canvas.height = Math.round(img.naturalHeight * scale);
		canvas.getContext('2d')?.drawImage(img, 0, 0, canvas.width, canvas.height);
		URL.revokeObjectURL(url);
		const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85));
		if (!blob) return file;
		const name = file.name.replace(/\.[^.]+$/, '') || 'receipt';
		return new File([blob], `${name}.jpg`, { type: 'image/jpeg' });
	} catch {
		return file;
	}
}

/** A multipart body for the receipt endpoints (openapi-fetch passes FormData through untouched). */
export function receiptForm(file: File): { receipt: string } {
	const form = new FormData();
	form.append('receipt', file);
	return form as unknown as { receipt: string };
}
