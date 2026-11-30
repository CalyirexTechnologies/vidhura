// Roles as modules (backend: access/module_levels.py). Each role is a grid of modules with one level each:
//   Off: nothing there · View: can look · Use: the everyday work · Manage: everything, approvals and settings too.
// A role whose permissions don't match a level exactly shows that module as "custom" (fine-tuned in Advanced).
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { t, tFirst } from '#lib/i18n/index.svelte.ts';

/** Each role's permission patterns and the catalogue, for the Advanced list and exact fine-tuned lines. */
export type Perms = { roles: components['schemas']['Role'][]; catalog: components['schemas']['Permission'][] };

export type Level = 'off' | 'view' | 'use' | 'manage';
export const LEVELS: Level[] = ['off', 'view', 'use', 'manage'];

/** GET /api/roles/modules/ (typed as a loose object in the schema). */
export type ModuleInfo = { key: string; label: string; description: string; levels: Record<Exclude<Level, 'off'>, string[]> };
export type Cell = { level: Level; custom: boolean };
export type RoleRow = {
	id: string;
	key: string;
	name: string;
	description: string;
	rank: number;
	is_system: boolean;
	editable: boolean;
	members: number | null;
	modules: Record<string, Cell>;
};
export type Grid = { modules: ModuleInfo[]; roles: RoleRow[] };

export async function call<T>(
	request: Promise<{ data?: T; error?: unknown; response: Response }>
): Promise<{ data: T | undefined; error: unknown; status: number }> {
	try {
		const { data, error, response } = await request;
		return { data: response.ok ? data : undefined, error, status: response.status };
	} catch {
		return { data: undefined, error: null, status: 0 };
	}
}

export function problem(result: { error: unknown; status: number }): string {
	if (!result.status || result.status === 502 || result.status === 504) return t('roles.offline');
	const { message, fields } = readError(result.error);
	return [message, ...Object.entries(fields).filter(([k]) => k !== 'code').map(([, v]) => v)].filter(Boolean).join(' ') || t('common.error');
}

/** The levels that mean something in a module: a level that adds no permissions over the one below is left out. */
export function optionsFor(m: ModuleInfo): Level[] {
	return ['off', ...(['view', 'use', 'manage'] as const).filter((l) => m.levels[l]?.length)];
}

/** What a level lets someone do in a module, from its permission labels (each level includes the ones below). */
export function whatItAllows(m: ModuleInfo, level: Level): string {
	if (level === 'off') return t('roles.what.off');
	const upTo = LEVELS.slice(1, LEVELS.indexOf(level) + 1) as Exclude<Level, 'off'>[];
	return upTo.flatMap((l) => m.levels[l] ?? []).join(' · ');
}

// Modules named with the business's own words ("{customers}" -> Guests for a café), as in the side menu.
const NAV_FOR: Record<string, string> = { customers: 'customers', catalog: 'catalog', resources: 'floor_board' };

export function moduleName(m: { key: string; label: string }, template: string, vocab: Record<string, string> = {}): string {
	const filled = m.label.replace(/\{(\w+)\}/g, (_, word: string) => vocab[word] ?? word.charAt(0).toUpperCase() + word.slice(1));
	if (m.label.includes('{')) return tFirst([`nav.${NAV_FOR[m.key] ?? m.key}.${template}`], filled);
	return tFirst([`module.${m.key}`], filled);
}

export const levelLabel = (l: Level) => t(`roles.level.${l}`);

/** Chosen-segment colours: darker means more access. Never colour alone: the word is always there. */
export const LEVEL_STYLE: Record<Level, string> = {
	off: 'bg-paper text-ink-2 shadow-sm ring-1 ring-rule-2',
	view: 'bg-info text-paper shadow-sm',
	use: 'bg-success text-paper shadow-sm',
	manage: 'bg-ink text-paper shadow-sm'
};
export const LEVEL_DOT: Record<Level, string> = { off: 'bg-rule', view: 'bg-info', use: 'bg-success', manage: 'bg-ink' };

export function membersLabel(n: number | null): string {
	if (!n) return t('roles.members_none');
	return n === 1 ? t('roles.members_one') : t('roles.members_n', { n });
}

/** Role patterns ('sales.*', '!marketing.ads.spend') -> the permission codes they give, like the server's expand(). */
export function expandPatterns(patterns: string[], codes: string[]): Set<string> {
	const allow = new Set<string>();
	const deny = new Set<string>();
	for (const pattern of patterns) {
		const negate = pattern.startsWith('!');
		const body = negate ? pattern.slice(1) : pattern;
		const re = new RegExp(`^${body.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.')}$`);
		for (const code of codes) if (re.test(code)) (negate ? deny : allow).add(code);
	}
	return new Set([...allow].filter((c) => !deny.has(c)));
}
