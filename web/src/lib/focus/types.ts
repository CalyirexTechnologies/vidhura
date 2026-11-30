// What Focus mode shows: cards built from the AI's answer (its figures, a bill, an action to approve, drafts) and
// the opening's "needs you" list. Visual data is the AI tool's own output, with money in rupees under *_rupees keys.
import type { AiBill } from '#lib/ai/bill.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber } from '#lib/format.ts';
import { has, t } from '#lib/i18n/index.svelte.ts';

export type Action = components['schemas']['ActionOut'];
export type FeedItem = components['schemas']['FeedItem'];
export type Severity = components['schemas']['SeverityEnum'];

/** A loose record from a tool's JSON. */
export type Data = Record<string, unknown>;

export type Draft = { id: string; kind: string; title: string };

export type Attention = { severity: Severity | string; title: string; detail: string; href?: string | null };

type Base = { id: string; at: number };

/** `asked`: what the person had just said when it came (so one tool's card can show the part they asked about). */
export type VisualCard = Base & { kind: 'visual'; type: string; data: Data; asked?: string };
export type AttentionCard = Base & { kind: 'attention'; items: Attention[]; opening?: boolean };
/** A UPI QR for a bill's exact total (Cashfree): the screen watches it and closes the bill by UPI once it is paid. */
export type UpiQr = {
	id: string;
	/** The held bill it pays. */
	order: string;
	amount_paise: number;
	status: 'pending' | 'paid' | 'failed' | 'expired' | 'cancelled' | string;
	/** PNG data URL while it can be paid. */
	qr: string;
	expires_at: string | null;
	/** A test QR: real UPI apps can't pay it; "customer paid" marks it paid. */
	sandbox: boolean;
	table: string;
	bank_reference?: string;
	lines?: Data[];
};

/** A bill made, paid and sent by voice: its hold, settle and send actions, as they happen. */
export type BillCard = Base & {
	kind: 'bill';
	hold: Action | null;
	settle: Action | null;
	send: Action | null;
	/** Where the bill is (Table 4), kept from the first action that named it. */
	place?: string;
	/** Its UPI QR, when the customer is paying by scanning. */
	upi?: UpiQr | null;
	/** The bill it shows (a bill for an amount, or one read back by voice), when there is no hold action for it. */
	order?: string;
	/** The bill as it is now (GET /api/orders/{id}/details/): lines with GST, total, buyer, payments, QR status. */
	details?: Data | null;
};
/** A dictated order for the Sell screen (nothing is charged until the cashier takes payment). */
export type OrderCard = Base & { kind: 'order'; bill: AiBill };
export type ActionCard = Base & { kind: 'action'; action: Action };
export type DraftsCard = Base & {
	kind: 'drafts';
	drafts: Draft[];
	review: string;
	status: 'pending' | 'saved' | 'discarded' | 'partial';
	saved: number;
	failed: number;
};

export type FocusCard = VisualCard | AttentionCard | BillCard | OrderCard | ActionCard | DraftsCard;

/** Per-card UI state kept beside it (a Yes or No in flight, the server's refusal). */
export type CardState = { busy: 'yes' | 'no' | null; error: string };

export const BILL_KINDS = new Set(['hold_bill', 'settle_bill', 'send_bill']);

/** The camera on the Focus screen, while a bill or receipt photo is being taken and read into drafts. */
export type CameraView = { status: 'starting' | 'ready' | 'blocked' | 'reading' | 'failed'; error: string };

/** t() with a count: "1 table to clean" from `<key>_one`, else "3 tables to clean". {count} is formatted. */
export function tn(key: string, count: number, vars: Record<string, string | number> = {}): string {
	return t(count === 1 && has(`${key}_one`) ? `${key}_one` : key, { ...vars, count: formatNumber(count) });
}

// ---- Reading figures safely ----

export const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
export const str = (v: unknown): string => (typeof v === 'string' ? v : '');
export const list = (v: unknown): Data[] =>
	Array.isArray(v) ? v.filter((x): x is Data => !!x && typeof x === 'object' && !Array.isArray(x)) : [];
export const obj = (v: unknown): Data => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Data) : {});

/** ₹ in Indian grouping, from rupees (whole rupees unless it is a small amount with paise). */
export function inr(rupees: number | null | undefined): string {
	const value = rupees ?? 0;
	const decimals = !Number.isInteger(value) && Math.abs(value) < 1000;
	return new Intl.NumberFormat('en-IN', {
		style: 'currency',
		currency: 'INR',
		minimumFractionDigits: decimals ? 2 : 0,
		maximumFractionDigits: decimals ? 2 : 0
	}).format(value);
}

/** ₹ from paise. */
export const inrPaise = (paise: number | null | undefined) => inr((paise ?? 0) / 100);

/** Short ₹ for chart labels: ₹8.7k, ₹1.2L. */
export function inrShort(rupees: number): string {
	const a = Math.abs(rupees);
	if (a >= 1e7) return `₹${(rupees / 1e7).toFixed(1).replace(/\.0$/, '')}Cr`;
	if (a >= 1e5) return `₹${(rupees / 1e5).toFixed(1).replace(/\.0$/, '')}L`;
	if (a >= 1e3) return `₹${(rupees / 1e3).toFixed(1).replace(/\.0$/, '')}k`;
	return `₹${Math.round(rupees)}`;
}

/** A severity's colour on the dark stage (no green: brand red-orange, gold, warm grey). */
export const severityTone = (s: string) => (s === 'high' ? 'var(--focus-hot)' : s === 'medium' ? 'var(--focus-gold)' : 'var(--focus-mute)');
