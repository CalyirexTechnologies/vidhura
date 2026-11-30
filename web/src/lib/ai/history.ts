// Conversation history with Vidhura: the Ask page and Focus mode keep what was said, for that person alone (the
// server scopes every conversation to the signed-in membership; owners don't see their staff's chats).
//
// Focus mode uses the helpers at the top: start a conversation once per visit, then append what was heard and said
// (appendVoice when there is a recording too). Appends are batched and fire-and-forget: a failure is dropped quietly
// and never gets in the way of talking. Voice notes are private files; the server hands out short-lived signed links.
import { api } from '#lib/api/client.ts';
import type { components } from '#lib/api/schema.ts';

export type ConversationSource = components['schemas']['ConversationSourceEnum'];
export type Conversation = components['schemas']['ConversationOut'];
export type ConversationDetail = components['schemas']['ConversationDetailOut'];
export type SavedMessage = components['schemas']['MessageOut'];
/** A card or figure shown with a message, in short. `kind`: a figure's tool name (sales_summary) or attention, action, drafts, order, bill. */
export type HistoryCard = { kind: string; title?: string; kinds?: string[] };
export type HistoryMessage = { role: 'user' | 'assistant'; text: string; card?: HistoryCard | null };
type ReplyLanguage = components['schemas']['ReplyLanguageEnum'];

const REPLY_LANGUAGES = new Set<string>(['en', 'hi', 'kn', 'te', 'ta', 'ml', 'mr', 'bn', 'gu', 'pa', 'od']);
const MAX_TEXT = 4000;
/** The server takes up to 50 at a time; a smaller batch goes sooner. */
const BATCH = 20;
const FLUSH_MS = 1500;

const replyLanguage = (language: string): ReplyLanguage => (REPLY_LANGUAGES.has(language) ? language : 'en') as ReplyLanguage;

/**
 * Start a conversation and get its id (null if it couldn't be started: carry on without history).
 * Focus calls this once per visit. `location`: the outlet in use, if any.
 */
export async function startConversation(
	source: ConversationSource,
	language: string,
	opts: { title?: string; location?: string | null } = {}
): Promise<string | null> {
	try {
		const body = { source, language: replyLanguage(language), ...(opts.title ? { title: opts.title.slice(0, 200) } : {}), ...(opts.location ? { location: opts.location } : {}) };
		const { data } = await api.POST('/api/ai/conversations/', { body });
		return data?.id ?? null;
	} catch {
		return null;
	}
}

/** A message with its voice note: what the person said (their recording) or Vidhura's reply as it was read aloud. */
export type VoiceMessage = HistoryMessage & {
	/** The recording: webm, ogg, mp4 or mpeg audio, under 8 MB. */
	audio: Blob;
	/** Its length, when known (the player shows it). */
	seconds?: number | null;
};
type Queued = { message: HistoryMessage; audio?: Blob; seconds?: number | null };

const queues = new Map<string, Queued[]>();
const timers = new Map<string, ReturnType<typeof setTimeout>>();
/** One request at a time per conversation, so messages land in the order they were said. */
const chains = new Map<string, Promise<void>>();
let listening = false;
const MAX_AUDIO_BYTES = 8_000_000;
const AUDIO_TYPES = new Set(['audio/webm', 'audio/ogg', 'audio/mp4', 'audio/mpeg']);

function clean(m: HistoryMessage): HistoryMessage | null {
	if (m?.role !== 'user' && m?.role !== 'assistant') return null;
	const text = (m.text ?? '').trim().slice(0, MAX_TEXT);
	const kind = m.card?.kind?.trim().slice(0, 40);
	const card = kind ? { kind, ...(m.card?.title ? { title: m.card.title.trim().slice(0, 120) } : {}), ...(m.card?.kinds?.length ? { kinds: m.card.kinds.slice(0, 6) } : {}) } : null;
	if (!text && !card) return null;
	return { role: m.role, text, card };
}

function enqueue(id: string | null | undefined | Promise<string | null>, items: Queued[]): void {
	if (!items.length || !id) return;
	if (typeof id !== 'string') {
		id.then((real) => enqueue(real, items)).catch(() => {});
		return;
	}
	watchPageHide();
	const queue = queues.get(id) ?? [];
	queue.push(...items);
	queues.set(id, queue);
	if (queue.length >= BATCH) {
		void flush(id);
		return;
	}
	if (!timers.has(id)) timers.set(id, setTimeout(() => void flush(id), FLUSH_MS));
}

/**
 * Add messages to a conversation: batched (sent every second or so, and when the page is hidden) and
 * fire-and-forget; failures are ignored. `id` may be the promise startConversation returned, so nothing waits for it.
 */
export function appendMessages(id: string | null | undefined | Promise<string | null>, messages: HistoryMessage | HistoryMessage[]): void {
	const list = (Array.isArray(messages) ? messages : [messages]).map(clean).filter((m): m is HistoryMessage => !!m);
	enqueue(
		id,
		list.map((message) => ({ message }))
	);
}

/**
 * Add one message with its voice note: the message goes in order with the others, then its audio is uploaded.
 * Fire-and-forget like appendMessages. `text` is the transcript (a note with no words isn't kept).
 */
export function appendVoice(id: string | null | undefined | Promise<string | null>, note: VoiceMessage): void {
	const message = clean(note);
	if (!message) return;
	enqueue(id, [{ message, audio: note.audio, seconds: note.seconds ?? null }]);
}

/** Send what is waiting now (one conversation, or all of them). Leaving a screen can call this; it never throws. */
export function flushMessages(id?: string, keepalive = false): Promise<void> {
	const ids = id ? [id] : [...queues.keys()];
	return Promise.all(ids.map((x) => flush(x, keepalive))).then(() => undefined);
}

