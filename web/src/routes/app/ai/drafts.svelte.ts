// Drafts in Ask Vidhura: the person types, says or attaches what to add (a bill, a menu, "we bought 10 kg sugar"), and
// Vidhura prepares drafts for the right screens (POST /api/ai/entries/read/, or the chat's prepare_records tool). Each
// draft is a card in the conversation with the form for its kind, built from the field specs the server sends. Edits
// are stored as the person goes (PATCH on blur), and nothing is added to the business until they approve the card,
// which saves it through the normal screen's API.
import { api } from '#lib/api/client.ts';
import type { components } from '#lib/api/schema.ts';
import { rupees } from '#lib/format.ts';
import { t, tFirst } from '#lib/i18n/index.svelte.ts';
import { navLabel } from '#lib/labels.ts';
import { app } from '#lib/state.svelte.ts';
import { categoryLabel, mainLabel } from '../money/money.ts';

// ---- What the server sends ------------------------------------------------------------------------------------------

/** One field of a kind's form. type: text | money | number | date | datetime | select | bool | phone | ref:<options key> | lines */
export type Spec = { key: string; label: string; type: string; required: boolean; choices: string[]; sub?: Spec[] };
export type KindSpec = { key: string; label: string; about: string; allowed: boolean; fields: Spec[] };
export type Option = { id: string; label: string; group?: string; unit?: string };
export type Options = Record<string, Option[]>;

type DraftOut = components['schemas']['DraftOut'];
export type Draft = Omit<DraftOut, 'data' | 'error'> & { data: Record<string, unknown>; error: unknown };

/** Anyone with one of these can give things to Vidhura (the server's own list). */
export const USE = ['ai.chat.use', 'inventory.wastage.record', 'money.claims.submit', 'tasks.items.manage'];

export const MAX_FILES = 5;
export const MAX_BYTES = 8_000_000;

const asDraft = (d: DraftOut): Draft => ({
	...d,
	data: d.data && typeof d.data === 'object' && !Array.isArray(d.data) ? (d.data as Record<string, unknown>) : {},
	error: d.error ?? null
});

// ---- Calling the API ------------------------------------------------------------------------------------------------

type Res<T> = { ok: true; data: T; status: number } | { ok: false; status: number; body: Record<string, unknown> };

async function call<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<Res<T>> {
	try {
		const { data, error, response } = await request;
		if (response.ok && data !== undefined) return { ok: true, data, status: response.status };
		const body = error && typeof error === 'object' && !Array.isArray(error) ? (error as Record<string, unknown>) : {};
		return { ok: false, status: response.status, body };
	} catch {
		return { ok: false, status: 0, body: {} };
	}
}

/** DRF errors, flattened with list positions kept: {lines: [{}, {qty: ["..."]}]} -> {"lines.1.qty": "..."}. */
export function flatErrors(value: unknown, path = '', out: Record<string, string> = {}): Record<string, string> {
	const add = (text: string) => (out[path] = out[path] ? `${out[path]} ${text}` : text);
	if (Array.isArray(value)) {
		const words = value.filter((v) => typeof v === 'string');
		if (words.length) add(words.join(' '));
		value.forEach((v, i) => {
			if (v && typeof v === 'object') flatErrors(v, path ? `${path}.${i}` : String(i), out);
		});
	} else if (value && typeof value === 'object') {
		for (const [k, v] of Object.entries(value as Record<string, unknown>)) flatErrors(v, path ? `${path}.${k}` : k, out);
	} else if (typeof value === 'string' && value) add(value);
	return out;
}

/** The screens' API names a few fields differently from the draft's form. */
const ALIAS: Record<string, string> = {
	location_ids: 'location',
	all_locations: 'location',
	birthday_day: 'birthday',
	birthday_month: 'birthday',
	role: 'role_id'
};

/** No answer, or the proxy's while the server restarts (502-504): the server couldn't be reached. */
const gone = (status: number) => status === 0 || (status >= 502 && status <= 504);

function detailOf(body: Record<string, unknown>): string {
	const d = body.detail;
	return typeof d === 'string' ? d : Array.isArray(d) ? d.filter((x) => typeof x === 'string').join(' ') : '';
}

// ---- Values: the server's data <-> what the inputs hold --------------------------------------------------------------

