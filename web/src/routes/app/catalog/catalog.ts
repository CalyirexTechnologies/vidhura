// Shared types and helpers for the catalogue screen (catalog/views.py). The API types a few nested item fields as
// generic dicts; their real shapes are spelled out here. Money is integer paise throughout.
import { api } from '#lib/api/client.ts';
import type { components } from '#lib/api/schema.ts';
import { rupees } from '#lib/format.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';

export type Category = components['schemas']['Category'];
export type Item = components['schemas']['Item'];
export type Kind = components['schemas']['ItemKindEnum'];
export type PriceChange = components['schemas']['PriceChangeOut'];
export type Modifier = components['schemas']['ModifierIn'];
export type AddonGroup = Omit<components['schemas']['ModifierGroup'], 'items'> & { items: { id: string; name: string }[] };
export type ComboPart = { item: string; item_name: string; variant: string | null; qty: string };
export type ComboOption = { id: string; item: string; item_name: string; variant: string | null; surcharge_paise: number };
export type ComboChoice = { id: string; name: string; choose: number; options: ComboOption[] };
export type Combo = { parts: ComboPart[]; choices: ComboChoice[] };
export type LocationPrice = { location: string; variant: string | null; price_paise: number };
export type ComboBody = components['schemas']['ComboInRequest'];

export const comboOf = (item: Item): Combo | null => (item.combo as Combo | null) ?? null;
export const locationPricesOf = (item: Item): LocationPrice[] => (item.location_prices ?? []) as LocationPrice[];

let keys = 0;
/** A stable key for rows typed into a form (sizes, add-on options, combo parts). */
export const nextKey = () => keys++;

// ---- money -------------------------------------------------------------------------------------------------------

export const money = (paise: number | null | undefined) => (paise === null || paise === undefined ? '' : String(paise / 100));

/** Typed rupees -> paise. null when empty, NaN when it is not an amount. */
export function parseMoney(text: string): number | null {
	const clean = text.replace(/[₹,\s]/g, '');
	if (!clean) return null;
	return /^\d+(\.\d{1,2})?$/.test(clean) ? Math.round(Number(clean) * 100) : NaN;
}

export const liveVariants = (item: Item) => (item.variants ?? []).filter((v) => v.is_active !== false);

export function priceText(item: Item): string {
	const prices = liveVariants(item).map((v) => v.price_paise);
	if (!prices.length) return rupees(item.price_paise);
	const low = Math.min(...prices);
	const high = Math.max(...prices);
	return low === high ? rupees(low) : `${rupees(low)} – ${rupees(high)}`;
}

export type ItemGroup = { key: string; name: string; color: string; items: Item[] };

/** Items grouped under their categories in category order; switched-off items sink to the bottom of each group. */
export function groupByCategory(items: Item[], categories: Category[]): ItemGroup[] {
	const byCategory = new Map<string, Item[]>();
	for (const item of items) {
		const key = item.category ?? '';
		const list = byCategory.get(key);
		if (list) list.push(item);
		else byCategory.set(key, [item]);
	}
	const out: ItemGroup[] = [];
	const add = (key: string, name: string, color: string) => {
		const list = byCategory.get(key);
		if (!list) return;
		const sorted = [...list.filter((i) => i.is_active !== false), ...list.filter((i) => i.is_active === false)];
		out.push({ key: key || 'none', name, color, items: sorted });
		byCategory.delete(key);
	};
	for (const c of categories) add(c.id, c.name, c.color ?? '');
	for (const [key, list] of [...byCategory]) add(key, key ? list[0].category_name : t('catalog.no_category'), '');
	return out;
}

/** "+₹20", or "Free" for options that cost nothing extra. */
export const extraText = (paise: number | null | undefined) => (paise ? `+${rupees(paise)}` : t('catalog.addon.free'));

function roundHalfEven(x: number): number {
	const r = Math.round(x);
	return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
}

/** The new price after a bulk % change, worked out the way the server does: rounded to whole rupees. */
export function pctPrice(paise: number, pct: number): number {
	const next = roundHalfEven((paise * (100 + pct)) / 10000) * 100;
	return next > 0 ? next : paise;
}

// ---- on-sale hours ---------------------------------------------------------------------------------------------

/** "07:30:00" -> "07:30" for <input type="time">. */
export const timeValue = (value: string | null | undefined) => (value ? value.slice(0, 5) : '');

/** "07:30" -> "7:30 am" in the UI language. */
export function clockLabel(value: string | null | undefined): string {
	if (!value) return '';
	const [h, m] = value.split(':').map(Number);
	return new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit' }).format(new Date(2000, 0, 1, h || 0, m || 0));
}

export function hoursText(item: Item): string {
	const from = clockLabel(item.available_from);
	const until = clockLabel(item.available_until);
	if (from && until) return t('catalog.hours.between', { from, until });
	if (from) return t('catalog.hours.from', { time: from });
	if (until) return t('catalog.hours.until', { time: until });
	return '';
}

