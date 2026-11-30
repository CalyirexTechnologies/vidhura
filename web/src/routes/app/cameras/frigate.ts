// CCTV table visits (backend: vision/). Types from the schema and the small formatters the live tile, the visit list
// and the floor-board badge share. Times are counts and durations only: nobody is identified.
import type { components } from '#lib/api/schema.ts';
import { formatNumber } from '#lib/format.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';

export type FrigateCamera = components['schemas']['FrigateCamera'];
export type Visit = components['schemas']['Visit'];
export type Timings = components['schemas']['SummaryOut'];
export type Occupancy = components['schemas']['OccupancyOut'];

/** "45 s", "4 min 05 s", "12 min", "1 h 20 min". */
export function dur(seconds: number | null | undefined): string {
	if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return '';
	const s = Math.max(0, Math.round(seconds));
	if (s < 60) return t('vis.dur.s', { s: formatNumber(s) });
	const m = Math.floor(s / 60);
	if (m >= 60) return t('vis.dur.hm', { h: formatNumber(Math.floor(m / 60)), m: formatNumber(m % 60) });
	if (m >= 10 || s % 60 === 0) return t('vis.dur.m', { m: formatNumber(m) });
	return t('vis.dur.ms', { m: formatNumber(m), s: String(s % 60).padStart(2, '0') });
}

/** "9:12 am". */
export function clock(iso: string | null | undefined, seconds = false): string {
	if (!iso) return '';
	return new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit', ...(seconds ? { second: '2-digit' } : {}) }).format(new Date(iso));
}

export const peopleText = (n: number) => (n === 1 ? t('vis.people_one') : t('vis.people_n', { n: formatNumber(n) }));

/** A till step's value, or why it isn't there ("not recorded · no bill on the table"). */
export function step(seconds: number | null | undefined, note: string): { value: string; missing: boolean } {
	if (seconds !== null && seconds !== undefined) {
		if (seconds < 0 && note === 'paid_after_left') return { value: t('vis.note.paid_after_left', { d: dur(-seconds) }), missing: false };
		return { value: dur(seconds), missing: false };
	}
	const why = note && note !== 'paid_after_left' ? t(`vis.note.${note}`) : '';
	return { value: why ? `${t('vis.not_recorded')} · ${why}` : t('vis.not_recorded'), missing: true };
}
