// The accounts pack for the chartered accountant (backend: money/ca.py, GET /api/money/ca-pack/).
// The payload is typed as a loose object in the API schema; this is its real shape. Money is integer paise.
import { api } from '#lib/api/client.ts';
import { readError } from '#lib/api/errors.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';

export type CaProfitMonth = {
	year: number;
	month: number;
	bills: number;
	sales_paise: number;
	net_sales_paise: number;
	cost_of_goods_paise: number;
	gross_profit_paise: number;
	operating_expenses_paise: number;
	net_profit_paise: number;
};

export type CaIdentity = {
	trade_name: string;
	legal_name: string;
	legal_name_recorded: boolean;
	gstin: string;
	pan: string;
	gstins: string[];
	scheme: string;
	state: string;
	address: string;
	financial_year: string;
	period: string;
	as_at: string;
	to_date: boolean;
};

export type CaPack = {
	label: string;
	start: string;
	end: string;
	as_at: string;
	identity: CaIdentity;
	checks: { level: 'info' | 'warning' | 'error'; text: string }[];
	receipts: {
		rows: { mode: string; payments: number; on_bills_paise: number; udhaar_collected_paise: number; refunds_paid_paise: number; net_paise: number }[];
		sales_total_paise: number;
		on_bills_total_paise: number;
		reconciles: boolean;
		split_bills: number;
	};
	gstr1: {
		b2b: {
			bill: string;
			date: string;
			gstin: string;
			buyer: string;
			place_of_supply: string;
			taxable_paise: number;
			cgst_paise: number;
			sgst_paise: number;
			igst_paise: number;
			total_paise: number;
		}[];
		b2b_count: number;
		b2cs: { place_of_supply: string; rate_pct: number; supply: string; taxable_paise: number; tax_paise: number; credit_notes_taxable_paise: number }[];
		hsn: { hsn: string; description: string; rate_pct: number; qty: number; taxable_paise: number; tax_paise: number; total_paise: number }[];
		credit_notes: { credit_note: string; date: string; against_bill: string; gstin: string; amount_paise: number; reason: string }[];
		documents: { first: string | null; last: string | null; issued: number; cancelled: number };
		totals: { bills: number; taxable_paise: number; cgst_paise: number; sgst_paise: number; igst_paise: number; total_paise: number };
	};
	gstr3b: {
		outward_taxable_paise: number;
		output_tax_paise: number;
		credit_notes_paise: number;
		itc_purchases_paise: number;
		itc_expenses_paise: number;
		itc_total_paise: number;
		itc_ineligible_paise: number;
		itc_reason: string;
		rcm: { taxable_paise: number; cgst_paise: number; sgst_paise: number; igst_paise: number; tax_paise: number };
		rcm_cash_paise: number;
		output_after_itc_paise: number;
		net_payable_paise: number;
		note: string;
	};
	registers: {
		sales: { rows: number; total_paise: number };
		purchases: { rows: number; total_paise: number };
		expenses: { rows: number; total_paise: number };
		salaries: { rows: number; total_paise: number };
		cash_book: { rows: number };
	};
	receivables_paise: number;
	receivables: { customer: string; phone: string; balance_paise: number }[];
	payables_paise: number;
	payables: { supplier: string; balance_paise: number; overdue_days: number }[];
	profit_and_loss: CaProfitMonth[];
};

// ---- periods: a month (YYYY-MM) or an Indian financial-year quarter (YYYY-Qn, Q1 Apr–Jun … Q4 Jan–Mar) -------------

export type Mode = 'month' | 'quarter';
export type Period = { mode: Mode; month: string; quarter: string };

const pad = (n: number) => String(n).padStart(2, '0');

export function monthKey(d: Date): string {
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
}

export function shiftMonth(key: string, by: number): string {
	const [y, m] = key.split('-').map(Number);
	return monthKey(new Date(y, m - 1 + by, 1));
}

/** The financial-year quarter that holds a month: '2026-10' -> '2026-Q3', '2027-02' -> '2026-Q4'. */
export function quarterOf(month: string): string {
	const [y, m] = month.split('-').map(Number);
	return m >= 4 ? `${y}-Q${Math.floor((m - 4) / 3) + 1}` : `${y - 1}-Q4`;
}

