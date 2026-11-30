// "Ask Vidhura" is its own page (/app/ai). This module opens it from any screen (remembering that screen), keeps the
// conversation while the app is open, and knows what each screen suggests asking. Each question and answer is also
// saved on the server, for this person only (History on the Ask page); this tab remembers which conversation is open
// (sessionStorage), so a reload picks it up again. Nothing else about it is kept on the device.
import { goto } from '$app/navigation';
import { page } from '$app/state';
import type { AiBill } from '#lib/ai/bill.ts';
import {
	appendMessages,
	appendVoice,
	attachAudio,
	audioSeconds,
	loadConversation,
	saveMessages,
	startConversation,
	type ConversationDetail,
	type HistoryCard,
	type HistoryMessage,
	type VoiceMessage
} from '#lib/ai/history.ts';
import { aiProblem, costOf, type AiProblem, type Cost, type Proposal } from '#lib/ai/shared.ts';
import { api } from '#lib/api/client.ts';
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { tFirst } from '#lib/i18n/index.svelte.ts';
import { app } from '#lib/state.svelte.ts';

export const ASK_PATH = '/app/ai';
/** The question box on the Ask page. */
export const ASK_INPUT_ID = 'ai-question';

export type Action = components['schemas']['ActionOut'];
/** An offered action. `settled`: the server turned it down (no permission, already decided), so no more buttons. */
export type Card = { action: Action; busy: 'confirm' | 'cancel' | null; error: string; settled: boolean };
export type Turn = {
	id: number;
	role: 'user' | 'assistant';
	/** What the person sees. */
	text: string;
	/** A question as sent, with the screen in front, so the history reads to the AI as it did the first time. */
	sent?: string;
	cards?: Card[];
	/** What the AI looked at to answer (tool names). */
	tools?: string[];
	/** For an answer about ideas: how many open proposals came with it. */
	ideas?: number;
	problem?: AiProblem;
	/** For a failed answer: the question to send again, the screen it was asked from, and the turn that asked it. */
	retry?: { text: string; screen: string | null; turnId: number; voice?: Spoken };
	/** The language of the answer (a spoken question is answered in the language it was asked in). */
	lang?: string;
	/** Drafts Vidhura prepared (from the chat or from attached files), checked and approved right in the chat. */
	drafts?: { drafts: { id: string; kind: string; title: string }[]; review: string } | null;
	/** A dictated order for the Sell screen. */
	bill?: AiBill | null;
	/** A question that came with files: their names. */
	files?: string[];
	/** What the answer used (and, once read aloud, the voice too): shown small under it. */
	cost?: Cost | null;
	/** From a saved conversation: the cards it showed then, in short (shown as small labels). */
	saved?: HistoryCard[];
	/** The saved message and its conversation (once the answer came back), to keep its voice note with it. */
	messageId?: string;
	conversation?: string;
	/** Its voice note: what the person said, or the reply as it was read aloud (a signed link, or the local recording). */
	voice?: { url: string; seconds: number | null };
};
/** A question asked by voice: the recording, kept with the question in the history. */
export type Spoken = { clip: Blob; seconds: number };
/** What a reply answered here (not by /api/ai/ask/) carries. */
export type LocalReply = Omit<Turn, 'id' | 'role'>;
/** What came back: the reply turn, a screen to open, and the open proposals (null when the question failed). */
export type Answer = { turn: Turn; navigate: string | null; proposals: Proposal[] | null };

const HISTORY_TURNS = 6;
const KEEP_TURNS = 40;
/** This tab's open conversation, per person and business: eq.ai.conversation.<user id>:<business id> = <id>. */
const CONVERSATION_KEY = (owner: string) => `eq.ai.conversation.${owner}`;

function readConversation(owner: string): string | null {
	try {
		return sessionStorage.getItem(CONVERSATION_KEY(owner)) || null;
	} catch {
		return null;
	}
}

function writeConversation(owner: string, id: string | null): void {
	try {
		if (id) sessionStorage.setItem(CONVERSATION_KEY(owner), id);
		else sessionStorage.removeItem(CONVERSATION_KEY(owner));
	} catch {
		// a reload just starts a new chat
	}
}

