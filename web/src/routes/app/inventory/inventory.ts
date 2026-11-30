// Stock screen: types for the payloads the API schema leaves as plain objects (backend inventory/services.py),
// and the small helpers every tab shares (quantities, unit costs, days left, errors).
import { readError, type FieldErrors } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber, rupees } from '#lib/format.ts';
import { has, i18n, t } from '#lib/i18n/index.svelte.ts';

export type StockItem = components['schemas']['StockItem'];
export type Supplier = components['schemas']['Supplier'];
export type Movement = components['schemas']['Movement'];
export type Purchase = components['schemas']['Purchase'];
export type PurchaseLine = components['schemas']['PurchaseLineIO'];
export type PurchaseOrder = components['schemas']['PurchaseOrder'];
export type Count = components['schemas']['Count'];
export type CountLine = components['schemas']['CountLineIO'];
export type SupplierEntry = components['schemas']['SupplierEntry'];
// Taken from the request shapes rather than the generated enum names, which change when the schema is regenerated.
export type Unit = NonNullable<StockItem['unit']>;
export type Kind = NonNullable<StockItem['kind']>;
export type WasteReason = components['schemas']['WastageInRequest']['reason'];
export type PayMethod = components['schemas']['PayInRequest']['method'];

export type Tab = 'overview' | 'stock' | 'reorder' | 'purchases' | 'recipes' | 'suppliers' | 'wastage' | 'count';
export type LevelState = 'out' | 'low' | 'ok' | 'unset';

export const UNITS: Unit[] = ['kg', 'g', 'l', 'ml', 'pc'];
export const KINDS: Kind[] = ['ingredient', 'consumable', 'ready'];
export const REASONS: WasteReason[] = ['expired', 'spoiled', 'spilled', 'burnt', 'sample', 'staff', 'other'];
export const METHODS: PayMethod[] = ['upi', 'cash', 'bank', 'card'];
export const STATE_ORDER: Record<LevelState, number> = { out: 0, low: 1, ok: 2, unset: 3 };

/** One row of GET /items/levels/. */
export type Level = {
	id: string;
	name: string;
	kind: Kind;
	unit: Unit;
	group: string;
	on_hand: number;
	use_per_day: number;
	days_left: number | null;
	par_level: number | null;
	suggested_par: number | null;
	warn_level: number | null;
	state: LevelState;
	reorder_qty: number;
	pack_size: number;
	pack_name: string;
	cost_per_unit_paise: number | null;
	value_paise: number;
	reorder_cost_paise: number | null;
	supplier: string | null;
	supplier_name: string;
};

type Short = Pick<Level, 'name' | 'unit' | 'on_hand' | 'days_left' | 'reorder_qty' | 'supplier_name'>;

export type Balance = {
	id: string;
	name: string;
	phone: string;
	balance_paise: number;
	credit_days: number;
	due_on: string | null;
	overdue_days: number;
};

export type Overview = {
	out_of_stock: Short[];
	running_low: Short[];
	stock_value_paise: number;
	items_tracked: number;
	wastage_last_7_days: { item: string; qty: number; reason: string; value_paise: number | null }[];
	purchase_price_rises: { item: string; unit: Unit; old_paise: number; new_paise: number; change_pct: number }[];
	suppliers_owed: Balance[];
	orders_to_place: { supplier: string; items: number; approx_cost_paise: number }[];
	/** Stock that expires within 3 days, oldest batch used first: use these first. */
	expiring_soon?: Expiring[];
};

export type Expiring = { stock_item: string; unit: Unit; qty: number; expiry_on: string; days_left: number; value_paise: number | null };

/** When an order placed now would arrive, and the cut-off to make it ("YYYY-MM-DDTHH:MM", local). */
export type NextDelivery = { date: string; order_by: string | null };

export type SuggestionLine = {
	stock_item: string;
	name: string;
	unit: Unit;
	qty: number;
	state: LevelState;
	days_left: number | null;
	pack_name: string;
	cost_paise: number | null;
};
export type Suggestion = { supplier: string | null; supplier_name: string; lines: SuggestionLine[]; total_paise: number };

export type CostChange = { stock_item: string; unit: Unit; old_paise: number; new_paise: number; change_pct: number };
export type ItemCostChange = { item: string; old_paise: number; new_paise: number };
export type PostResult = { purchase: Purchase; cost_changes: CostChange[]; item_cost_changes: ItemCostChange[] };

