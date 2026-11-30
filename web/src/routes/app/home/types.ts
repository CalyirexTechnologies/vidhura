// Home payloads. /api/home/dashboard/ is typed as a generic object in the API schema; this is its real shape
// (backend home/services.py). The feed's action is a loose dict there too.
import type { components } from '#lib/api/schema.ts';

export type Severity = 'high' | 'medium' | 'low';
export type FeedAction = { type: 'apply_proposal'; id: string; label: string };
export type FeedItem = Omit<components['schemas']['FeedItem'], 'action'> & { action: FeedAction | null };
export type Target = components['schemas']['TargetOut'];

export type Today = {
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
	same_time_last_week: { bills: number; sales_paise: number } | null;
	normal_day_sales_paise: number | null;
};

export type OpenOrder = { id: string; created_at: string; total_paise: number; customer_name: string; resource: string };
export type Step = { key: string; title: string; done: boolean; href: string };

export type Dashboard = {
	today: Today;
	normal_by_hour: number[];
	normal_day_sales_paise: number | null;
	expected_by_close_paise: number | null;
	target_paise: number | null;
	target_progress_pct: number | null;
	top_categories: { name: string; revenue_paise: number; qty: number }[];
	open_orders: OpenOrder[];
	getting_started: Step[];
};

/** Per-device conveniences (picked figures, location, folded panels). Storage can be blocked: never required. */
export function readLocal(key: string): string | null {
	try {
		return localStorage.getItem(key);
	} catch {
		return null;
	}
}

export function writeLocal(key: string, value: string): void {
	try {
		localStorage.setItem(key, value);
	} catch {
		// private mode or blocked storage: the choice just isn't remembered
	}
}

/** "4 PM" in the UI language. */
export function hourLabel(h: number, locale: string): string {
	return new Intl.DateTimeFormat(locale, { hour: 'numeric' }).format(new Date(2000, 0, 1, h));
}

export function hourRange(h: number, locale: string): string {
	return `${hourLabel(h, locale)} – ${hourLabel((h + 1) % 24, locale)}`;
}
