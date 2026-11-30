// The customer screen (/app/display): a tablet turned to the customer, or a second monitor, shows the bill being
// made and, between bills, ads. The till tells it what to show with pushDisplay(); the screen polls the server.
//
// How the till uses it (Sell):
//
//   import { pushDisplay } from '#lib/display/push.ts';
//
//   // Whenever the cart changes (add, remove, quantity, discount):
//   pushDisplay(locationId, {
//   	lines: cart.map((l) => ({ name: l.name, qty: l.qty, total_paise: l.total_paise })),
//   	total_paise: total
//   });
//
//   // While the customer pays by UPI, add the UPI link so the screen shows the QR code:
//   pushDisplay(locationId, { lines, total_paise: total, upi_qr: 'upi://pay?pa=...&am=420.00' });
//
//   // Bill paid, held or cleared: the screen goes back to ads. A short message is optional:
//   pushDisplay(locationId, null, 'Thank you. See you again soon');
//
// Calls are debounced (400 ms; the last call for a location wins) and fire and forget: they never throw, never wait
// and never slow the till. Errors are ignored, and nothing is sent where the business has no customer screen.
import { api } from '#lib/api/client.ts';
import { app } from '#lib/state.svelte.ts';
import type { DisplayBill } from './ad.ts';

export type { DisplayBill, DisplayLine } from './ad.ts';

const DEBOUNCE_MS = 400;
/** The server keeps a screen's state for 30 minutes; the same state is sent again after a while, never skipped. */
const SAME_STATE_MS = 5 * 60 * 1000;
const MAX_LINES = 60;
const MAX_MESSAGE = 120;

const timers = new Map<string, ReturnType<typeof setTimeout>>();
/** What each location's screen was last told (and when), so the same state is not sent twice in a row. */
const lastSent = new Map<string, { key: string; at: number }>();

/** Whether this business has the customer screen (the Ads module) at all. */
function hasScreen(): boolean {
	return !!app.session?.nav.some((group) => group.items.some((item) => item.key === 'display'));
}

function clean(bill: DisplayBill | null): DisplayBill | null {
	if (!bill || !Array.isArray(bill.lines) || !bill.lines.length) return null;
	return {
		lines: bill.lines.slice(0, MAX_LINES).map((l) => ({
			name: String(l.name ?? '').slice(0, 120),
			qty: typeof l.qty === 'number' ? l.qty : String(l.qty ?? ''),
			total_paise: Math.round(Number(l.total_paise) || 0)
		})),
		total_paise: Math.round(Number(bill.total_paise) || 0),
		...(bill.upi_qr ? { upi_qr: String(bill.upi_qr) } : {})
	};
}

/**
 * Show the bill in progress on this location's customer screen, or null to go back to ads.
 * Debounced (400 ms), fire and forget, errors ignored.
 */
export function pushDisplay(locationId: string, bill: DisplayBill | null, message = ''): void {
	if (!locationId || typeof window === 'undefined' || !hasScreen()) return;
	const body = { location: locationId, bill: clean(bill), message: String(message ?? '').slice(0, MAX_MESSAGE) };
	clearTimeout(timers.get(locationId));
	timers.set(
		locationId,
		setTimeout(() => {
			timers.delete(locationId);
			const key = JSON.stringify(body);
			const last = lastSent.get(locationId);
			if (last && last.key === key && Date.now() - last.at < SAME_STATE_MS) return;
			const sent = { key, at: Date.now() };
			lastSent.set(locationId, sent);
			// Not sent: forget it, so the next call tries again rather than skipping it as already sent.
			const forget = () => {
				if (lastSent.get(locationId) === sent) lastSent.delete(locationId);
			};
			api.POST('/api/display/', { body }).then(({ response }) => {
				if (!response.ok) forget();
			}, forget);
		}, DEBOUNCE_MS)
	);
}