/** Saved messages as turns: the words, and the cards they showed as small labels. */
function turnsFrom(detail: ConversationDetail, nextId: () => number): Turn[] {
	return detail.messages
		.filter((m) => m.text || m.card)
		.map((m): Turn => {
			const card = m.card;
			const saved = card ? (card.kinds?.length ? card.kinds.map((kind) => ({ kind })) : [{ kind: card.kind, title: card.title }]) : undefined;
			const turn: Turn = { id: nextId(), role: m.role, text: m.text ?? '', messageId: m.id, conversation: detail.id };
			if (m.role === 'assistant') turn.lang = detail.language;
			if (saved) turn.saved = saved;
			if (m.audio_url) turn.voice = { url: m.audio_url, seconds: m.audio_seconds ?? null };
			return turn;
		});
}

/** A whole person-and-business key (the app shell passes ':' parts while it is still loading). */
const isOwner = (owner: string) => /^[^:]+:[^:]+$/.test(owner);

/** The conversation without failed answers or the questions that got them. */
function settled(list: Turn[]): Turn[] {
	const failed = new Set(list.flatMap((x) => (x.retry ? [x.retry.turnId] : [])));
	return list.filter((x) => !x.problem && !failed.has(x.id) && x.text);
}

class Ask {
	/** The conversation, kept while the app is open. */
	turns = $state<Turn[]>([]);
	sending = $state(false);
	/** The saved conversation these turns belong to (null: a new chat, saved from its first answer). */
	conversation = $state<string | null>(null);
	/** A saved conversation is loading into the page. */
	loading = $state(false);
	/** A reply arrived while the person was on another screen. */
	unread = $state(false);
	/** "Opening Reports…" after the AI opens a screen. Shown by the app shell, so it stays over the new screen. */
	notice = $state('');
	/** Height in px of a bar at the foot of the screen that the round Ask button sits above (the catalogue's bulk bar). */
	footBar = $state(0);
	#nextId = 1;
	#owner = '';
	/** Bumped whenever the conversation is thrown away, so a late answer doesn't land in the next one. */
	#epoch = 0;
	#noticeTimer: ReturnType<typeof setTimeout> | undefined;
	/** A conversation being started for drafts read here (the server starts one for a question by itself). */
	#starting: Promise<string | null> | null = null;
	#restoring = '';

	/**
	 * Open the Ask page from the screen the person is on; on the Ask page itself, go to the question box.
	 * The button tapped isn't needed now that Ask is a page; older callers still pass it.
	 */
	show(_opener?: Element | null): void {
		const here = page.url.pathname;
		if (isOn(here, ASK_PATH)) document.getElementById(ASK_INPUT_ID)?.focus();
		else goto(askHref(here));
	}

	/** The conversation belongs to one person in one business: anyone else (or another business) starts afresh. */
	belongTo(owner: string): void {
		if (owner === this.#owner) return;
		this.#owner = owner;
		this.#reset();
		this.unread = false;
		// This tab's open conversation for that person and business: the Ask page loads it back.
		this.conversation = isOwner(owner) ? readConversation(owner) : null;
	}

	/** New chat: the next question starts a new saved conversation. */
	clear(): void {
		this.#reset();
		this.#setConversation(null);
	}

	#reset(): void {
		this.#epoch++;
		for (const turn of this.turns) if (turn.voice?.url.startsWith('blob:')) URL.revokeObjectURL(turn.voice.url);
		this.turns = [];
		this.sending = false;
		this.loading = false;
		this.#starting = null;
		this.#restoring = '';
	}

