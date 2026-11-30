// A card's name, for its heading and for the "earlier" row. Where the business has its own word, the card uses it:
// "Chairs & rooms now" in a salon, "Tables now" in a café; "Clients", "Guests", "Members" for its customers.
import { t } from '#lib/i18n/index.svelte.ts';
import { navLabel } from '#lib/labels.ts';
import { app } from '#lib/state.svelte.ts';
import type { FocusCard } from './types.ts';

const VISUALS = new Set([
	'sales_summary',
	'sales_trend',
	'profit_and_loss',
	'stock_status',
	'needs_attention',
	'expenses_overview',
	'team_today',
	'item_profit',
	'customers_overview',
	'floor_and_checklists',
	'gst_summary',
	'money_check',
	'loyalty_overview',
	'marketing_overview',
	'audit_check',
	'customer_feedback',
	'google_reviews',
	'camera_checks',
	'open_proposals',
	'find_opportunities',
	'ai_credits',
	'open_bills',
	'transactions',
	'customer',
	'message_preview',
	'message_result',
	'eod_report',
	'campaign_draft',
	'campaign_preview',
	'campaign',
	'campaigns',
	'workflow'
]);

/** "Tables now", "Chairs & rooms now", "Counters now": the floor card, in the business's own word for its places. */
export const floorTitle = (): string => t('focus.v.place_now', { place: navLabel({ key: 'floor_board', label: t('focus.v.floor_and_checklists') }, app.template) });

/** One tool answers both "how are the tables?" and "what's pending on the checklists?": the checklist card unless it was
 * only about tables (what the person said) or there are no lists today. */
const TABLE_WORDS = /\b(tables?|free|seat(s|ed)?|guests?|floor|occupied)\b|टेबल|मेज़|ಟೇಬಲ್|టేబుల్/i;
const LIST_WORDS = /checklist|task|proof|photo|pending|overdue|to.?do|चेकलिस्ट|काम|ಚೆಕ್‌ಲಿಸ್ಟ್|చెక్‌లిస్ట్/i;
export function showsChecklists(data: Record<string, unknown>, asked = ''): boolean {
	const count = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
	const any = count(data.checklists_done) + count(data.checklists_open) > 0 || (Array.isArray(data.lists_today) && data.lists_today.length > 0);
	return any && !(TABLE_WORDS.test(asked) && !LIST_WORDS.test(asked));
}

function visualTitle(type: string): string {
	if (type === 'floor_and_checklists') return floorTitle();
	if (type === 'customers_overview') return navLabel({ key: 'customers', label: t('focus.v.customers_overview') }, app.template);
	return VISUALS.has(type) ? t(`focus.v.${type}`) : t('focus.v.other');
}

export function cardTitle(card: FocusCard): string {
	switch (card.kind) {
		case 'visual':
			// A WhatsApp campaign's draft and card say WhatsApp (the same cards serve email campaigns).
			if ((card.type === 'campaign_draft' || card.type === 'campaign') && card.data?.channel === 'whatsapp') return t(`focus.v.${card.type}_whatsapp`);
			if (card.type === 'floor_and_checklists' && showsChecklists(card.data, card.asked)) return t('focus.check.title');
			return visualTitle(card.type);
		case 'attention':
			return card.opening ? t('focus.v.opening') : t('focus.v.needs_attention');
		case 'bill': {
			const buyer = card.details ? String(card.details.customer_name ?? '') : '';
			const table = buyer || (card.hold ? String((card.hold.params as Record<string, unknown> | undefined)?.table_name ?? '') : '') || card.place || '';
			return table ? `${t('focus.v.bill')} · ${table}` : t('focus.v.bill');
		}
		case 'order':
			return t('focus.v.order');
		case 'action':
			return t('focus.v.action');
		case 'drafts':
			return t('focus.v.drafts');
	}
}
