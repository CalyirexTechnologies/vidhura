// The ad the customer sees (backend ads/services.py brief()): on the customer screen, at the bottom of a paid bill
// (receipt.ad) and on the bill sent by WhatsApp or email. The same shape everywhere.
export type AdBrief = {
	id: string;
	kind: 'own' | 'partner';
	advertiser: string;
	title: string;
	body: string;
	cta: string;
	code: string;
	url: string;
	image_url: string;
};

/** One line of the bill being made, as the till sends it to the customer screen. */
export type DisplayLine = { name: string; qty: number | string; total_paise: number };

/** The bill being made. upi_qr is the UPI link (upi://pay?...) shown as a QR code while the customer pays. */
export type DisplayBill = { lines: DisplayLine[]; total_paise: number; upi_qr?: string };

const text = (value: unknown) => (typeof value === 'string' ? value : '');

/** A trusted shape from whatever the server sent (null when there is no ad). */
export function adOf(value: unknown): AdBrief | null {
	if (!value || typeof value !== 'object') return null;
	const v = value as Record<string, unknown>;
	if (!text(v.title)) return null;
	return {
		id: text(v.id) || text(v.title),
		kind: v.kind === 'partner' ? 'partner' : 'own',
		advertiser: text(v.advertiser),
		title: text(v.title),
		body: text(v.body),
		cta: text(v.cta),
		code: text(v.code),
		url: text(v.url),
		image_url: text(v.image_url)
	};
}

/** The bill on the customer screen, or null when the till has nothing in progress. */
export function billOf(value: unknown): DisplayBill | null {
	if (!value || typeof value !== 'object') return null;
	const v = value as Record<string, unknown>;
	const lines = Array.isArray(v.lines)
		? v.lines
				.filter((l): l is Record<string, unknown> => !!l && typeof l === 'object')
				.map((l) => ({ name: text(l.name), qty: typeof l.qty === 'number' || typeof l.qty === 'string' ? l.qty : 1, total_paise: Number(l.total_paise) || 0 }))
				.filter((l) => l.name)
		: [];
	if (!lines.length) return null;
	return { lines, total_paise: Number(v.total_paise) || 0, upi_qr: text(v.upi_qr) || undefined };
}

/** "example.com/offer" for showing a link; the full link stays in href. */
export const shortUrl = (url: string) => url.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '');
