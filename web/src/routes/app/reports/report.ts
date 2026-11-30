// Report payloads are typed as generic dicts in the API schema; these are their real shapes (sales/reports.py).
import { api } from '#lib/api/client.ts';
import { readError } from '#lib/api/errors.ts';
import { i18n } from '#lib/i18n/index.svelte.ts';

export type DayReport = {
	date: string;
	bills: number;
	sales_paise: number;
	net_sales_paise: number;
	gst_paise: number;
	discount_paise: number;
	refunded_paise: number;
	average_bill_paise: number;
	voided_bills: number;
	/** People who came, from the guest count taken at billing (only bills that have one), and what each spent. */
	guests: number;
	guest_bills: number;
	per_guest_paise: number | null;
	by_method: Record<string, number>;
	by_hour: number[];
	top_items: { name: string; qty: number; revenue_paise: number }[];
	same_day_last_week: { bills: number; sales_paise: number };
	normal_day_sales_paise: number | null;
};

export type ItemClass = 'star' | 'plowhorse' | 'puzzle' | 'dog';

export type ItemRow = {
	item_id: string | null;
	name: string;
	qty: number;
	sales_paise: number;
	revenue_paise: number;
	cost_paise: number;
	margin_paise: number;
	margin_pct: number | null;
	margin_per_unit_paise: number;
	class?: ItemClass;
};

export type ItemsReport = {
	days: number;
	items: ItemRow[];
	without_cost: { name: string; qty: number; revenue_paise: number }[];
};

export type GstReport = {
	start: string;
	end: string;
	bills: number;
	cgst_paise: number;
	sgst_paise: number;
	igst_paise: number;
	by_rate: { rate_pct: number; taxable_paise: number; tax_paise: number }[];
	by_hsn: { hsn: string; rate_pct: number; qty: number; taxable_paise: number; tax_paise: number }[];
};

export type MoneyReport = {
	date: string;
	discounts_by_person: { person: string; bills: number; discount_paise: number }[];
	voids: { bill_number: string; total_paise: number; reason: string }[];
	refunds: { credit_note: string; amount_paise: number; reason: string }[];
	drawers: { location: string; expected_paise: number | null; counted_paise: number | null; difference_paise: number }[];
};

export type RangeDay = {
	date: string;
	weekday: number; // 0 = Monday
	bills: number;
	sales_paise: number;
	net_sales_paise: number;
	discount_paise: number;
	guests: number;
	average_bill_paise: number;
};

export type RangeReport = {
	start: string;
	end: string;
	days: RangeDay[];
	sales_paise: number;
	bills: number;
	average_bill_paise: number;
	average_day_paise: number;
	/** People who came, from the guest count taken at billing (only bills that have one), and what each spent. */
	guests: number;
	guest_bills: number;
	per_guest_paise: number | null;
	days_open: number;
	best_day: { date: string; sales_paise: number } | null;
	by_weekday: { weekday: number; average_sales_paise: number }[];
};

/** Averages for one weekday and hour over the window (bills can be fractional). */
export type HourCell = { weekday: number; hour: number; bills: number; sales_paise: number };

export type HoursReport = { days: number; cells: HourCell[]; busiest: HourCell[]; quietest_open: HourCell[] };

export type UnsoldItem = {
	item_id: string;
	name: string;
	category: string;
	price_paise: number;
	last_sold_at: string | null;
	added_recently: boolean;
};

export type UnsoldReport = { days: number; items: UnsoldItem[]; active_items: number };

export type StaffRow = {
	membership_id: string | null;
	name: string;
	role: string;
	sales_paise: number;
	bills: number;
	lines: number;
	units: number;
	services: number;
	discount_given_paise: number;
	average_bill_paise: number;
};

export type StaffReport = { start: string; end: string; people: StaffRow[]; sales_paise: number };

export type TableRow = {
	id: string;
	name: string;
	floor: string;
	capacity: number;
	bills: number;
	guests: number;
	sales_paise: number;
	average_bill_paise: number;
	/** From the bill being opened to it being paid; null when no bill shows it. */
	average_minutes: number | null;
	parties_per_day: number;
};

export type TablesReport = {
	start: string;
	end: string;
	days_open: number;
	tables: TableRow[];
	by_mode: Record<'dine_in' | 'takeaway' | 'counter' | 'other', { bills: number; sales_paise: number }>;
	table_sales_paise: number;
};

export type ReportKind = 'day' | 'items' | 'gst' | 'money' | 'range' | 'hours' | 'unsold' | 'staff' | 'tables';

