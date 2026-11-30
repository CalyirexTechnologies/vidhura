// Shapes and helpers for the Audit log (backend: audit/views.py, audit/insights.py).
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber, rupees } from '#lib/format.ts';
import { has, i18n, t, tFirst } from '#lib/i18n/index.svelte.ts';

export type Entry = components['schemas']['AuditLog'];
export type Filters = components['schemas']['AuditFiltersOut'];

/** GET /api/audit/summary/ (typed as a loose object in the schema). */
export type Unusual = {
	person: string;
	membership_id?: string;
	action: string;
	today: number;
	usual_per_day: number;
	text: string;
	/** Credit use worth a look: one person's spike, or a big share of the month in one day (audit/insights.py). */
	kind?: 'credits_spike' | 'credits_share';
	module?: string;
	share_pct?: number;
	basis?: 'allowance' | 'balance';
};
/** Credits one person used on one day (Vidhura's own jobs: automatic, no membership). */
export type CreditDay = { day: string; membership_id: string; person: string; automatic: boolean; credits: string | number; value_paise: number };
export type Watch = {
	days: number;
	risky: number;
	by_person: { person: string; count: number; membership_id?: string }[];
	by_kind: { kind: string; count: number }[];
	unusual_today: Unusual[];
	credits_today?: CreditDay[];
};

export const CREDITS_MODULE = 'credits';

/** Who used the credits: the person, or "Vidhura (automatic)". */
export const creditPerson = (c: Pick<CreditDay, 'person' | 'automatic'>) => (c.automatic ? t('audit.credits.auto') : c.person || t('audit.system'));

/** "12.4 credits · ≈ ₹12" */
export function creditAmount(c: Pick<CreditDay, 'credits' | 'value_paise'>): string {
	const n = Number(c.credits);
	return t('audit.credits.amount', { n: formatNumber(n, n < 1 ? 2 : 1), amount: rupees(c.value_paise, { decimals: c.value_paise < 10_000 }) });
}

/** The actor of an entry: the person, or Vidhura for what it did by itself ("system"). */
export const actorName = (label: string | null | undefined) => (label && label !== 'system' ? label : t('audit.system'));

export type Query = { risky: boolean; module: string; person: string; since: string; until: string; q: string };

/** The list and export endpoints take the same filters; empty ones are left out. */
export function toParams(f: Query) {
	return {
		...(f.risky ? { risky: true } : {}),
		...(f.module ? { module: f.module } : {}),
		...(f.person ? { person: f.person } : {}),
		...(f.since ? { since: f.since } : {}),
		...(f.until ? { until: f.until } : {}),
		...(f.q.trim() ? { q: f.q.trim() } : {})
	};
}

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
	if (!result.status || result.status === 502 || result.status === 504) return t('audit.offline');
	const { message, fields } = readError(result.error);
	return [message, ...Object.entries(fields).filter(([k]) => k !== 'code').map(([, v]) => v)].filter(Boolean).join(' ') || t('common.error');
}

// ---- names ----------------------------------------------------------------------------------------------------------

// Menu and customers carry the business's own words (Menu / Services, Guests / Clients), as in the side menu.
const NAV_WORDS: Record<string, string> = { menu: 'catalog', customers: 'customers' };

export function moduleName(key: string, template: string, fallback = key): string {
	const nav = NAV_WORDS[key];
	return tFirst([...(nav ? [`nav.${nav}.${template}`] : []), `audit.module.${key}`], fallback);
}

// audit/insights.py RISKY, by its English words (the summary counts kinds by name).
const KIND_ACTIONS: Record<string, string> = {
	'Bill cancelled': 'sale.voided',
	'Food taken off after the kitchen had it': 'sale.line_cancelled',
	Refund: 'sale.refunded',
	'Refund asked for': 'sale.refund_requested',
	'Price changed': 'catalog.price_changed',
	'Many items changed at once': 'catalog.bulk_change',
	'Stock purchase reversed': 'inventory.purchase_reversed',
	'Stock adjusted by hand': 'inventory.stock_adjusted',
	'Stock count with differences': 'inventory.count_finished',
	'Expense cancelled': 'money.expense_void',
	'Cleaning skipped': 'resource.override',
	'Udhaar written off': 'customer.khata_written_off',
	'Udhaar limit overridden': 'customer.credit_override',
	'Points changed by hand': 'loyalty.adjusted',
	'Role permissions changed': 'role.changed',
	"Someone's role changed": 'member.role_changed',
	'Team member removed': 'member.removed',
	'Module switched on or off': 'module.switched',
	'Billing settings changed': 'sales.settings_changed',
	Discount: 'discount',
	'Cash short': 'cash_short'
};

/** A kind from the weekly summary ("Bill cancelled") in the UI language. */
export const kindLabel = (kind: string) => tFirst([`audit.risk.${KIND_ACTIONS[kind] ?? kind}`], kind);

