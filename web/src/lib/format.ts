import { i18n } from '#lib/i18n/index.svelte.ts';

export function formatNumber(value: number | string, digits = 0): string {
	const n = typeof value === 'string' ? Number(value) : value;
	return new Intl.NumberFormat(i18n.locale, { maximumFractionDigits: digits }).format(n);
}

export function formatDateTime(iso: string | null | undefined): string {
	if (!iso) return '';
	return new Intl.DateTimeFormat(i18n.locale, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(iso));
}

/** Paise -> "₹1,23,456" (or "₹1,23,456.50" when there are paise). Indian grouping in every UI language. */
export function rupees(paise: number | null | undefined, { decimals }: { decimals?: boolean } = {}): string {
	const value = (paise ?? 0) / 100;
	const showDecimals = decimals ?? !Number.isInteger(value);
	return new Intl.NumberFormat('en-IN', {
		style: 'currency',
		currency: 'INR',
		minimumFractionDigits: showDecimals ? 2 : 0,
		maximumFractionDigits: showDecimals ? 2 : 0
	}).format(value);
}

/** "12.5" or "12" for percentages. */
export function percent(value: number | null | undefined): string {
	if (value === null || value === undefined) return '—';
	return `${formatNumber(value, 1)}%`;
}