type Query = { date?: string; days?: number; start?: string; end?: string; location?: string };

/** Fetches /api/reports/<kind>/. Returns the report, or an error message ('' means "use the generic one"). */
export async function fetchReport<T>(kind: ReportKind, query: Query): Promise<{ data: T | null; error: string | null }> {
	const clean = Object.fromEntries(Object.entries(query).filter(([, v]) => v !== undefined && v !== '')) as Query;
	try {
		const { data, error } = await api.GET('/api/reports/{kind}/', { params: { path: { kind }, query: clean } });
		if (error || !data) return { data: null, error: readError(error).message };
		return { data: data.report as unknown as T, error: null };
	} catch {
		return { data: null, error: '' };
	}
}

/** Local calendar date as YYYY-MM-DD. */
export function isoDate(d: Date): string {
	return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function parseIso(iso: string): Date {
	const [y, m, d] = iso.split('-').map(Number);
	return new Date(y, (m || 1) - 1, d || 1);
}

export function shiftDate(iso: string, days: number): string {
	const d = parseIso(iso);
	d.setDate(d.getDate() + days);
	return isoDate(d);
}

export const today = () => isoDate(new Date());

/** Short money for chart axes: ₹500, ₹1.2K, ₹2.5L (Indian grouping). */
export function compactRupees(paise: number): string {
	const value = paise / 100;
	if (Math.abs(value) < 1000) return `₹${Math.round(value)}`;
	return `₹${new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 }).format(value)}`;
}

/** Percentage change from `base` to `now`, or null when there is nothing to compare with. */
export function change(now: number, base: number | null | undefined): number | null {
	if (!base) return null;
	return ((now - base) / base) * 100;
}

/** Round axis ticks in paise (1, 2 or 5 × a power of ten rupees), about three gridlines above zero. */
export function niceTicks(maxPaise: number): number[] {
	const rupeesMax = maxPaise / 100;
	if (rupeesMax <= 0) return [0];
	const raw = rupeesMax / 3;
	const mag = 10 ** Math.floor(Math.log10(raw));
	const r = raw / mag;
	const step = (r <= 1 ? 1 : r <= 2 ? 2 : r <= 5 ? 5 : 10) * mag;
	const out: number[] = [];
	for (let v = 0; v < rupeesMax + step; v += step) out.push(Math.round(v * 100));
	return out;
}

/** An SVG column with a rounded data-end (up to 4px) and a square foot on the baseline. */
export function columnPath(x: number, yTop: number, w: number, base: number): string {
	const r = Math.max(0, Math.min(4, w / 2, base - yTop));
	return `M${x},${base} V${yTop + r} Q${x},${yTop} ${x + r},${yTop} H${x + w - r} Q${x + w},${yTop} ${x + w},${yTop + r} V${base} Z`;
}

/** Weekday name with 0 = Monday, the way the server counts (1 Jan 2024 was a Monday). */
export function weekdayName(weekday: number, style: 'long' | 'short' = 'long'): string {
	return new Intl.DateTimeFormat(i18n.locale, { weekday: style }).format(new Date(2024, 0, 1 + weekday));
}

export const hourLabel = (h: number) => new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric' }).format(new Date(2000, 0, 1, h));

/** "7–8 pm" in the UI language. */
export function hourRange(h: number): string {
	if (h >= 23) return `${hourLabel(23)} – ${hourLabel(0)}`;
	try {
		return new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric' }).formatRange(new Date(2000, 0, 1, h), new Date(2000, 0, 1, h + 1));
	} catch {
		return `${hourLabel(h)} – ${hourLabel(h + 1)}`;
	}
}

/** "21 Nov" in the UI language. */
export const shortDate = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short' }).format(parseIso(iso));

/** Whole days from `iso` to today (local calendar). */
export function daysAgo(iso: string): number {
	const then = new Date(iso);
	const a = new Date(then.getFullYear(), then.getMonth(), then.getDate());
	const now = new Date();
	const b = new Date(now.getFullYear(), now.getMonth(), now.getDate());
	return Math.round((b.getTime() - a.getTime()) / 86_400_000);
}

/** The server takes up to a year (366 days), start first. */
export function rangeProblem(start: string, end: string): '' | 'order' | 'long' {
	if (!start || !end) return '';
	if (start > end) return 'order';
	return (parseIso(end).getTime() - parseIso(start).getTime()) / 86_400_000 > 366 ? 'long' : '';
}