// ---- add-ons ---------------------------------------------------------------------------------------------------

/** "Choose 1", "Choose up to 3" or "Choose any". */
export function ruleText(max: number | undefined): string {
	if (!max) return t('catalog.addon.any');
	return max === 1 ? t('catalog.addon.one') : t('catalog.addon.upto', { n: max });
}

export function requiredText(min: number | undefined): string {
	if (!min) return '';
	return min === 1 ? t('catalog.addon.required') : t('catalog.addon.at_least', { n: min });
}

// ---- cost against the category target ---------------------------------------------------------------------------

/** Cost as % of the price before GST, when it is above the category's target. Only meaningful for roles that see costs. */
export function costOverTarget(item: Item, categories: Category[]): { cost: number; target: number } | null {
	if (item.margin_pct === null || item.margin_pct === undefined || !item.category) return null;
	const target = categories.find((c) => c.id === item.category)?.cost_target_pct;
	if (target === null || target === undefined) return null;
	const cost = Math.round((100 - item.margin_pct) * 10) / 10;
	return cost > target ? { cost, target } : null;
}

// ---- photo -----------------------------------------------------------------------------------------------------

const PHOTO_MAX_BYTES = 2_000_000;

export function photoProblem(file: File): string {
	if (!['image/jpeg', 'image/png'].includes(file.type)) return t('catalog.photo.bad_type');
	if (file.size > PHOTO_MAX_BYTES) return t('catalog.photo.too_big');
	return '';
}

/** Multipart upload through the same client, so the session, CSRF and business headers go with it. */
export function uploadPhoto(id: string, file: File) {
	const form = new FormData();
	form.append('photo', file);
	return api
		.POST('/api/catalog/item-extras/{id}/photo/', { params: { path: { id } }, body: { photo: '' }, bodySerializer: () => form })
		.catch(() => null);
}

// ---- combos ----------------------------------------------------------------------------------------------------

export type PartDraft = { key: number; item: string; variant: string; qty: string };
export type OptionDraft = { key: number; item: string; variant: string; surcharge: string };
export type ChoiceDraft = { key: number; name: string; choose: string; options: OptionDraft[] };
export type ComboDraft = { on: boolean; parts: PartDraft[]; choices: ChoiceDraft[] };

/** "1.000" -> "1", "0.500" -> "0.5". */
const qtyText = (qty: string) => String(Number(qty));

export function comboDraft(item: Item | null): ComboDraft {
	const combo = item ? comboOf(item) : null;
	return {
		on: !!item?.is_combo,
		parts: (combo?.parts ?? []).map((p) => ({ key: nextKey(), item: p.item, variant: p.variant ?? '', qty: qtyText(p.qty) })),
		choices: (combo?.choices ?? []).map((c) => ({
			key: nextKey(),
			name: c.name,
			choose: String(c.choose),
			options: c.options.map((o) => ({ key: nextKey(), item: o.item, variant: o.variant ?? '', surcharge: money(o.surcharge_paise) }))
		}))
	};
}

/** The PUT body for a combo, or the first problem a person can fix. */
export function comboBody(draft: ComboDraft): { body: ComboBody; error: string } {
	const off: ComboBody = { is_combo: false, parts: [], choices: [] };
	if (!draft.on) return { body: off, error: '' };
	const fail = (error: string) => ({ body: off, error });

	const parts: components['schemas']['ComboPartInRequest'][] = [];
	for (const p of draft.parts) {
		if (!p.item) return fail(t('catalog.combo.part_missing'));
		const qty = p.qty.trim() || '1';
		if (!/^\d{1,5}(\.\d{1,3})?$/.test(qty) || Number(qty) <= 0) return fail(t('catalog.combo.qty_bad'));
		parts.push({ item: p.item, variant: p.variant || null, qty: String(Number(qty)) });
	}

	const choices: components['schemas']['ComboChoiceInRequest'][] = [];
	for (const c of draft.choices) {
		const name = c.name.trim();
		if (!name) return fail(t('catalog.combo.choice_name'));
		const choose = /^\d{1,2}$/.test(c.choose.trim()) ? Number(c.choose.trim()) : NaN;
		if (!(choose >= 1)) return fail(t('catalog.combo.choose_bad', { name }));
		const options: components['schemas']['ComboOptionInRequest'][] = [];
		for (const o of c.options) {
			if (!o.item) return fail(t('catalog.combo.option_missing', { name }));
			const surcharge = parseMoney(o.surcharge);
			if (surcharge !== null && Number.isNaN(surcharge)) return fail(t('catalog.f.bad_money'));
			options.push({ item: o.item, variant: o.variant || null, surcharge_paise: surcharge ?? 0 });
		}
		if (options.length < choose) return fail(t('catalog.combo.too_few', { name, n: choose }));
		choices.push({ name, choose, options });
	}

	if (!parts.length && !choices.length) return fail(t('catalog.combo.empty'));
	return { body: { is_combo: true, parts, choices }, error: '' };
}
