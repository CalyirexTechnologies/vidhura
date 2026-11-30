// Translated labels for things the server names in English (roles, modules, menus, credits).
import { t, tFirst } from '#lib/i18n/index.svelte.ts';
import { app } from '#lib/state.svelte.ts';

/** "Not listed" at sign-up: the owner named the kind of business and its words (Cinema; Moviegoers, Screens). */
export const CUSTOM_TEMPLATE = 'custom';

/** The words every business starts with (the server's DEFAULT_VOCABULARY). */
const USUAL_WORDS: Record<string, string> = {
	customer: 'Customer',
	customers: 'Customers',
	catalog: 'Catalogue',
	item: 'Item',
	resource: 'Resource',
	resources: 'Resources',
	bookings: 'Bookings'
};
/** Menu items named after one of the business's words. */
const NAV_WORD: Record<string, string> = { customers: 'customers', catalog: 'catalog', floor_board: 'resources', bookings: 'bookings' };

/**
 * The word a "Not listed" business chose for `key` (customers, item, resource...), else ''. Shown as typed in every
 * language: it is the owner's own name for it. The usual words stay translated.
 */
export function ownWord(key: string): string {
	const tenant = app.session?.tenant;
	if (tenant?.template !== CUSTOM_TEMPLATE) return '';
	const word = tenant.vocabulary[key]?.trim() ?? '';
	return word && word !== USUAL_WORDS[key] ? word : '';
}

export const navLabel = (item: { key: string; label: string }, template: string) =>
	(template === CUSTOM_TEMPLATE && NAV_WORD[item.key] ? ownWord(NAV_WORD[item.key]) : '') ||
	tFirst([`nav.${item.key}.${template}`, `nav.${item.key}`], item.label);

export const navGroupLabel = (group: { key: string; label: string }) => tFirst([`nav.group.${group.key}`], group.label);

export const roleLabel = (role: { key: string; name: string }, template: string) =>
	tFirst([`role.${role.key}.${template}`, `role.${role.key}`], role.name);

export const moduleLabel = (module: { key: string; label: string }) => tFirst([`module.${module.key}`], module.label);

export const featureLabel = (feature: { feature: string; label: string }) =>
	tFirst([`feature.${feature.feature}`], feature.label);

export const unitLabel = (unit: string) => tFirst([`unit.${unit}`], unit);

export const deviceKindLabel = (kind: string) => tFirst([`device.${kind}`], kind);

export const templateLabel = (key: string, fallback = key) => tFirst([`template.${key}`], fallback);

export const templateDescription = (key: string, fallback = '') => tFirst([`template.${key}.desc`], fallback);

/** What the business is, on cards and in Settings: the owner's own words for a "Not listed" one, else the template's name. */
export const businessKindLabel = (template: string, own?: string | null) => own?.trim() || templateLabel(template);

export { t };