/** Why a row is worth a look, in the UI language; amounts ("Discount ₹600") keep their number. */
export function riskLabel(entry: Pick<Entry, 'action' | 'risk'>): string {
	if (!entry.risk) return '';
	const [kind, amount] = entry.risk.split(' ₹');
	const key = KIND_ACTIONS[kind] ?? entry.action;
	const label = tFirst([`audit.risk.${key}`], kind);
	return amount ? `${label} ₹${amount}` : label;
}

export function unusualText(u: Unusual): string {
	if (u.kind === 'credits_share') {
		return t(u.basis === 'allowance' ? 'audit.unusual_credits_month' : 'audit.unusual_credits_balance', {
			n: formatNumber(u.today, 1),
			pct: formatNumber(u.share_pct ?? 0)
		});
	}
	if (u.kind === 'credits_spike') {
		const usual =
			u.usual_per_day < 0.1 ? t('audit.usual.none') : t('audit.usual.n', { n: formatNumber(u.usual_per_day, u.usual_per_day < 10 ? 1 : 0) });
		const person = u.membership_id ? u.person : t('audit.credits.auto');
		return t('audit.unusual_credits', { person, n: formatNumber(u.today, 1), usual });
	}
	const kind = tFirst([`audit.risk.${u.action}`], u.action === 'sale.paid' ? t('audit.risk.discount') : u.action);
	const usual =
		u.usual_per_day < 0.1 ? t('audit.usual.none') : u.usual_per_day >= 1 ? t('audit.usual.n', { n: Math.round(u.usual_per_day) }) : t('audit.usual.rare');
	// Lower-case inside the sentence for scripts that have case; others are unchanged.
	return t('audit.unusual', { person: u.person, n: u.today, kind: i18n.lang === 'en' ? kind.toLowerCase() : kind, usual });
}

// ---- dates ----------------------------------------------------------------------------------------------------------

const pad = (n: number) => String(n).padStart(2, '0');
export const isoDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const dayOf = (iso: string) => isoDate(new Date(iso));

export function daysAgo(n: number): string {
	const d = new Date();
	d.setDate(d.getDate() - n);
	return isoDate(d);
}

export function dayHeading(day: string): string {
	if (day === daysAgo(0)) return t('audit.today');
	if (day === daysAgo(1)) return t('audit.yesterday');
	const [y, m, d] = day.split('-').map(Number);
	const sameYear = y === new Date().getFullYear();
	return new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }) }).format(
		new Date(y, m - 1, d)
	);
}

export const timeOf = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit' }).format(new Date(iso));

// ---- before → after -------------------------------------------------------------------------------------------------

export type Change =
	| { key: string; kind: 'value'; from: unknown; to: unknown }
	| { key: string; kind: 'list'; added: string[]; removed: string[] };

const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);
const isFlatList = (v: unknown): v is (string | number)[] => Array.isArray(v) && v.every((x) => typeof x === 'string' || typeof x === 'number');
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** What changed between two saved snapshots, field by field. Lists (like permissions) show what was added and removed. */
export function diff(before: unknown, after: unknown): { changes: Change[]; unchanged: number } {
	const b = isObject(before) ? before : before == null ? {} : { value: before };
	const a = isObject(after) ? after : after == null ? {} : { value: after };
	const keys = [...new Set([...Object.keys(a), ...Object.keys(b)])];
	const changes: Change[] = [];
	let unchanged = 0;
	for (const key of keys) {
		const from = b[key];
		const to = a[key];
		if (same(from, to)) {
			unchanged++;
			continue;
		}
		if (isFlatList(from) && isFlatList(to)) {
			const was = new Set(from.map(String));
			const now = new Set(to.map(String));
			changes.push({ key, kind: 'list', added: [...now].filter((x) => !was.has(x)), removed: [...was].filter((x) => !now.has(x)) });
		} else {
			changes.push({ key, kind: 'value', from, to });
		}
	}
	return { changes, unchanged };
}

/** "discount_paise" -> "Discount", "cost_changes" -> "Cost changes". */
export function fieldName(key: string): string {
	if (has(`audit.field.${key}`)) return t(`audit.field.${key}`);
	const words = key.replace(/_(paise|id|at)$/, '').replace(/[_.]+/g, ' ').trim();
	return words ? words[0].toUpperCase() + words.slice(1) : key;
}

/** One saved value, readably: paise as rupees, true/false as Yes/No, lists joined, objects as compact JSON. */
export function showValue(key: string, value: unknown): string {
	if (value === null || value === undefined || value === '') return '—';
	if (typeof value === 'boolean') return value ? t('common.yes') : t('common.no');
	if (typeof value === 'number' && /_paise$/.test(key)) return rupees(value);
	if (typeof value === 'number') return new Intl.NumberFormat(i18n.locale).format(value);
	if (isFlatList(value)) return value.join(', ');
	if (typeof value === 'object') return JSON.stringify(value);
	return String(value);
}