export function shiftQuarter(key: string, by: number): string {
	const [fy, q] = key.split('-Q').map(Number);
	const n = fy * 4 + (q - 1) + by;
	return `${Math.floor(n / 4)}-Q${(n % 4) + 1}`;
}

/** The months a quarter covers, first and last, as YYYY-MM. */
export function quarterMonths(key: string): { first: string; last: string; fy: number; q: number } {
	const [fy, q] = key.split('-Q').map(Number);
	const firstMonth = { 1: 4, 2: 7, 3: 10, 4: 1 }[q] ?? 4;
	const year = q === 4 ? fy + 1 : fy;
	const first = `${year}-${pad(firstMonth)}`;
	return { first, last: shiftMonth(first, 2), fy, q };
}

/** "October 2026" or, for a quarter, "Oct – Dec 2026" in the UI language. */
export function periodName(p: Period): string {
	const fmt = (key: string, opts: Intl.DateTimeFormatOptions) => {
		const [y, m] = key.split('-').map(Number);
		return new Intl.DateTimeFormat(i18n.locale, opts).format(new Date(y, m - 1, 1));
	};
	if (p.mode === 'month') return fmt(p.month, { month: 'long', year: 'numeric' });
	const { first, last } = quarterMonths(p.quarter);
	const sameYear = first.slice(0, 4) === last.slice(0, 4);
	return `${fmt(first, sameYear ? { month: 'short' } : { month: 'short', year: 'numeric' })} – ${fmt(last, { month: 'short', year: 'numeric' })}`;
}

/** "2026-27" for the financial year that starts in April 2026. */
export const fyName = (fy: number) => `${fy}-${String(fy + 1).slice(2)}`;

// ---- API ------------------------------------------------------------------------------------------------------------

type Query = { month?: string; quarter?: string; download?: boolean; location?: string };

function query(p: Period, location: string, download = false): Query {
	return {
		...(p.mode === 'month' ? { month: p.month } : { quarter: p.quarter }),
		...(location ? { location } : {}),
		...(download ? { download: true } : {})
	};
}

/** The server's words for a failed call; '' when it could not be reached (the caller says so in its own words). */
function problem(status: number, error: unknown): string {
	if (!status || status === 502 || status === 504) return '';
	return readError(error).message || t('common.error');
}

export async function fetchPack(p: Period, location: string): Promise<{ data: CaPack | null; error: string | null }> {
	try {
		// `location` is read by the server (money/views.py _location_ids) but is not in the generated schema.
		const { data, error, response } = await api.GET('/api/money/ca-pack/', { params: { query: query(p, location) as { month?: string } } });
		if (!response.ok || !data) return { data: null, error: problem(response.status, error) };
		return { data: data as unknown as CaPack, error: null };
	} catch {
		return { data: null, error: '' };
	}
}

/** Fetches the ZIP with the signed-in session and saves it under the server's filename. */
export async function downloadPack(p: Period, location: string): Promise<{ file: string | null; error: string | null }> {
	try {
		const { data, error, response } = await api.GET('/api/money/ca-pack/', {
			params: { query: query(p, location, true) as { month?: string; download?: boolean } },
			parseAs: 'blob'
		});
		if (!response.ok || !(data instanceof Blob)) return { file: null, error: problem(response.status, error) };
		const header = response.headers.get('Content-Disposition') ?? '';
		let file = /filename="?([^";]+)"?/i.exec(header)?.[1] ?? `accounts-pack-${p.mode === 'month' ? p.month : p.quarter}.zip`;
		const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)?.[1];
		if (encoded) {
			try {
				file = decodeURIComponent(encoded);
			} catch {
				// keep the plain filename
			}
		}
		const url = URL.createObjectURL(data);
		const a = document.createElement('a');
		a.href = url;
		a.download = file;
		document.body.appendChild(a);
		a.click();
		a.remove();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
		return { file, error: null };
	} catch {
		return { file: null, error: '' };
	}
}
