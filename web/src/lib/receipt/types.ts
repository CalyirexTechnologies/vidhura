// The receipt payload built by the server (backend sales/receipts.py). One shape for print, screen and share.
export type ReceiptLine = {
	name: string;
	hsn: string;
	qty: string;
	unit_price_paise: number;
	tax_pct: number;
	discount_paise: number;
	total_paise: number;
};

export type Receipt = {
	id: string;
	title: string;
	status: 'open' | 'paid' | 'void';
	business: { name: string; legal_name: string };
	location: {
		name: string;
		address: string;
		city: string;
		pincode: string;
		state_code: string;
		phone: string;
		gstin: string;
		fssai: string;
	};
	bill_number: string;
	/** Counter token for the day (counter, takeaway and delivery orders), when the business uses them. */
	token: number | null;
	/** Order type: counter | dine_in | takeaway | delivery | appointment | on_site. */
	mode: string;
	mode_label: string;
	date: string;
	cashier: string;
	customer: { name: string; phone: string };
	buyer_gstin: string;
	/** GST state code (2 digits) of the place of supply. */
	place_of_supply: string;
	resource: string;
	lines: ReceiptLine[];
	totals: {
		gross_paise: number;
		discount_paise: number;
		taxable_paise: number;
		cgst_paise: number;
		sgst_paise: number;
		igst_paise: number;
		round_off_paise: number;
		total_paise: number;
		refunded_paise: number;
	};
	tax_breakup: { rate_pct: number; taxable_paise: number; cgst_paise: number; sgst_paise: number; igst_paise: number }[];
	amount_in_words: string;
	payments: { method: string; amount_paise: number; tendered_paise: number | null; change_paise: number }[];
	offer_code: string;
	discount_reason: string;
	void_reason: string;
	upi: { vpa: string; name: string; uri: string } | null;
	/** "/r/<signed token>": the customer's "Rate your visit" page. Empty until the bill is paid. */
	feedback_path?: string;
	art: string | null;
	footer: string;
};

export const asReceipt = (value: unknown) => value as Receipt;