const pad = (n: number) => String(n).padStart(2, '0');
const isoDay = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/** Paise as rupees for an input: 240000 -> "2400", 12050 -> "120.50". */
export function rupeeText(paise: unknown): string {
	if (paise === null || paise === undefined || paise === '') return '';
	const n = Math.round(Number(paise));
	if (!Number.isFinite(n)) return '';
	return n % 100 ? (n / 100).toFixed(2) : String(n / 100);
}

/** A typed number: "2,400" and " 2.5 " read; blank is null; anything else is NaN. */
export function readNumber(text: string): number | null {
	const clean = text.replace(/[,\s₹]/g, '');
	if (!clean) return null;
	return /^-?\d*\.?\d+$/.test(clean) ? Number(clean) : NaN;
}

/** For a datetime-local input: "18:00" (today) or an ISO date-time -> "2026-11-21T18:00". */
function localInput(value: unknown): string {
	if (value === null || value === undefined || value === '') return '';
	const s = String(value).trim();
	const time = s.match(/^(\d{1,2}):(\d{2})$/);
	if (time) return `${isoDay(new Date())}T${pad(Number(time[1]))}:${time[2]}`;
	const d = new Date(s);
	if (Number.isNaN(d.getTime())) return '';
	return `${isoDay(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function toText(f: Spec, value: unknown): string {
	if (value === null || value === undefined) return '';
	if (f.type === 'money') return rupeeText(value);
	if (f.type === 'datetime') return localInput(value);
	if (f.type === 'date') return String(value).slice(0, 10);
	return String(value);
}

/** Choice words (paid by, every, unit...) in the UI language; GST rates in basis points read as "5%". */
export function choiceLabel(f: Spec, value: string): string {
	if (f.key === 'tax_bp') return `${Number(value) / 100}%`;
	return tFirst([`add.c.${f.key}.${value}`, `add.c.${value}`], value.charAt(0).toUpperCase() + value.slice(1));
}

export const kindLabel = (key: string, fallback = key) => tFirst([`add.kind.${key}`], fallback);

/** Where an approved draft now lives, in the words the menu uses. */
export function placeName(kind: string): string {
	if (kind === 'menu_item') return navLabel({ key: 'catalog', label: t('add.place.menu_item') }, app.template);
	if (kind === 'customer') return navLabel({ key: 'customers', label: t('add.place.customer') }, app.template);
	if (kind === 'table') return navLabel({ key: 'floor_board', label: t('add.place.table') }, app.template);
	return tFirst([`add.place.${kind}`], kindLabel(kind));
}

/** The pick-list for a reference field, with the group or unit beside each name. */
export function refChoices(ref: string, options: Options): { id: string; label: string; hint: string }[] {
	return (options[ref] ?? []).map((o) => {
		if (ref === 'expense_category' && o.group) {
			const label = categoryLabel(o.label, o.group);
			const group = mainLabel(o.group);
			return { id: o.id, label, hint: group === label ? '' : group };
		}
		if (ref === 'stock_item' && o.unit) return { id: o.id, label: o.label, hint: tFirst([`add.c.unit.${o.unit}`, `add.c.${o.unit}`], o.unit) };
		return { id: o.id, label: o.label, hint: '' };
	});
}

// ---- One draft ------------------------------------------------------------------------------------------------------

export type Row = { key: number; extra: Record<string, unknown>; text: Record<string, string> };
let rowKey = 1;

/** Fields that read better across the whole card. */
export const WIDE = new Set(['note', 'notes', 'description', 'title']);

export class Card {
	draft = $state.raw<Draft>(null!);
	kind = $state.raw<KindSpec | undefined>(undefined);
	text = $state<Record<string, string>>({});
	flags = $state<Record<string, boolean>>({});
	lines = $state<Record<string, Row[]>>({});
	/** By field key, or "lines.2.qty" for a line's field. */
	errors = $state<Record<string, string>>({});
	problem = $state('');
	busy = $state<'' | 'approve' | 'discard'>('');
	saving = $state(false);
	#stored = '';
	#queue: Promise<unknown> = Promise.resolve();
	#desk: Desk;

	constructor(draft: Draft, kind: KindSpec | undefined, desk: Desk) {
		this.#desk = desk;
		this.kind = kind;
		this.draft = draft;
		this.#fill();
		this.#stored = JSON.stringify(this.read(false).data);
		// A save that was turned down earlier: show why on the fields again.
		if (draft.status === 'draft' && draft.error && typeof draft.error === 'object' && Object.keys(draft.error).length) {
			this.#showErrors(draft.error, '');
		}
	}

	get id(): string {
		return this.draft.id;
	}

	/** The forms arrived after this card was made: build its form now. */
	useKind(kind: KindSpec | undefined): void {
		if (!kind || this.kind) return;
		this.kind = kind;
		this.#fill();
		this.#stored = JSON.stringify(this.read(false).data);
	}
	get pending(): boolean {
		return this.draft.status === 'draft';
	}
	get allowed(): boolean {
		return !!this.kind?.allowed;
	}

	#fill(): void {
		const data = this.draft.data;
		const text: Record<string, string> = {};
		const flags: Record<string, boolean> = {};
		const lines: Record<string, Row[]> = {};
		for (const f of this.kind?.fields ?? []) {
			const v = data[f.key];
			if (f.type === 'bool') flags[f.key] = v === true;
			else if (f.type === 'lines') lines[f.key] = (Array.isArray(v) ? v : []).map((row) => this.#row(f.sub ?? [], row));
			else text[f.key] = toText(f, v);
		}
		this.text = text;
		this.flags = flags;
		this.lines = lines;
	}

	#row(sub: Spec[], value: unknown): Row {
		const src = value && typeof value === 'object' ? (value as Record<string, unknown>) : {};
		const keys = new Set(sub.map((s) => s.key));
		const extra = Object.fromEntries(Object.entries(src).filter(([k]) => !keys.has(k)));
		return { key: rowKey++, extra, text: Object.fromEntries(sub.map((s) => [s.key, toText(s, src[s.key])])) };
	}

	addLine(f: Spec): void {
		this.lines[f.key] = [...(this.lines[f.key] ?? []), this.#row(f.sub ?? [], {})];
	}

	removeLine(f: Spec, key: number): void {
		this.lines[f.key] = (this.lines[f.key] ?? []).filter((r) => r.key !== key);
		// Line positions moved: errors for them no longer point at the right line.
		this.errors = Object.fromEntries(Object.entries(this.errors).filter(([k]) => k !== f.key && !k.startsWith(`${f.key}.`)));
		this.save();
	}

	/** A field was edited: its old error no longer applies. */
	touch(key: string): void {
		if (key in this.errors) {
			const { [key]: _, ...rest } = this.errors;
			this.errors = rest;
		}
	}

	#value(f: Spec, raw: string, path: string, strict: boolean, errors: Record<string, string>): unknown {
		const s = raw.trim();
		let out: unknown = s || null;
		if (s && f.type === 'money') {
			const n = readNumber(s);
			if (n === null || Number.isNaN(n)) errors[path] = t('add.err.money');
			out = n === null || Number.isNaN(n) ? null : Math.round(n * 100);
		} else if (s && f.type === 'number') {
			const n = readNumber(s);
			if (n === null || Number.isNaN(n)) errors[path] = t('add.err.number');
			out = n === null || Number.isNaN(n) ? null : n;
		} else if (s && f.type === 'datetime') {
			const d = new Date(s);
			out = Number.isNaN(d.getTime()) ? null : d.toISOString();
		}
		if (strict && f.required && out === null && !errors[path]) errors[path] = f.type.startsWith('ref:') || f.type === 'select' ? t('add.err.pick') : t('add.err.required');
		return out;
	}

	/** The form as the server's data (paise, ids, ISO dates), and what is wrong with it. `strict` also checks required fields. */
	read(strict: boolean): { data: Record<string, unknown>; errors: Record<string, string> } {
		const errors: Record<string, string> = {};
		const data: Record<string, unknown> = { ...this.draft.data };
		for (const f of this.kind?.fields ?? []) {
			if (f.type === 'bool') data[f.key] = this.flags[f.key] ?? false;
			else if (f.type === 'lines') {
				const rows = this.lines[f.key] ?? [];
				data[f.key] = rows.map((r, i) => {
					const row: Record<string, unknown> = { ...r.extra };
					for (const s of f.sub ?? []) row[s.key] = this.#value(s, r.text[s.key] ?? '', `${f.key}.${i}.${s.key}`, strict, errors);
					return row;
				});
				if (strict && f.required && !rows.length) errors[f.key] = t('add.err.lines');
			} else data[f.key] = this.#value(f, this.text[f.key] ?? '', f.key, strict, errors);
		}
		return { data, errors };
	}

	/** Store the edits (not added yet). Waits its turn behind earlier saves. False when it couldn't be stored. */
	save(): Promise<boolean> {
		const next = this.#queue.then(() => this.#save());
		this.#queue = next.catch(() => {});
		return next;
	}

	async #save(): Promise<boolean> {
		if (!this.pending) return true;
		const { data, errors } = this.read(false);
		// Show only what can't be read (an amount like "abc"); required fields are checked on Approve.
		const local = Object.keys(errors);
		if (local.length) {
			this.errors = { ...this.errors, ...errors };
			return false;
		}
		const json = JSON.stringify(data);
		if (json === this.#stored) return true;
		this.saving = true;
		const res = await call(api.PATCH('/api/ai/entries/{id}/', { params: { path: { id: this.id } }, body: { data } }));
		this.saving = false;
		if (res.ok) {
			this.#stored = json;
			this.draft = { ...asDraft(res.data), data };
			if (this.problem === t('add.err.not_saved')) this.problem = '';
			return true;
		}
		this.problem = res.status === 400 && detailOf(res.body) ? detailOf(res.body) : t('add.err.not_saved');
		return false;
	}

	/** Check the form here first, then save it for real through the normal screen's API. */
	async approve(): Promise<boolean> {
		if (!this.pending || this.busy || !this.allowed) return false;
		const { data, errors } = this.read(true);
		this.problem = '';
		if (Object.keys(errors).length) {
			this.errors = errors;
			this.problem = t('add.err.fix');
			return false;
		}
		this.errors = {};
		this.busy = 'approve';
		await this.#queue;
		const res = await call(
			api.POST('/api/ai/entries/{id}/', { params: { path: { id: this.id }, query: { action: 'approve' } }, body: { data } })
		);
		this.busy = '';
		if (res.ok) {
			this.#stored = JSON.stringify(data);
			this.#done(asDraft(res.data));
			return true;
		}
		this.refused(res.status, res.body);
		return false;
	}

	async discard(): Promise<void> {
		if (!this.pending || this.busy) return;
		this.busy = 'discard';
		const res = await call(api.POST('/api/ai/entries/{id}/', { params: { path: { id: this.id }, query: { action: 'discard' } } }));
		this.busy = '';
		if (res.ok) {
			this.draft = asDraft(res.data);
			this.#desk.say(t('add.discarded', { title: this.title }));
		} else this.refused(res.status, res.body);
	}

	#done(draft: Draft): void {
		this.draft = draft;
		this.errors = {};
		this.problem = '';
	}

	/** Approved elsewhere in one go (Approve all). */
	settle(draft: DraftOut): void {
		this.#done(asDraft(draft));
	}

	/** The server said no: its field errors go on the fields, the rest above the buttons. */
	refused(status: number, body: Record<string, unknown>): void {
		if (status === 0) this.problem = t('add.err.offline');
		else if (status === 403) this.problem = detailOf(body) || t('add.err.not_allowed');
		else if (status >= 500) this.problem = gone(status) ? t('add.err.offline') : t('add.err.server');
		else {
			const marked = this.#showErrors(body.errors ?? {}, detailOf(body));
			if (!marked && !this.problem) this.problem = t('common.error');
		}
	}

	/** Put the server's errors on the fields they belong to. Returns how many fields were marked. */
	#showErrors(raw: unknown, detail: string): number {
		const fields = this.kind?.fields ?? [];
		const keys = new Set(fields.map((f) => f.key));
		const labelOf = (key: string) => fields.find((f) => f.key === key)?.label ?? key.replace(/_/g, ' ');
		const errors: Record<string, string> = {};
		const loose: string[] = [];
		for (const [path, text] of Object.entries(flatErrors(raw))) {
			const [head, ...rest] = path.split('.');
			const key = ALIAS[head] ?? head;
			if (keys.has(key)) {
				const at = [key, ...rest].join('.');
				errors[at] = errors[at] ? `${errors[at]} ${text}` : text;
			} else if (!head || head === 'detail' || head === 'non_field_errors' || head === 'code') loose.push(text);
			else loose.push(`${labelOf(head)}: ${text}`);
		}
		this.errors = errors;
		const marked = Object.keys(errors).length;
		this.problem = [marked ? t('add.err.fix') : detail, ...loose.filter((x) => x !== detail)].filter(Boolean).join(' ');
		return marked || loose.length;
	}

	/** The card's heading, kept in step with the form (the server's title is from before any edits). */
	get title(): string {
		const d = this.read(false).data;
		const opts = this.#desk.options;
		const label = (ref: string, v: unknown) => opts[ref]?.find((o) => o.id === v)?.label ?? '';
		const money = (v: unknown) => rupees(typeof v === 'number' ? v : 0);
		const str = (v: unknown) => (typeof v === 'string' || typeof v === 'number' ? String(v) : '');
		const name = kindLabel(this.draft.kind, this.draft.kind_label);
		switch (this.draft.kind) {
			case 'expense':
				return `${str(d.vendor) || str(d.note) || name} · ${money(d.amount_paise)}`;
			case 'stock_purchase': {
				const rows = Array.isArray(d.lines) ? (d.lines as Record<string, unknown>[]) : [];
				const total = rows.reduce((s, r) => s + (Number(r.amount_paise) || 0) + (Number(r.gst_paise) || 0), 0);
				const items = rows.length === 1 ? t('add.items_one') : t('add.items', { n: rows.length });
				return `${label('supplier', d.supplier) || name} · ${items} · ${rupees(total)}`;
			}
			case 'menu_item':
				return `${str(d.name) || name} · ${money(d.price_paise)}`;
			case 'recurring_bill':
				return `${str(d.name) || name} · ${money(d.amount_paise)}`;
			case 'team_member':
				return [str(d.name) || name, label('role', d.role_id)].filter(Boolean).join(' · ');
			case 'wastage':
				return [label('stock_item', d.stock_item) || name, str(d.qty)].filter(Boolean).join(' · ');
			case 'customer':
				return [str(d.name), str(d.phone)].filter(Boolean).join(' · ') || name;
			default:
				return str(d.name) || str(d.title) || str(d.code) || this.draft.title || name;
		}
	}
}

// ---- All drafts, kept while the app is open (like the conversation) ---------------------------------------------------

export type ReadResult = { drafts: Draft[] } | { status: number; text: string };

export class Desk {
	kinds = $state.raw<KindSpec[]>([]);
	options = $state.raw<Options>({});
	cards = $state.raw<Card[]>([]);
	loaded = $state(false);
	loadError = $state('');
	approvingAll = $state(false);
	/** A short line for screen readers ("Discarded ...", "Added 3."). */
	message = $state('');
	#owner = '';
	#loading: Promise<void> | null = null;
	#messageTimer: ReturnType<typeof setTimeout> | undefined;

	/** Drafts belong to one person in one business: anyone else starts afresh. */
	belongTo(owner: string): void {
		if (owner === this.#owner) return;
		this.#owner = owner;
		this.kinds = [];
		this.options = {};
		this.cards = [];
		this.loaded = false;
		this.#loading = null;
	}

	kindOf(key: string): KindSpec | undefined {
		return this.kinds.find((k) => k.key === key);
	}

	card(id: string): Card | undefined {
		return this.cards.find((c) => c.id === id);
	}

	/** Cards for these drafts: a card already here keeps its edits; one decided elsewhere takes the server's word. */
	#merge(drafts: DraftOut[]): Card[] {
		const out: Card[] = [];
		const added: Card[] = [];
		for (const raw of drafts) {
			const d = asDraft(raw);
			let c = this.card(d.id);
			if (!c) {
				c = new Card(d, this.kindOf(d.kind), this);
				added.push(c);
			} else if (c.draft.status !== d.status && !c.busy) c.draft = d;
			out.push(c);
		}
		if (added.length) this.cards = [...this.cards, ...added];
		return out;
	}

	/** The forms, the pick-lists and everything still waiting (once at a time). */
	load(): Promise<void> {
		this.#loading ??= this.#load().finally(() => (this.#loading = null));
		return this.#loading;
	}

	async #load(): Promise<void> {
		this.loadError = '';
		const [kinds, waiting] = await Promise.all([
			call(api.GET('/api/ai/entries/kinds/')),
			call(api.GET('/api/ai/entries/', { params: { query: { status: 'draft' } } }))
		]);
		if (!kinds.ok || !waiting.ok) {
			this.loadError = gone(kinds.status) || gone(waiting.status) ? t('add.err.offline') : t('add.err.load');
			this.loaded = true;
			return;
		}
		const k = kinds.data as { kinds?: KindSpec[]; options?: Options };
		this.kinds = k.kinds ?? [];
		this.options = k.options ?? {};
		for (const c of this.cards) c.useKind(this.kindOf(c.draft.kind));
		// Waiting drafts that were approved or discarded somewhere else since.
		const open = new Set(waiting.data.map((d) => d.id));
		for (const c of this.cards) if (c.pending && !c.busy && !open.has(c.id)) this.#refresh(c);
		this.#merge(waiting.data);
		this.loaded = true;
	}

	async #refresh(c: Card): Promise<void> {
		const res = await call(api.GET('/api/ai/entries/', { params: { query: { status: 'all', batch: c.draft.batch } } }));
		if (res.ok) this.#merge(res.data);
	}

	/** One message's drafts (saved ones too), e.g. from a link or a chat reply. */
	async batch(batch: string): Promise<Card[]> {
		if (!this.loaded) await this.load();
		const res = await call(api.GET('/api/ai/entries/', { params: { query: { status: 'all', batch } } }));
		if (!res.ok) return [];
		return this.#merge(res.data.filter((d) => d.status !== 'discarded'));
	}

	/** Give Vidhura text and/or files to read into drafts. Nothing is added yet. */
	async read(text: string, files: File[], source: 'text' | 'voice'): Promise<ReadResult> {
		if (!this.loaded) await this.load();
		const form = new FormData();
		form.append('text', text.trim());
		form.append('source', files.length ? 'file' : source);
		for (const f of files) form.append('files', f, f.name);
		const res = await call(api.POST('/api/ai/entries/read/', { body: { text: '', source: 'text' }, bodySerializer: () => form }));
		if (res.ok) {
			this.#merge(res.data);
			return { drafts: res.data.map(asDraft) };
		}
		if (res.status === 402 || res.status === 503 || gone(res.status) || res.status >= 500) return { status: res.status, text: '' };
		const flat = flatErrors(res.body);
		const words = [...new Set(Object.entries(flat).filter(([k]) => k !== 'code').map(([, v]) => v))];
		return { status: res.status, text: words.join(' ') || t('common.error') };
	}

	/** Everything still waiting for approval, newest first. */
	get waiting(): Card[] {
		return this.cards
			.filter((c) => c.pending)
			.sort((a, b) => (Date.parse(b.draft.created_at) || 0) - (Date.parse(a.draft.created_at) || 0));
	}

	say(text: string): void {
		this.message = text;
		clearTimeout(this.#messageTimer);
		this.#messageTimer = setTimeout(() => (this.message = ''), 5000);
	}

	/** Approve these cards (the ones this person may add): edits are stored first, then all are saved in one go. */
	async approveAll(list: Card[]): Promise<void> {
		if (this.approvingAll) return;
		const mine = list.filter((x) => x.pending && x.allowed && !x.busy);
		const ready: Card[] = [];
		for (const c of mine) {
			const { errors } = c.read(true);
			if (Object.keys(errors).length) {
				c.errors = errors;
				c.problem = t('add.err.fix');
			} else ready.push(c);
		}
		if (!ready.length) {
			this.say(t('add.all.none'));
			return;
		}
		this.approvingAll = true;
		const stored = await Promise.all(ready.map((c) => c.save()));
		const go = ready.filter((_, i) => stored[i]);
		const res = go.length ? await call(api.POST('/api/ai/entries/approve-all/', { body: { ids: go.map((c) => c.id) } })) : null;
		this.approvingAll = false;
		if (res && !res.ok) {
			this.say(gone(res.status) ? t('add.err.offline') : t('common.error'));
			return;
		}
		const out = (res?.data ?? {}) as { saved?: DraftOut[]; failed?: { id: string; detail?: string; errors?: unknown }[] };
		for (const s of out.saved ?? []) this.card(s.id)?.settle(s);
		for (const f of out.failed ?? []) this.card(f.id)?.refused(400, { detail: f.detail ?? '', errors: f.errors ?? {} });
		const saved = out.saved?.length ?? 0;
		const fix = mine.length - saved;
		this.say(!fix ? t('add.all.done', { n: saved }) : saved ? t('add.all.result', { saved, failed: fix }) : t('add.all.fix', { n: fix }));
	}
}

/** The one set of drafts for the app, so a draft's card (and its edits) survive visiting another screen. */
export const desk = new Desk();
