// Shapes and small helpers for the To-do screen and Settings → Checklists (backend: tasks/views.py, tasks/services.py).
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber } from '#lib/format.ts';
import { i18n, t } from '#lib/i18n/index.svelte.ts';

export type Task = components['schemas']['Task'];
export type TaskItem = Task['items'][number];
/** An item being filled in: `reported` = someone flagged a problem by hand; `action` = what they wrote about it. */
export type Row = TaskItem & { reported: boolean; action: string };

/** GET /api/tasks/score/ (typed as a loose object in the schema). */
export type ScoreList = { checklist: string; runs: number; on_time: number; late: number; missed: number; problems: number; score: number | null };
export type ScorePerson = { person: string; done: number; late: number };
export type ScoreProblem = { checklist: string; item: string; note: string; critical: boolean };
export type Score = { days: number; score: number | null; runs: number; checklists: ScoreList[]; people: ScorePerson[]; problems_today: ScoreProblem[] };

// ---- API calls ------------------------------------------------------------------------------------------------------

/** Await an API call without throwing: `data` when it worked, else the error body and the HTTP status (0 = offline). */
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

/** What to tell the person when a call failed: the server's words, or that it could not be reached. */
export function problemText(result: { error: unknown; status: number }): string {
	if (!result.status || result.status === 502 || result.status === 504) return t('cl.offline');
	const { message, fields } = readError(result.error);
	const parts = [message, ...Object.entries(fields).filter(([key]) => key !== 'code' && key !== 'missing').map(([, text]) => text)];
	return parts.filter(Boolean).join(' ') || t('common.error');
}

// ---- readings -------------------------------------------------------------------------------------------------------

/** "7.50" -> 7.5; null or '' -> null. */
export function num(value: string | number | null | undefined): number | null {
	if (value === null || value === undefined || value === '') return null;
	const n = Number(value);
	return Number.isFinite(n) ? n : null;
}

/** The first number in what someone typed ("about 7", "-18") -> number, like the server reads it. */
export function readingValue(text: string): number | null {
	const m = /-?\d+(?:\.\d+)?/.exec(text ?? '');
	return m ? Number(m[0]) : null;
}

/** A reading that is a number (it has a safe range or a unit), so phones show the number pad. */
export function numericReading(item: Ranged): boolean {
	return item.reading_min !== null || item.reading_max !== null || unitOf(item.reading_label) !== '';
}

/** A range that dips below zero (freezers): phone number pads often have no minus key, so we offer one. */
export function needsMinus(item: Ranged): boolean {
	return (num(item.reading_min) ?? 0) < 0 || (num(item.reading_max) ?? 0) < 0;
}

/** What is still needed before this item counts as finished. */
export function needs(item: { done: boolean; reading_label: string; reading: string; photo_required: boolean; photo_url: string }) {
	return {
		reading: !!item.reading_label && !item.reading.trim(),
		photo: item.photo_required && !item.photo_url,
		tick: !item.done
	};
}

/** The unit at the end of a reading label: "Fridge °C" -> "°C", "Float ₹" -> "₹", "bar" -> "bar". */
export function unitOf(label: string): string {
	const m = /(°\s?[CF]|₹|%|bar|psi|ppm|kg|ml|g|l)\s*$/i.exec(label ?? '');
	return m ? m[1] : '';
}

type Ranged = { reading_label: string; reading_min: string | null; reading_max: string | null };

/** A number for people to read, with a real minus sign (−18, not -18). */
const n = (v: number) => formatNumber(v, 2).replace('-', '−');

/** "1–4", or "−22 to −15" when a side is below zero (a dash between minus signs is hard to read). */
function span(lo: number, hi: number): string {
	return lo < 0 || hi < 0 ? t('cl.span_to', { lo: n(lo), hi: n(hi) }) : `${n(lo)}–${n(hi)}`;
}

/** "Safe: 1–4 °C", "Safe: 63 °C or more", "Safe: up to 5 bar", or '' when there is no range. */
export function safeRange(item: Ranged): string {
	const lo = num(item.reading_min);
	const hi = num(item.reading_max);
	if (lo === null && hi === null) return '';
	const u = unitOf(item.reading_label);
	const unit = u ? (u === '₹' ? '' : ` ${u}`) : '';
	const pre = u === '₹' ? '₹' : '';
	if (lo !== null && hi !== null) return t('cl.safe_range', { range: pre ? `${pre}${n(lo)}–${pre}${n(hi)}` : span(lo, hi), unit });
	if (lo !== null) return t('cl.safe_min', { lo: pre + n(lo), unit });
	return t('cl.safe_max', { hi: pre + n(hi as number), unit });
}

/**
 * When a reading breaks its safe range: the server's words ("7 is outside the safe range 1–4", always English, as
 * tasks/services.py out_of_range writes them) and the same idea in the UI language. Null when it is fine.
 */
export function outside(item: Ranged & { reading: string }): { server: string; shown: string } | null {
	if (!item.reading_label) return null;
	const lo = num(item.reading_min);
	const hi = num(item.reading_max);
	if (lo === null && hi === null) return null;
	const value = readingValue(item.reading);
	if (value === null) return null;
	if (!((lo !== null && value < lo) || (hi !== null && value > hi))) return null;
	const plain = (v: number) => String(v);
	const serverSpan =
		lo !== null && hi !== null ? `${plain(lo)}–${plain(hi)}` : lo !== null ? `at least ${plain(lo)}` : `at most ${plain(hi as number)}`;
	const shownSpan =
		lo !== null && hi !== null ? span(lo, hi) : lo !== null ? t('cl.at_least', { v: n(lo) }) : t('cl.at_most', { v: n(hi as number) });
	return {
		server: `${plain(value)} is outside the safe range ${serverSpan}`,
		shown: t('cl.outside', { value: n(value), range: shownSpan })
	};
}