function flush(id: string, keepalive = false): Promise<void> {
	clearTimeout(timers.get(id));
	timers.delete(id);
	const queue = queues.get(id) ?? [];
	queues.delete(id);
	if (!queue.length) return chains.get(id) ?? Promise.resolve();
	const batches: Queued[][] = [];
	for (let i = 0; i < queue.length; i += 50) batches.push(queue.slice(i, i + 50));
	const run = (chains.get(id) ?? Promise.resolve()).then(async () => {
		for (const batch of batches) {
			try {
				const { data } = await api.POST('/api/ai/conversations/{id}/messages/', {
					params: { path: { id } },
					body: { messages: batch.map(({ message: m }) => ({ role: m.role, text: m.text, ...(m.card ? { card: m.card } : {}) })) },
					keepalive
				});
				const ids = data?.message_ids ?? [];
				for (const [i, item] of batch.entries()) {
					const mid = ids[i];
					if (item.audio && mid) await attachAudio(id, mid, item.audio, item.seconds);
				}
			} catch {
				// history is a convenience: never in the way of the conversation itself
			}
		}
	});
	chains.set(id, run);
	run.finally(() => {
		if (chains.get(id) === run) chains.delete(id);
	});
	return run;
}

/**
 * Keep a voice note with a saved message (its id from /api/ai/ask/ or from appending). Resolves to the note's
 * signed link, or null if it wasn't kept (wrong type, over 8 MB, a network problem).
 */
export async function attachAudio(conversation: string, message: string, audio: Blob, seconds?: number | null): Promise<string | null> {
	const kind = (audio.type || '').split(';')[0].trim().toLowerCase();
	if (!AUDIO_TYPES.has(kind) || !audio.size || audio.size > MAX_AUDIO_BYTES) return null;
	const ext = kind === 'audio/mp4' ? 'm4a' : kind === 'audio/mpeg' ? 'mp3' : kind === 'audio/ogg' ? 'ogg' : 'webm';
	const form = new FormData();
	form.append('audio', audio, `voice.${ext}`);
	if (seconds && Number.isFinite(seconds)) form.append('seconds', String(Math.round(seconds * 10) / 10));
	try {
		const { data } = await api.POST('/api/ai/conversations/{id}/messages/{mid}/audio/', {
			params: { path: { id: conversation, mid: message } },
			body: { audio: '' },
			bodySerializer: () => form
		});
		return data?.audio_url ?? null;
	} catch {
		return null;
	}
}

/** How long a recording is (from its own metadata; null when the file doesn't say, as with live webm recordings). */
export function audioSeconds(audio: Blob): Promise<number | null> {
	if (typeof Audio === 'undefined') return Promise.resolve(null);
	return new Promise((resolve) => {
		const url = URL.createObjectURL(audio);
		const el = new Audio();
		const done = (value: number | null) => {
			URL.revokeObjectURL(url);
			el.removeAttribute('src');
			resolve(value);
		};
		el.preload = 'metadata';
		el.onloadedmetadata = () => done(Number.isFinite(el.duration) && el.duration > 0 ? el.duration : null);
		el.onerror = () => done(null);
		setTimeout(() => done(null), 4000);
		el.src = url;
	});
}

function watchPageHide(): void {
	if (listening || typeof window === 'undefined') return;
	listening = true;
	const leave = () => void flushMessages(undefined, true);
	window.addEventListener('pagehide', leave);
	document.addEventListener('visibilitychange', () => {
		if (document.visibilityState === 'hidden') leave();
	});
}

// ---- The Ask page's History list ----

export type HistoryPage = { results: Conversation[]; next: boolean };

export async function listConversations(opts: { q?: string; source?: ConversationSource; page?: number } = {}): Promise<HistoryPage | null> {
	try {
		const query = { ...(opts.q?.trim() ? { q: opts.q.trim() } : {}), ...(opts.source ? { source: opts.source } : {}), ...(opts.page && opts.page > 1 ? { page: opts.page } : {}) };
		const { data } = await api.GET('/api/ai/conversations/', { params: { query } });
		return data ? { results: data.results, next: !!data.next } : null;
	} catch {
		return null;
	}
}

/** A saved conversation with its messages; 'gone' when it was deleted (or was never this person's). */
export async function loadConversation(id: string): Promise<ConversationDetail | 'gone' | null> {
	try {
		const { data, response } = await api.GET('/api/ai/conversations/{id}/', { params: { path: { id } } });
		if (data) return data;
		return response.status === 404 ? 'gone' : null;
	} catch {
		return null;
	}
}

export async function renameConversation(id: string, title: string): Promise<Conversation | null> {
	try {
		const { data } = await api.PATCH('/api/ai/conversations/{id}/', { params: { path: { id } }, body: { title: title.trim().slice(0, 120) } });
		return data ?? null;
	} catch {
		return null;
	}
}

export async function deleteConversation(id: string): Promise<boolean> {
	try {
		const { response } = await api.DELETE('/api/ai/conversations/{id}/', { params: { path: { id } } });
		return response.ok || response.status === 404;
	} catch {
		return false;
	}
}

/** Add messages and wait for them (seeding a new conversation), unlike appendMessages. */
export async function saveMessages(id: string, messages: HistoryMessage[]): Promise<boolean> {
	const list = messages.map(clean).filter((m): m is HistoryMessage => !!m);
	if (!list.length) return true;
	try {
		for (let i = 0; i < list.length; i += 50) {
			const body = { messages: list.slice(i, i + 50).map((m) => ({ role: m.role, text: m.text, ...(m.card ? { card: m.card } : {}) })) };
			const { response } = await api.POST('/api/ai/conversations/{id}/messages/', { params: { path: { id } }, body });
			if (!response.ok) return false;
		}
		return true;
	} catch {
		return false;
	}
}
