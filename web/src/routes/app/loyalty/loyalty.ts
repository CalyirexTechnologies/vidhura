// Loyalty & reviews screen (backend: loyalty/, integrations/, feedback/). Shapes the schema leaves loose and the
// helpers every tab shares. Money is integer paise; points are whole numbers.
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber, rupees } from '#lib/format.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';

export type Tab = 'overview' | 'rules' | 'reviews' | 'feedback';
export type Program = components['schemas']['Program'];

/** GET /api/loyalty/overview/ (loyalty/services.py overview). */
export type Overview = {
	active: boolean;
	points_per_100: number;
	point_value_paise: number;
	members: number;
	points_outstanding: number;
	liability_paise: number;
	earned_points: number;
	used_points: number;
	redemptions: number;
	days: number;
	member_share_of_sales_pct: number | null;
	member_average_bill_paise: number | null;
	average_bill_paise: number | null;
	top_members: { customer_id: string; name: string; points: number }[];
};

/** GET/POST /api/loyalty/customers/{id}/. */
export type EntryKind = 'earn' | 'redeem' | 'welcome' | 'birthday' | 'adjust' | 'reversal';
export type Entry = { id: string; kind: EntryKind; points: number; note: string; bill_number: string; created_at: string };
export type MemberPoints = { points: number; value_paise: number; entries: Entry[] };

/** GET /api/integrations/google/reviews/ (integrations/services.py summary). */
export type Review = { rating: number | null; when: string; published_at?: string; author: string; text: string };
export type Place = {
	location: string;
	location_id: string;
	name: string;
	maps_url: string;
	rating: number | null;
	rating_count: number;
	rating_change: number | null;
	new_ratings: number | null;
	reviews: Review[];
	low_reviews: Review[];
	fetched_at: string | null;
};
export type Reviews = { available: boolean; places: Place[] };
export type PlaceHit = { place_id: string; name: string; address: string };

/** GET /api/feedback/summary/ (feedback/services.py summary). */
export type FeedbackSummary = {
	days: number;
	responses: number;
	average: number | null;
	happy_pct: number | null;
	sent_to_google: number;
	by_stars: Record<string, number>;
	to_fix: { id: string; rating: number; comment: string; at: string; customer: string; bill: string }[];
	recent_comments: { rating: number; comment: string; at: string }[];
};
export type Feedback = components['schemas']['Feedback'];

// ---- API calls ------------------------------------------------------------------------------------------------------

/** Await an API call without throwing: `data` when it worked, else the error body and HTTP status (0 = offline). */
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

/** What to tell the person when a call failed: the server's words, or that it could not be reached. */
export function problem(result: { error: unknown; status: number }): string {
	if (!result.status || result.status === 502 || result.status === 504) return t('loy.offline');
	const { message, fields } = readError(result.error);
	return [message, ...Object.entries(fields).filter(([key]) => key !== 'code').map(([, text]) => text)].filter(Boolean).join(' ') || t('common.error');
}

// ---- words ----------------------------------------------------------------------------------------------------------

export const points = (n: number) => (Math.abs(n) === 1 ? t('loy.point_one', { n: formatNumber(n) }) : t('loy.points_n', { n: formatNumber(n) }));

/** Whole rupees read better for totals. */
export const roundRupees = (paise: number | null | undefined) => rupees(Math.round((paise ?? 0) / 100) * 100);

/** "Sat 21 Nov" in the UI language. */
export function dateOf(iso: string | null | undefined): string {
	if (!iso) return '';
	return new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short' }).format(new Date(iso));
}

/** A random token for one Google search (several keystrokes, one place picked), as Google asks. */
export function sessionToken(): string {
	try {
		return crypto.randomUUID();
	} catch {
		return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
			const r = (Math.random() * 16) | 0;
			return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
		});
	}
}