	#setConversation(id: string | null): void {
		this.conversation = id;
		if (isOwner(this.#owner)) writeConversation(this.#owner, id);
	}

	/** Show a saved conversation to carry on with. */
	open(detail: ConversationDetail): void {
		this.#reset();
		let next = this.#nextId;
		this.turns = turnsFrom(detail, () => next++).slice(-KEEP_TURNS);
		this.#nextId = next;
		this.#setConversation(detail.id);
	}

	/** Load the open conversation back (after a reload). A deleted one leaves a new chat. */
	async restore(): Promise<void> {
		const id = this.conversation;
		if (!id || this.turns.length || this.sending || this.#restoring === id) return;
		this.#restoring = id;
		const epoch = this.#epoch;
		this.loading = true;
		const found = await loadConversation(id);
		if (epoch !== this.#epoch || this.conversation !== id) return;
		this.loading = false;
		this.#restoring = '';
		if (found === 'gone') this.#setConversation(null);
		else if (found && !this.turns.length) this.open(found);
	}

	/**
	 * A Focus visit carried on here: a new Ask conversation that starts with a note and the visit's latest lines, so
	 * the next question has them as history. False if it couldn't be started.
	 */
	async carryOn(visit: ConversationDetail, note: string, language: string): Promise<boolean> {
		if (this.sending) return false;
		const id = await startConversation('ask', language, { title: visit.title });
		if (!id) return false;
		const lines: HistoryMessage[] = visit.messages.slice(-20).map((m) => ({
			role: m.role,
			text: m.text ?? '',
			card: m.card ? { kind: m.card.kind, title: m.card.title, kinds: m.card.kinds } : null
		}));
		if (!(await saveMessages(id, [{ role: 'assistant', text: note }, ...lines]))) return false;
		const detail = await loadConversation(id);
		if (!detail || detail === 'gone') return false;
		this.open(detail);
		return true;
	}

	/** Keep a question answered here (drafts read from what was typed, said or attached) in the saved conversation. */
	#keep(messages: (HistoryMessage | VoiceMessage)[], language: string): void {
		const add = (target: string | Promise<string | null>) => {
			for (const m of messages) {
				if ('audio' in m) appendVoice(target, m);
				else appendMessages(target, m);
			}
		};
		if (this.conversation) {
			add(this.conversation);
			return;
		}
		const epoch = this.#epoch;
		this.#starting ??= startConversation('ask', language);
		const starting = this.#starting;
		add(starting);
		starting.then((id) => {
			if (epoch === this.#epoch && id && !this.conversation) this.#setConversation(id);
			if (this.#starting === starting) this.#starting = null;
		});
	}

	/**
	 * Ask, with the screen the person came from (its English name) in front so the AI knows what "this" is.
	 * `spoken`: asked by voice, so the reply comes back short enough to read aloud.
	 */
	async send(text: string, screen: string | null, language: string, spoken = false, voice?: Spoken): Promise<Answer | null> {
		const message = text.trim();
		if (!message || this.sending) return null;
		if (this.#starting) await this.#starting; // drafts just started a conversation: ask in that one
		const epoch = this.#epoch;
		const recent = settled(this.turns).slice(-HISTORY_TURNS);
		if (recent[0]?.role === 'assistant') recent.shift(); // history starts with a question
		const history = recent.map((x) => ({ role: x.role, text: x.sent ?? x.text }));
		const sent = screen ? `[Screen: ${screen}] ${message}` : message;
		const asked: Turn = { id: this.#nextId++, role: 'user', text: message, sent };
		if (voice) asked.voice = { url: URL.createObjectURL(voice.clip), seconds: voice.seconds };
		const retry = { text: message, screen, turnId: asked.id, voice };
		this.turns.push(asked);
		this.sending = true;
		let reply: Turn;
		let navigate: string | null = null;
		let proposals: Proposal[] | null = null;
		try {
			const lang = language as components['schemas']['ReplyLanguageEnum'];
			const body = { message: sent, history, language: lang, spoken, screen: (screen ?? '').slice(0, 60) };
			const conversation = this.conversation;
			let { data, error, response } = await api.POST('/api/ai/ask/', { body: conversation ? { ...body, conversation } : body });
			if (!data && response.status === 404 && conversation && epoch === this.#epoch) {
				// That conversation was deleted (on another device): this question starts a new one.
				this.#setConversation(null);
				({ data, error, response } = await api.POST('/api/ai/ask/', { body }));
			}
			if (data) {
				const saved = data.conversation ?? undefined;
				if (saved && epoch === this.#epoch) {
					this.#setConversation(saved);
					const question = this.turns.find((x) => x.id === asked.id);
					if (question && data.question_message) Object.assign(question, { messageId: data.question_message, conversation: saved });
				}
				// The person's own recording goes with their question.
				if (voice && saved && data.question_message) void attachAudio(saved, data.question_message, voice.clip, voice.seconds);
				const cards = data.actions.map((action): Card => ({ action, busy: null, error: '', settled: false }));
				reply = { id: this.#nextId++, role: 'assistant', text: data.reply, cards, tools: data.tools_used, lang, cost: costOf(data) };
				if (saved && data.answer_message) Object.assign(reply, { messageId: data.answer_message, conversation: saved });
				if (data.drafts) reply.drafts = data.drafts as Turn['drafts'];
				if (data.bill) reply.bill = data.bill as AiBill;
				navigate = data.navigate;
				proposals = data.proposals;
				const lookedAtProposals = data.tools_used.some((x) => x === 'find_opportunities' || x === 'open_proposals');
				if (app.can('ai.proposals.view') && lookedAtProposals && data.proposals.length) reply.ideas = data.proposals.length;
			} else {
				reply = { id: this.#nextId++, role: 'assistant', text: '', problem: aiProblem(response, error), retry };
			}
		} catch {
			reply = { id: this.#nextId++, role: 'assistant', text: '', problem: 'network', retry };
		}
		if (epoch !== this.#epoch) return null; // the conversation was cleared or changed hands meanwhile
		this.turns.push(reply);
		if (this.turns.length > KEEP_TURNS) this.turns.splice(0, this.turns.length - KEEP_TURNS);
		this.sending = false;
		if (!isOn(page.url.pathname, ASK_PATH)) this.unread = true;
		return { turn: reply, navigate, proposals };
	}

	/**
	 * A question answered here rather than by /api/ai/ask/ (files read into drafts): the question goes in the
	 * conversation at once, and `answer` gives the reply.
	 */
	async local(text: string, files: string[], answer: () => Promise<LocalReply>, language = 'en', voice?: Spoken): Promise<Turn | null> {
		if (this.sending) return null;
		const epoch = this.#epoch;
		this.turns.push({ id: this.#nextId++, role: 'user', text, files, ...(voice ? { voice: { url: URL.createObjectURL(voice.clip), seconds: voice.seconds } } : {}) });
		this.sending = true;
		let partial: LocalReply;
		try {
			partial = await answer();
		} catch {
			partial = { text: '', problem: 'network' };
		}
		if (epoch !== this.#epoch) return null;
		const reply: Turn = { ...partial, id: this.#nextId++, role: 'assistant' };
		this.#add(reply);
		this.sending = false;
		const drafts = reply.drafts?.drafts ?? [];
		if (!reply.problem && (reply.text || drafts.length)) {
			const card: HistoryCard | null = drafts.length ? { kind: 'drafts', title: drafts.map((d) => d.title).slice(0, 3).join(', ') } : null;
			const asked = text || files.join(', ');
			const question: HistoryMessage | VoiceMessage = voice ? { role: 'user', text: asked, audio: voice.clip, seconds: voice.seconds } : { role: 'user', text: asked };
			this.#keep([question, { role: 'assistant', text: reply.text, card }], language);
		}
		return reply;
	}

	/** A reply with nothing asked (drafts opened from a link): shown at the end of the conversation. */
	reply(partial: LocalReply): Turn {
		const reply: Turn = { ...partial, id: this.#nextId++, role: 'assistant' };
		this.#add(reply);
		return reply;
	}

	#add(reply: Turn): void {
		this.turns.push(reply);
		if (this.turns.length > KEEP_TURNS) this.turns.splice(0, this.turns.length - KEEP_TURNS);
		if (!isOn(page.url.pathname, ASK_PATH)) this.unread = true;
	}

	/** Send a failed question again, from the screen it was first asked on (with its recording, if it was spoken). */
	retry(turn: Turn, language: string): Promise<Answer | null> {
		if (!turn.retry || this.sending) return Promise.resolve(null);
		const { text, screen, turnId, voice } = turn.retry;
		this.turns = this.turns.filter((x) => x.id !== turn.id && x.id !== turnId);
		return this.send(text, screen, language, false, voice);
	}

	/** A reply as it was read aloud: kept once, as its voice note, so it can be played again without asking twice. */
	keepVoice(turnId: number, mp3: Blob): void {
		const turn = this.turns.find((x) => x.id === turnId);
		if (!turn || turn.voice || !turn.messageId || !turn.conversation) return;
		const { messageId, conversation } = turn;
		turn.voice = { url: URL.createObjectURL(mp3), seconds: null };
		audioSeconds(mp3).then((seconds) => {
			if (turn.voice && seconds) turn.voice.seconds = seconds;
			void attachAudio(conversation, messageId, mp3, seconds);
		});
	}

	flash(text: string): void {
		this.notice = text;
		clearTimeout(this.#noticeTimer);
		this.#noticeTimer = setTimeout(() => (this.notice = ''), 2500);
	}
}

export const command = new Ask();

/** The Ask page, opened from a screen: /app/ai?from=/app/sell. */
export const askHref = (from: string) => `${ASK_PATH}?from=${encodeURIComponent(from).replace(/%2F/gi, '/')}`;

// ---- What each screen suggests ----

/** A suggestion is sent as-is, or (with `fill`) put in the box for the person to finish, e.g. with a dish name. */
export type Suggestion = { key: string; fill?: string };

const ask = (name: string): Suggestion => ({ key: `cmd.s.${name}` });
const SOLD_OUT: Suggestion = { key: 'cmd.s.sold_out', fill: 'cmd.fill.sold_out' };
const WHO: Suggestion = { key: 'cmd.s.who_customer', fill: 'cmd.fill.who_customer' };

/** Screen names go to the AI in English (it reads them as context); the person never sees this prefix. */
const SCREENS: { path: string; name: string; suggestions: Suggestion[] }[] = [
	{ path: '/app', name: 'Home', suggestions: [ask('needs_me'), ask('how_today'), ask('earn_more')] },
	{ path: '/app/sell', name: 'Sell', suggestions: [SOLD_OUT, WHO, ask('how_today')] },
	{ path: '/app/floor-board', name: 'Floor', suggestions: [ask('table_clean'), ask('tables_waiting'), ask('needs_me')] },
	{ path: '/app/orders', name: 'Orders', suggestions: [ask('refunds'), ask('how_today'), ask('next')] },
	{ path: '/app/attendance', name: 'Attendance', suggestions: [ask('late'), ask('needs_me'), ask('next')] },
	{ path: '/app/reports', name: 'Reports', suggestions: [ask('explain'), ask('earn_more'), ask('next')] },
	{ path: '/app/catalog', name: 'Catalogue', suggestions: [ask('least_profit'), SOLD_OUT, ask('next')] },
	{ path: '/app/customers', name: 'Customers', suggestions: [ask('next'), ask('how_today'), ask('needs_me')] },
	{ path: '/app/todo', name: 'To-do', suggestions: [ask('needs_me'), ask('next'), ask('how_today')] }
];
const DEFAULT_SUGGESTIONS = [ask('next'), ask('needs_me'), ask('how_today')];

/** Opened from the menu rather than from a screen: questions about the business as a whole. */
export const GENERAL_SUGGESTIONS: Suggestion[] = ['today', 'earn_more', 'top_profit', 'lapsed', 'cash'].map((name) => ({ key: `ai.q.${name}` }));

/** Is this path the screen at href, or inside it? ("/app" is Home only.) */
export const isOn = (pathname: string, href: string) =>
	href === '/app' ? pathname === '/app' || pathname === '/app/' : pathname === href || pathname.startsWith(`${href}/`);

/** The screen's English name (null when not a named screen) and its suggestions. */
export function screenFor(pathname: string): { name: string | null; suggestions: Suggestion[] } {
	const screen = SCREENS.find((s) => isOn(pathname, s.path));
	return screen ? { name: screen.name, suggestions: screen.suggestions } : { name: null, suggestions: DEFAULT_SUGGESTIONS };
}

/** The menu item for a path: the longest href that contains it. */
export function navItemFor<T extends { href: string }>(items: T[], pathname: string): T | undefined {
	return items.filter((item) => isOn(pathname, item.href)).sort((a, b) => b.href.length - a.href.length)[0];
}

/** Suggestion words in the UI language, in the business's own wording where it has one (dish, chair). */
export const suggestionText = (key: string, template: string) => tFirst([`${key}.${template}`, key], key);

/** Only screens inside the app may be opened for the person. */
export const isAppPath = (href: string | null | undefined): href is string => !!href && /^\/app(\/|$|\?)/.test(href);

/** The server's words from a failed call, e.g. "Your role cannot apply proposals." */
export function errorText(error: unknown): string {
	if (typeof error === 'string' && /^\s*</.test(error)) return ''; // a crash page (HTML), not words for a person
	const { message, fields } = readError(error);
	return [message, ...Object.entries(fields).filter(([key]) => key !== 'code').map(([, text]) => text)].filter(Boolean).join(' ');
}