// ---- problems -------------------------------------------------------------------------------------------------------

const OUTSIDE = /^(.*? is outside the safe range .*?)(?: · ([\s\S]*))?$/;

/**
 * One item's problem_note holds both what went wrong and what was done about it. A reading out of range reads
 * "7 is outside the safe range 1–4 · Moved the milk to the back-up fridge"; a problem someone reported is just their words.
 */
export function readProblem(item: TaskItem): { reported: boolean; action: string } {
	const m = OUTSIDE.exec(item.problem_note ?? '');
	if (m) return { reported: false, action: m[2] ?? '' };
	return { reported: item.problem, action: item.problem ? (item.problem_note ?? '') : '' };
}

export function writeProblem(outsideNote: string, action: string): string {
	const a = action.trim();
	return (outsideNote && a ? `${outsideNote} · ${a}` : outsideNote || a).slice(0, 200);
}

/** The person-written part of a problem note (for the manager's list), dropping nothing. */
export function splitNote(note: string): { what: string; action: string } {
	const m = OUTSIDE.exec(note ?? '');
	return m ? { what: m[1], action: m[2] ?? '' } : { what: '', action: note ?? '' };
}

// ---- times ----------------------------------------------------------------------------------------------------------

export const clock = (iso: string | null | undefined): string =>
	iso ? new Intl.DateTimeFormat(i18n.locale, { timeStyle: 'short' }).format(new Date(iso)) : '';

/** "15 Dec": the day a task is due when that isn't today (licence renewals). */
export const dayMonth = (iso: string | null | undefined): string =>
	iso ? new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short' }).format(new Date(iso)) : '';

/** When a task is due: a time today, or the date for a licence renewal. */
export const dueLabel = (task: { due_at?: string | null; link: string }): string =>
	task.link ? t('lic.todo.due', { date: dayMonth(task.due_at) }) : t('cl.due_at', { time: clock(task.due_at) });

/** "09:30:00" -> "9:30 am" in the UI language. */
export function wallClock(hhmm: string | null | undefined): string {
	if (!hhmm) return '';
	const [h, m] = hhmm.split(':').map(Number);
	const d = new Date();
	d.setHours(h || 0, m || 0, 0, 0);
	return new Intl.DateTimeFormat(i18n.locale, { timeStyle: 'short' }).format(d);
}

// ---- photos ---------------------------------------------------------------------------------------------------------

const READABLE = ['image/jpeg', 'image/png', 'image/webp'];
const MAX_SIDE = 1600;

/** Phone photos can be huge or HEIC; the server takes JPEG, PNG or WEBP under 5 MB. Redraw anything else as a JPEG. */
export async function shrinkPhoto(file: File): Promise<File> {
	if (READABLE.includes(file.type) && file.size < 2_000_000) return file;
	try {
		const url = URL.createObjectURL(file);
		const img = new Image();
		img.src = url;
		await img.decode();
		const scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
		const canvas = document.createElement('canvas');
		canvas.width = Math.round(img.naturalWidth * scale);
		canvas.height = Math.round(img.naturalHeight * scale);
		canvas.getContext('2d')?.drawImage(img, 0, 0, canvas.width, canvas.height);
		URL.revokeObjectURL(url);
		const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.82));
		if (!blob) return file;
		return new File([blob], `${file.name.replace(/\.[^.]+$/, '') || 'photo'}.jpg`, { type: 'image/jpeg' });
	} catch {
		return file;
	}
}

export function photoForm(file: File): FormData {
	const form = new FormData();
	form.append('photo', file);
	return form;
}

// ---- proof photos ---------------------------------------------------------------------------------------------------

export type ProofDay = components['schemas']['ProofDayOut'];
export type ProofTask = ProofDay['tasks'][number];
export type ProofItem = ProofTask['items'][number];
export type ProofState = ProofItem['state'];

/** Minutes before the photo deadline when the countdown starts showing. */
export const COUNTDOWN_MINUTES = 60;

/** A list's photo deadline (server: tasks/services.py proof_deadline): the time, whether it has gone, minutes left. */
export type Proof = { by: string; closed: boolean; minutesLeft: number | null; missing: number };

export function proofOf(task: Task, now: number): Proof | null {
	if (!task.proof_by || !task.items.some((i) => i.photo_required)) return null;
	const deadline = new Date(task.proof_by).getTime();
	const closed = now > deadline;
	return {
		by: clock(task.proof_by),
		closed,
		minutesLeft: closed ? null : Math.max(1, Math.ceil((deadline - now) / 60_000)),
		missing: task.items.filter((i) => i.photo_required && !i.photo_url).length
	};
}

/** The countdown is shown only when the deadline is close. */
export const closeToDeadline = (proof: Proof | null) => !!proof && proof.minutesLeft !== null && proof.minutesLeft <= COUNTDOWN_MINUTES;

/** Today on this device as YYYY-MM-DD. */
export function todayKey(at = new Date()): string {
	const p = (n: number) => String(n).padStart(2, '0');
	return `${at.getFullYear()}-${p(at.getMonth() + 1)}-${p(at.getDate())}`;
}

/** "2026-11-22" moved by some days. */
export function shiftDay(key: string, days: number): string {
	const [y, m, d] = key.split('-').map(Number);
	return todayKey(new Date(y, m - 1, d + days));
}

/** "Sun, 22 Nov" in the UI language. */
export function dayLabel(key: string): string {
	const [y, m, d] = key.split('-').map(Number);
	return new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short' }).format(new Date(y, m - 1, d));
}
