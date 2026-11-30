// "Open the profit screen": a spoken screen name → a screen of the app this person may open. The menu's own words
// count first (the business's own, e.g. "Guests" in a café, "Chairs" in a salon), then common ways of saying it.
import { navItemFor } from '#lib/ai/command.svelte.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import { navLabel } from '#lib/labels.ts';
import { app } from '#lib/state.svelte.ts';
import { normalise } from './match.ts';

export type Screen = { href: string; label: string };

/** Ways of saying a screen, in order (the first match wins): profit before money, sell before orders. */
const SAID: { words: RegExp; href: string; label?: string }[] = [
	{ words: /profit|p ?(and|n) ?l\b|loss|munafa|मुनाफ़ा|मुनाफा|ಲಾಭ|లాభ/, href: '/app/money?tab=profit', label: 'focus.screen.profit' },
	{ words: /recurring|regular bill|rent due/, href: '/app/money?tab=recurring', label: 'focus.screen.recurring' },
	{ words: /claim/, href: '/app/money?tab=claims', label: 'focus.screen.claims' },
	{ words: /expense|kharcha|spend|खर्च|ಖರ್ಚು|ఖర్చు/, href: '/app/money?tab=expenses', label: 'focus.screen.expenses' },
	{ words: /licen[cs]e|compliance|renewal|fssai|fire noc|लाइसेंस|ಲೈಸೆನ್ಸ್|లైసెన్స్/, href: '/app/settings/licences' },
	{ words: /\b(sell|selling|billing|counter|pos|till|checkout)\b/, href: '/app/sell' },
	{ words: /sale|report|बिक्री|ಮಾರಾಟ|అమ్మకా/, href: '/app/reports', label: 'focus.screen.sales' },
	{ words: /credit/, href: '/app/settings/credits' },
	{ words: /audit/, href: '/app/settings/audit' },
	{ words: /\b(team|staff|members?)\b/, href: '/app/settings/team' },
	{ words: /checklist/, href: '/app/settings/checklists' },
	{ words: /whatsapp/, href: '/app/settings/whatsapp' },
	{ words: /ask vidhura|\bchat\b|\bai\b|vidhura/, href: '/app/ai' },
	{ words: /to ?do|tasks?\b/, href: '/app/todo' },
	{ words: /camera|cctv/, href: '/app/cameras' },
	{ words: /\b(tables?|floor|chairs?|rooms?|beds?|bays?|stations?)\b/, href: '/app/floor-board' },
	{ words: /menu|catalog|items?\b|services?\b|products?\b|price/, href: '/app/catalog' },
	{ words: /stock|inventory|supplier|purchase/, href: '/app/inventory' },
	{ words: /kitchen|kot/, href: '/app/kitchen' },
	{ words: /\b(orders?|bills?|receipts?|invoices?)\b/, href: '/app/orders' },
	{ words: /customer|guest|client|patient|member/, href: '/app/customers' },
	{ words: /marketing|campaign|offer|coupon/, href: '/app/marketing' },
	{ words: /loyalty|points|reward/, href: '/app/loyalty' },
	{ words: /\bads?\b|advert/, href: '/app/ads' },
	{ words: /attendance|clock in|shift/, href: '/app/attendance' },
	{ words: /money|finance|accounts?/, href: '/app/money' },
	{ words: /setting/, href: '/app/settings/business' },
	{ words: /\bhome\b|dashboard|main screen/, href: '/app' }
];

/** The screen this person may open for those words, or null (unknown, or not theirs to open). */
export function findScreen(said: string): Screen | null {
	const words = normalise(said)
		.replace(/\b(open|show|go to|take me to|the|screen|page|tab|please|me|my)\b/g, ' ')
		.replace(/\s+/g, ' ')
		.trim();
	if (!words) return null;
	const items = (app.session?.nav ?? []).flatMap((g) => g.items).filter((i) => i.available);
	const template = app.template;
	const allowed = (href: string) => navItemFor(items, href.split(/[?#]/)[0]);
	// The menu's own words first, whole: "Floor board", "Guests", "Chairs" ("profit" alone is the Profit tab, below,
	// not the menu's "Expenses & profit").
	for (const item of items) {
		const label = normalise(navLabel(item, template));
		if (label && (label === words || ` ${words} `.includes(` ${label} `))) return { href: item.href, label: navLabel(item, template) };
	}
	for (const way of SAID) {
		if (!way.words.test(words)) continue;
		const item = allowed(way.href);
		if (!item) return null; // a screen they know, but not theirs to open
		return { href: way.href, label: way.label ? t(way.label) : navLabel(item, template) };
	}
	return null;
}