export type InvoiceLine = {
	stock_item: string | null;
	stock_item_name: string;
	printed_name: string;
	qty: number;
	amount_paise: number;
	gst_paise: number;
};
export type InvoiceRead = {
	supplier: string | null;
	supplier_name: string;
	invoice_number: string;
	invoice_date: string | null;
	lines: InvoiceLine[];
};

export type RecipeRow = {
	item: string;
	name: string;
	category: string;
	kind: string;
	price_paise: number;
	cost_paise: number | null;
	has_recipe: boolean;
	lines: number;
	recipe_cost_paise: number | null;
};
export type RecipeLine = {
	variant: string | null;
	stock_item: string;
	stock_item_name: string;
	unit: Unit;
	qty: number;
	cost_paise: number | null;
};
export type RecipeSize = {
	variant: string | null;
	name: string;
	price_paise: number;
	recipe_cost_paise: number | null;
	cost_paise: number | null;
	uses_shared_recipe: boolean;
};
export type Recipe = {
	item: string;
	name: string;
	price_paise: number;
	lines: RecipeLine[];
	sizes: RecipeSize[];
	cost_changes?: ItemCostChange[];
};

export type Variance = {
	stock_item: string;
	unit: Unit;
	book: number;
	counted: number;
	difference: number;
	value_paise: number | null;
	reason: string;
};
export type FinishResult = { counted: number; variance: Variance[]; short_value_paise: number; count: Count };

// ---- words and numbers -------------------------------------------------------------------------------------------------

/** "1.5 kg", "250 ml", "12 pcs", "5.1 L". */
export function qty(value: number | null | undefined, unit: string): string {
	if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
	const n = formatNumber(value, 3);
	if (unit === 'pc') return t(Math.abs(Number(value)) === 1 ? 'inv.q.pc_one' : 'inv.q.pc', { n });
	return has(`inv.q.${unit}`) ? t(`inv.q.${unit}`, { n }) : `${n} ${unit}`;
}

/** The unit on its own, for input suffixes: kg, g, L, ml, pcs. */
export const unitName = (unit: string) => (has(`inv.unit.${unit}`) ? t(`inv.unit.${unit}`) : unit);

/** "₹56 / L", "₹1.20 / pc". Unit costs can be fractions of a paisa; shown to 2 decimals at most. */
export function perUnit(paise: number | null | undefined, unit: string): string {
	if (paise === null || paise === undefined) return '—';
	return t('inv.per_unit', { price: rupees(Math.round(Number(paise) * 100) / 100), unit: has(`inv.unit1.${unit}`) ? t(`inv.unit1.${unit}`) : unit });
}

/** Whole rupees, for summaries: ₹7,654. */
export const roundRupees = (paise: number | null | undefined) => rupees(Math.round((paise ?? 0) / 100) * 100);

/** "about 3 days left", "less than a day left", "none left". */
export function daysLeft(days: number | null | undefined): string {
	if (days === null || days === undefined) return '';
	if (days <= 0) return t('inv.days.none');
	if (days < 1) return t('inv.days.under_one');
	const n = Math.round(days);
	return n === 1 ? t('inv.days.one') : t('inv.days.n', { n: formatNumber(n) });
}

/** Share of the price left after cost, or null. */
export function margin(price: number | null | undefined, cost: number | null | undefined): number | null {
	if (!price || cost === null || cost === undefined) return null;
	return ((price - cost) / price) * 100;
}

const pad = (n: number) => String(n).padStart(2, '0');

// ---- supplier delivery days ----------------------------------------------------------------------------------------------

/** Weekday numbers as the server keeps them: 0 = Monday … 6 = Sunday. */
export const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;

/** "Mon", "Tue"… (1 Jan 2024 was a Monday). */
export const weekdayShort = (day: number) => new Intl.DateTimeFormat(i18n.locale, { weekday: 'short' }).format(new Date(2024, 0, 1 + day));

export const deliveryDays = (s: Supplier): number[] => (Array.isArray(s.delivery_days) ? (s.delivery_days as number[]) : []);

export const nextDelivery = (s: Supplier | undefined): NextDelivery | null => {
	const nd = s?.next_delivery as Partial<NextDelivery> | undefined;
	return nd?.date ? { date: nd.date, order_by: nd.order_by ?? null } : null;
};

