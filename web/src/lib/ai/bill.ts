// A dictated order ("2 masala dosa and a filter coffee for table 2"): Ask Vidhura's fill_bill tool returns it, the
// Ask page shows it with "Open on Sell", and the Sell screen takes it from here to fill its bill (nothing is charged
// until the cashier takes payment). It is handed over in sessionStorage, so it survives the move to /app/sell.

export type AiBillLine = { item: string; name: string; qty: number; note?: string; price_paise?: number; sold_out?: boolean };
export type AiBill = { lines: AiBillLine[]; table: { id: string; name: string } | null; guests?: number | null; phone?: string | null };

export const BILL_KEY = 'eq.ai.bill';
/** Where "Open on Sell" goes: Sell reads ?from=ai and calls takeBill(). */
export const SELL_HREF = '/app/sell?from=ai';

/** Leave the order for the Sell screen. */
export function handBill(bill: AiBill): void {
	try {
		sessionStorage.setItem(BILL_KEY, JSON.stringify({ ...bill, at: Date.now() }));
	} catch {
		// storage blocked: Sell opens without the order
	}
}

/** For the Sell screen: the order left for it in the last 30 minutes (taken once), or null. */
export function takeBill(): AiBill | null {
	try {
		const raw = sessionStorage.getItem(BILL_KEY);
		sessionStorage.removeItem(BILL_KEY);
		if (!raw) return null;
		const bill = JSON.parse(raw) as AiBill & { at?: number };
		if (!Array.isArray(bill.lines) || Date.now() - (bill.at ?? 0) > 30 * 60_000) return null;
		return bill;
	} catch {
		return null;
	}
}
