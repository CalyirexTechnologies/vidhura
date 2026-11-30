// Editing checklists (backend: tasks/views.py ChecklistViewSet, ChecklistTemplatesView; tasks/starter.py LIBRARY).
import type { components } from '#lib/api/schema.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import { num, wallClock } from '../../todo/todo.ts';

export type Checklist = components['schemas']['Checklist'];
export type ChecklistBody = components['schemas']['ChecklistWriteRequest'];
export type Template = components['schemas']['ChecklistTemplateOut'];
export type Role = components['schemas']['Role'];
export type Recurrence = components['schemas']['RecurrenceEnum'];
/** /api/members/ types user and role as loose objects. */
export type Person = { id: string; name: string; roleKey: string };

export type ItemDraft = {
	key: number;
	text: string;
	reading: boolean;
	reading_label: string;
	reading_min: string;
	reading_max: string;
	help: boolean;
	help_text: string;
	photo_required: boolean;
	critical: boolean;
};

export type Draft = {
	name: string;
	kind: NonNullable<Checklist['kind']>;
	recurrence: Recurrence;
	weekdays: number[];
	day_of_month: number;
	due_time: string;
	location: string;
	/** '' = anyone on the team, 'role:<id>' or 'member:<id>'. */
	who: string;
	grace_minutes: number;
	/** "HH:MM" by which proof photos must be in; '' = due time + grace. */
	proof_by: string;
	needs_signoff: boolean;
	is_active: boolean;
	items: ItemDraft[];
};

let keys = 0;
const plain = (value: string | null | undefined) => (num(value) === null ? '' : String(num(value)));

export function blankItem(): ItemDraft {
	return { key: ++keys, text: '', reading: false, reading_label: '', reading_min: '', reading_max: '', help: false, help_text: '', photo_required: false, critical: false };
}

export function blank(): Draft {
	return {
		name: '',
		kind: 'custom',
		recurrence: 'daily',
		weekdays: [0],
		day_of_month: 1,
		due_time: '09:00',
		location: '',
		who: '',
		grace_minutes: 30,
		proof_by: '',
		needs_signoff: false,
		is_active: true,
		items: [blankItem()]
	};
}

export function toDraft(c: Checklist): Draft {
	return {
		name: c.name,
		kind: c.kind ?? 'custom',
		recurrence: c.recurrence ?? 'daily',
		weekdays: c.weekdays?.length ? [...c.weekdays] : [0],
		day_of_month: c.day_of_month ?? 1,
		due_time: (c.due_time ?? '').slice(0, 5),
		location: c.location ?? '',
		who: c.assignee_member ? `member:${c.assignee_member}` : c.assignee_role ? `role:${c.assignee_role}` : '',
		grace_minutes: c.grace_minutes ?? 30,
		proof_by: (c.proof_by ?? '').slice(0, 5),
		needs_signoff: c.needs_signoff ?? false,
		is_active: c.is_active ?? true,
		items: c.items.map((i) => ({
			key: ++keys,
			text: i.text,
			reading: !!i.reading_label,
			reading_label: i.reading_label ?? '',
			reading_min: plain(i.reading_min),
			reading_max: plain(i.reading_max),
			help: !!i.help_text,
			help_text: i.help_text ?? '',
			photo_required: i.photo_required,
			critical: i.critical
		}))
	};
}

/** A number for the server (2 decimals at most), or null for an empty box. */
function decimal(value: string): string | null {
	const n = num(value.trim().replace(',', '.'));
	return n === null ? null : String(Math.round(n * 100) / 100);
}

/** Problems a person can fix before saving, keyed by item key (or 'name'). */
export function check(draft: Draft): Record<string, string> {
	const errors: Record<string, string> = {};
	if (!draft.name.trim()) errors.name = t('cl.edit.need_name');
	for (const item of draft.items) {
		if (!item.reading || !item.text.trim()) continue;
		const lo = item.reading_min.trim();
		const hi = item.reading_max.trim();
		if (!item.reading_label.trim()) errors[item.key] = t('cl.edit.need_label');
		else if ((lo && decimal(lo) === null) || (hi && decimal(hi) === null)) errors[item.key] = t('cl.edit.need_number');
		else if (lo && hi && Number(decimal(lo)) > Number(decimal(hi))) errors[item.key] = t('cl.edit.min_over_max');
	}
	if (!draft.items.some((i) => i.text.trim())) errors.items = t('cl.edit.need_step');
	return errors;
}

export function toBody(draft: Draft): ChecklistBody {
	const [kind, id] = draft.who.split(':');
	const scheduled = draft.recurrence !== 'on_demand';
	return {
		name: draft.name.trim(),
		kind: draft.kind,
		recurrence: draft.recurrence,
		weekdays: draft.recurrence === 'weekly' ? draft.weekdays : [],
		day_of_month: draft.recurrence === 'monthly' ? draft.day_of_month : null,
		due_time: scheduled && draft.due_time ? draft.due_time : null,
		location: draft.location || null,
		assignee_role: kind === 'role' ? id : null,
		assignee_member: kind === 'member' ? id : null,
		grace_minutes: Math.max(0, Math.min(600, Math.round(draft.grace_minutes || 0))),
		proof_by: scheduled && draft.proof_by ? draft.proof_by : null,
		needs_signoff: draft.needs_signoff,
		is_active: draft.is_active,
		items: draft.items
			.filter((i) => i.text.trim())
			.map((i) => ({
				text: i.text.trim(),
				reading_label: i.reading ? i.reading_label.trim() : '',
				reading_min: i.reading ? decimal(i.reading_min) : null,
				reading_max: i.reading ? decimal(i.reading_max) : null,
				help_text: i.help ? i.help_text.trim() : '',
				photo_required: i.photo_required,
				critical: i.critical
			}))
	};
}

/** When proof photos are due if no time is set: the due time + grace, never past 23:59 (server: proof_deadline). */
export function defaultProofBy(due: string, grace: number): string {
	if (!due) return '23:59';
	const [h, m] = due.split(':').map(Number);
	const total = Math.min((h || 0) * 60 + (m || 0) + Math.max(0, grace || 0), 23 * 60 + 59);
	return `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
}

/** "Every day · 8:00 am", "Mon, Thu · 4:00 pm", "Every month on the 1st". */
export function whenLabel(c: { recurrence?: string; weekdays?: number[]; day_of_month?: number | null; due_time?: string | null }): string {
	const r = c.recurrence ?? 'daily';
	if (r === 'on_demand') return t('checklists.on_demand');
	let when = t(`checklists.${r}`);
	if (r === 'weekly' && c.weekdays?.length) when = c.weekdays.map((d) => t(`weekday.${d}`)).join(', ');
	if (r === 'monthly') when = t('cl.edit.monthly_on', { day: c.day_of_month ?? 1 });
	return c.due_time ? `${when} · ${wallClock(c.due_time)}` : when;
}