/** "18:00" or "18:00:00" -> "6 pm"; "09:30" -> "9:30 am". */
export function timeLabel(hhmm: string | null | undefined): string {
	if (!hhmm) return '';
	const [h, m] = hhmm.split(':').map(Number);
	if (Number.isNaN(h)) return '';
	const d = new Date(2024, 0, 1, h, m || 0);
	return new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: m ? '2-digit' : undefined, hour12: true }).format(d);
}

/** "today", "tomorrow", or "Thu 27 Nov". */
export function dayWord(iso: string): string {
	const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
	const start = new Date();
	start.setHours(0, 0, 0, 0);
	const days = Math.round((d.getTime() - start.getTime()) / 86_400_000);
	if (days === 0) return t('inv.del.today');
	if (days === 1) return t('inv.del.tomorrow');
	return dateLabel(iso.slice(0, 10), { weekday: 'short', day: 'numeric', month: 'short' });
}

/** "Next delivery: Thu 27 Nov (order by 6 pm today)". */
export function nextDeliveryText(nd: NextDelivery | null): string {
	if (!nd) return '';
	const when = dateLabel(nd.date, { weekday: 'short', day: 'numeric', month: 'short' });
	if (!nd.order_by) return t('inv.del.next', { date: when });
	return t('inv.del.next_by', { date: when, time: timeLabel(nd.order_by.slice(11, 16)), day: dayWord(nd.order_by) });
}

/** "Mon, Thu" or "Every day". */
export function deliveryDaysText(days: number[]): string {
	if (!days.length) return '';
	if (days.length === 7) return t('inv.del.every_day');
	return new Intl.ListFormat(i18n.locale, { style: 'narrow', type: 'conjunction' }).format([...days].sort().map(weekdayShort));
}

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
	const clean = String(text).replace(/,/g, '').trim();
	if (!clean) return null;
	return /^-?\d*\.?\d+$/.test(clean) ? Number(clean) : NaN;
}

/** Rupees typed by a person, as paise (rounded to a paisa). Null when blank, NaN when not a number. */
export function readPaise(text: string | number | null | undefined): number | null {
	const n = readNumber(text);
	return n === null || Number.isNaN(n) ? n : Math.round(n * 100);
}

/** Paise as rupees for an input box: "56", "1.2". */
export const paiseInput = (paise: number | null | undefined) =>
	paise === null || paise === undefined ? '' : String(Math.round(Number(paise)) / 100);

/** A quantity for an input box, without float noise. */
export const qtyInput = (value: number | null | undefined) =>
	value === null || value === undefined ? '' : String(Math.round(Number(value) * 1000) / 1000);

// ---- calling the API ---------------------------------------------------------------------------------------------------

export type Problem = { message: string; fields: FieldErrors };
export type Result<T> = { data: T; problem: null; status: number } | { data: null; problem: Problem; status: number };

/** One API call: the data, or the server's words (detail and field errors), or "can't reach the server". */
export async function run<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<Result<T>> {
	try {
		const { data, error, response } = await request;
		if (response.ok && data !== undefined) return { data: data as T, problem: null, status: response.status };
		const { message, fields } = readError(error);
		// 502–504 come from the proxy while the server restarts: say so plainly rather than "something went wrong".
		const fallback = response.status === 403 ? t('inv.not_allowed') : response.status >= 502 && response.status <= 504 ? t('inv.offline') : t('common.error');
		return { data: null, problem: { message: message || (Object.keys(fields).length ? '' : fallback), fields }, status: response.status };
	} catch {
		return { data: null, problem: { message: t('inv.offline'), fields: {} }, status: 0 };
	}
}

/** Everything the server said, as one sentence for a notice. */
export function sayProblem(problem: Problem | null): string {
	if (!problem) return '';
	return [problem.message, ...Object.entries(problem.fields).filter(([k]) => k !== 'code').map(([, v]) => v)].filter(Boolean).join(' ') || t('common.error');
}

/** A multipart body (openapi-fetch passes FormData through untouched). */
export function fileForm(file: File): FormData {
	const form = new FormData();
	form.append('file', file);
	return form;
}

/** Groups rows by a name, groups in name order ("" last as "Other"). */
export function groupBy<T>(rows: T[], key: (row: T) => string): { name: string; rows: T[] }[] {
	const map = new Map<string, T[]>();
	for (const row of rows) {
		const name = key(row) || '';
		if (!map.has(name)) map.set(name, []);
		map.get(name)!.push(row);
	}
	return [...map.entries()]
		.sort(([a], [b]) => (a === '' ? 1 : b === '' ? -1 : a.localeCompare(b)))
		.map(([name, list]) => ({ name, rows: list }));
}
