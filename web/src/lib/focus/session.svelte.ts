// Focus mode's conversation. It runs on two-way live voice (OpenAI Realtime over WebRTC): Vidhura hears the person
// even while speaking, so they can cut in, and its tools put cards on the screen as it answers. When live voice
// can't start (or drops), the same conversation runs on the standard voice instead: record until a pause, turn it
// into text (Sarvam), ask Vidhura, read the answer aloud (Sarvam), and listen again. There, a plain "yes" or "no"
// after "Shall I…?" is answered here without another AI call.
//
// A visit is one stretch in Focus, from arriving to Exit. It is kept in sessionStorage (the cards, the last few lines
// said, whether Vidhura has greeted), so a reload, a dropped call or a hang-up after quiet minutes carries on where it
// was: the cards come back and Vidhura never greets twice.
import { addCost, aiProblem, costOf, plain, type AiProblem, type Cost } from '#lib/ai/shared.ts';
import { errorText, isAppPath } from '#lib/ai/command.svelte.ts';
import type { AiBill } from '#lib/ai/bill.ts';
import { appendMessages, appendVoice, flushMessages, startConversation, type HistoryMessage } from '#lib/ai/history.ts';
import { pickVoice, speakable, ttsSupported } from '#lib/ai/speech.ts';
import { canRecord, checkServerVoice, record, serverVoice, speakServer, stopVoice, transcribe, type Recording } from '#lib/ai/voice.svelte.ts';
import { api } from '#lib/api/client.ts';
import type { components } from '#lib/api/schema.ts';
import { i18n, isLang, t } from '#lib/i18n/index.svelte.ts';
import { normalise, yesOrNo, type YesNo } from './match.ts';
import { canRealtime, RealtimeError, RealtimeLink, type ServerEvent } from './realtime.ts';
import { sayIn, speechLang } from './say.ts';
import { cardTitle } from './titles.ts';
import { BILL_KINDS, inrPaise, list, obj, str, type Action, type ActionCard, type BillCard, type CameraView, type CardState, type Data, type Draft, type FeedItem, type FocusCard, type UpiQr } from './types.ts';
import { findScreen } from './screens.ts';
import { Clip, type Recorded } from './clips.ts';
import { goto } from '$app/navigation';

export type Phase = 'idle' | 'listening' | 'transcribing' | 'thinking' | 'speaking';
export type Engine = 'live' | 'standard';
export type ProblemKind = AiProblem | 'mic_blocked' | 'no_mic' | 'voice' | 'voice_down' | 'voice_credits';
export type Problem = { kind: ProblemKind; retry?: { text: string; lang: string } };
/** Why Vidhura is resting: two quiet turns, three quiet minutes on live voice, or the person ended the call. */
export type Rest = 'quiet' | 'ended' | null;

type Turn = { role: 'user' | 'assistant'; text: string };
type ReplyLanguage = components['schemas']['ReplyLanguageEnum'];
type Found = { actions?: unknown; drafts?: unknown; bill?: unknown; visuals?: unknown[]; upi?: unknown; billDetails?: unknown };

const REPLY_LANGUAGES = new Set(['en', 'hi', 'kn', 'te', 'ta', 'ml', 'mr', 'bn', 'gu', 'pa', 'od']);
const LANGUAGE_NAMES: Record<string, string> = { en: 'English', hi: 'Hindi', kn: 'Kannada', te: 'Telugu' };

const HISTORY_TURNS = 6;
/** Lines said in a visit that are kept (and given back to live voice after a reconnect). */
const TRANSCRIPT_KEEP = 8;
/** A saved visit carries on after a reload if the page was open this recently. */
const VISIT_KEEP_MS = 15 * 60_000;
const VISIT_KEY = 'vidhura.focus.visit';
/** Live voice dropped: try again after these waits, then carry on with the standard voice. */
const RECONNECT_WAITS = [800, 2500, 6000];
/** A tool that hasn't answered by now has failed (Vidhura says so and listens again). */
const TOOL_TIMEOUT_MS = 30_000;
/** The standard voice's answer (it may look at several things first). */
const ASK_TIMEOUT_MS = 75_000;
const TRANSCRIBE_TIMEOUT_MS = 30_000;
/** Live voice: thinking with no word from the voice service for this long means the reply was lost. */
const STUCK_MS = 45_000;
/** Standard voice: two quiet turns in a row and it stops listening until tapped. */
const QUIET_TURNS = 2;
/** Live voice: hang up after three quiet minutes, to save credits. */
const LIVE_QUIET_MS = 3 * 60_000;
/** A card that has had its moment steps back into the "earlier" row. */
const CARD_MOMENT_MS = 100_000;
/** Earlier cards fade away after this long. */
const EARLIER_MS = 4 * 60_000;
const KEEP_CARDS = 8;
const FEED_EVERY_MS = 120_000;
/** Live voice errors that need nothing (a cancel with nothing to cancel, a reply already under way). */
const HARMLESS = new Set(['response_cancel_not_active', 'conversation_already_has_active_response', 'input_audio_buffer_commit_empty']);

const IDLE_CARD: CardState = { busy: null, error: '' };

let nextId = 1;
// Unique across reloads too: a restored card keeps its id, and a new one must not take it.
const uid = (prefix: string) => `${prefix}-${Date.now().toString(36)}${(nextId++).toString(36)}`;

/** What a visit keeps across a reload. */
type Visit = {
	v: 1;
	/** Business and person: another sign-in in this tab never gets someone else's visit. */
	owner: string;
	startedAt: number;
	savedAt: number;
	/** Live voice failed once this visit and the person was told; never said again. */
	switched: boolean;
	cards: FocusCard[];
	focusId: string | null;
	awaiting: string[];
	cardState: Record<string, CardState>;
	transcript: Turn[];
	lineLang: string;
	conversation: string | null;
};

const visitKey = (owner: string) => `${VISIT_KEY}.${owner}`;

function readVisit(owner: string): Visit | null {
	try {
		const raw = sessionStorage.getItem(visitKey(owner));
		if (!raw) return null;
		const visit = JSON.parse(raw) as Visit;
		if (visit?.v !== 1 || visit.owner !== owner || !Array.isArray(visit.cards) || !Array.isArray(visit.transcript)) return null;
		if (Date.now() - Number(visit.savedAt) > VISIT_KEEP_MS) return null;
		return visit;
	} catch {
		return null;
	}
}

function forgetVisit(owner: string): void {
	try {
		sessionStorage.removeItem(visitKey(owner));
	} catch {
		// storage blocked: nothing was kept either
	}
}

// The day's first hello: once a day per person and business, remembered on this device.
const helloKey = (owner: string) => `vidhura.focus.hello.${owner}`;
const localDay = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

function helloDue(owner: string): boolean {
	try {
		return localStorage.getItem(helloKey(owner)) !== localDay();
	} catch {
		return false; // can't remember it: better quiet than a hello every time
	}
}

function helloSaid(owner: string): void {
	try {
		localStorage.setItem(helloKey(owner), localDay());
	} catch {
		// see helloDue
	}
}

/** Live voice tools that change something: the orb shows it's acting while they run. */
const ACTING_TOOLS = new Set(['confirm_action', 'cancel_action', 'collect_upi', 'answer_drafts', 'mark_upi_paid_test', 'cancel_upi_qr']);
/** Tools about "the bill": the screen tells the server which bill card is in front, so "it" means that bill. */
const BILL_AWARE_TOOLS = new Set(['read', 'prepare_operation', 'collect_upi', 'take_payment', 'send_bill', 'confirm_action']);
/** The answer "UPI" (or "QR") to "How would you like to receive it?". */
const UPI_WORDS = /\bu\s?p\s?i\b|\bqr\b|\bscan\b|यूपीआई|यू\s*पी\s*आई|ಯುಪಿಐ|యూపీఐ/;
/** Said while the camera is up: take the photo now. */
const TAKE_WORDS = /\b(take|click|capture|snap|shoot)\b|\b(photo|picture|pic)\s+(lo|le\s+lo|khicho|kheencho|now)\b|फ़ोटो\s*(लो|लें|खींचो)|फोटो\s*(लो|लें|खींचो)|ಫೋಟೋ\s*(ತೆಗೆ|ತಗೊ)|ఫోటో\s*(తీయి|తీసుకో)/;
/** The bill a card shows, if it is a bill card. */
const billOf = (card: FocusCard | null | undefined): string =>
	card?.kind === 'bill' ? card.order || card.upi?.order || orderOf(card.hold) || orderOf(card.settle) || '' : '';

/** Resolves with `fallback` if `promise` hasn't settled in `ms`. */
function within<T>(promise: Promise<T>, ms: number, fallback: T): Promise<T> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const late = new Promise<T>((resolve) => (timer = setTimeout(() => resolve(fallback), ms)));
	return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}

const clip = (text: string, n: number) => (text.length > n ? `${text.slice(0, n - 1)}…` : text);

/** The action in a card that is waiting for a yes, if any. */
export function pendingAction(card: FocusCard): Action | null {
	if (card.kind === 'action') return card.action.status === 'pending' ? card.action : null;
	if (card.kind === 'bill') return [card.send, card.settle, card.hold].find((a) => a?.status === 'pending') ?? null;
	return null;
}

export const isPending = (card: FocusCard | undefined): boolean =>
	!!card && (card.kind === 'drafts' ? card.status === 'pending' : !!pendingAction(card));

/** A bill card whose UPI QR is up, waiting for the customer to pay. */
export const qrWaiting = (card: FocusCard | undefined | null): card is BillCard => card?.kind === 'bill' && card.upi?.status === 'pending';

/** Waiting for something (a yes, or a payment): it stays in front and doesn't fade. */
const isWaiting = (card: FocusCard) => isPending(card) || qrWaiting(card);

/** "Customer paid", "mark it paid", "payment ho gaya": said while a test QR is up. */
const PAID_WORDS =
	/\b(customer|he|she|they|guest|sir|madam)\s+(has\s+|have\s+)?paid\b|\bmark(ed)?\s+(it\s+|as\s+|it\s+as\s+)?paid\b|\b(payment|paisa|paise)\s+(done|received|ho\s+gaya|aa\s+gaya|aa\s+gaye|mil\s+gaya)\b|\bpaid\s+(ho\s+gaya|kar\s+diya)\b|^(paid|it'?s\s+paid)$|पेमेंट\s*हो\s*गया|भुगतान\s*हो\s*गया|पैसे\s*आ\s*गए/;

const orderOf = (action: Action | null) => (action ? str(obj(action.params).order) : '');

const actionsIn = (card: FocusCard): Action[] =>
	card.kind === 'action' ? [card.action] : card.kind === 'bill' ? [card.hold, card.settle, card.send].filter((a): a is Action => !!a) : [];

export class FocusSession {
	engine = $state<Engine | null>(null);
	/** Live voice is being connected. */
	connecting = $state(false);
	phase = $state<Phase>('idle');
	/** Standard voice: listen again after each answer. Live voice: the microphone is on. */
	handsFree = $state(true);
	/** Live voice: the microphone is muted (the call stays up). */
	muted = $state(false);
	/** The person's last words, as heard (or typed). */
	heard = $state('');
	/** Vidhura's line on screen, its language, and how much of it has been said (0 to 1). */
	line = $state('');
	lineLang = $state<string>('en');
	spoken = $state(1);
	/** What this reply used (the answer, reading it aloud, or the live voice turn), shown small under the caption. */
	lineCost = $state<Cost | null>(null);
	problem = $state<Problem | null>(null);
	rest = $state<Rest>(null);
	micBlocked = $state(false);
	typing = $state(false);
	/** Sound can't start until the person taps (the page was opened directly, not from the app). */
	needsTap = $state(false);
	/** Thinking for more than a moment: "Looking at your numbers…". */
	slow = $state(false);
	cards = $state<FocusCard[]>([]);
	cardState = $state<Record<string, CardState>>({});
	focusId = $state<string | null>(null);
	/** The job under way ("Bill to payment": its steps, done and current) and the reminder for when it ends, shown as
	 * a slim strip above the card in front (it never takes the front from a bill or its QR). */
	job = $state<Data | null>(null);
	/** Standard voice: a screen the answer pointed to ("Open Reports"); Focus stays put until it is tapped. */
	navigate = $state<string | null>(null);
	/** Why live voice couldn't start (for the developer console and tests), or ''. */
	liveIssue = $state('');
	/** The camera, while a bill or receipt photo is taken and read into drafts ("scan this bill"). */
	camera = $state<CameraView | null>(null);
	cameraStream = $state.raw<MediaStream | null>(null);
	/** Takes the photo from the camera on screen (set by the camera view while it shows). */
	#grab: (() => Promise<Blob | null>) | null = null;
	/** Cards that were in front, oldest first: "go back" brings the one before back. */
	#trail: string[] = [];

	#link: RealtimeLink | null = null;
	#mic = 0;
	/** Counts turns, so a live reply's cost that arrives late never lands under the next one. */
	#turnNo = 0;
	/** What was said this visit, on either voice (the standard voice's brain reads it; live voice gets it back after a reconnect). */
	#history = $state<Turn[]>([]);
	#awaiting: string[] = [];
	#lang: string = i18n.lang;
	#listenToken = 0;
	#sayToken = 0;
	#askToken = 0;
	#saying = false;
	#busy = false;
	#recording: Recording | null = null;
	#audio: HTMLAudioElement | null = null;
	#analyser: AnalyserNode | null = null;
	#samples: Uint8Array<ArrayBuffer> | null = null;
	#ctx: AudioContext | null = null;
	#quietTurns = 0;
	#alive = true;
	#name = '';
	#location = '';
	#focusedAt = 0;
	/** The first card of this turn has taken the stage; later ones wait in the earlier row (unless they need a yes). */
	#turnFocused = false;
	#slowTimer: ReturnType<typeof setTimeout> | undefined;
	#feedTimer: ReturnType<typeof setInterval> | undefined;
	#quietTimer: ReturnType<typeof setInterval> | undefined;
	#progressRaf = 0;
	#seen = new Set<string>();
	// Live voice bookkeeping.
	#lastActivity = Date.now();
	#lineResponse = '';
	#speakingLive = false;
	#toolJobs = new Map<string, Promise<void>[]>();
	#hiddenMute = false;
	/** When the voice service last said anything (to notice a reply that never comes). */
	#lastEvent = Date.now();
	/** A failed live reply is asked for once more, then Vidhura says it went wrong. */
	#retriedFailed = false;
	/** The live reply under way, and replies stopped because the screen answered for them (their tools don't run). */
	#responseId = '';
	#dropped = new Set<string>();
	/** A live reply is under way; a note sent now gets its reply once that one is done. */
	#responseActive = false;
	/** When the person last started talking, and when the voice service last started a reply (to notice a turn that
	 * got no reply, e.g. words said over the day's hello). */
	#speechAt = 0;
	#replyAt = 0;
	#queuedCreate = false;
	/** What the server said comes next after a yes this screen carried out (ask how to pay, offer to send), for live voice. */
	#serverNext: string[] = [];
	/** Standard voice: the bill whose "How would you like to receive it?" is waiting for an answer. */
	#payChoice = '';
	/** QRs being checked or closed now (each is checked by one request at a time). */
	#upiBusy = new Set<string>();
	#upiTimer: ReturnType<typeof setInterval> | undefined;
	#reconnecting = false;
	/** Changes being carried out now (a confirmed action, a bill settled, a QR made): the orb shows `acting`. */
	#acting = $state(0);
	// The visit.
	/** Carried on from before a reload: no hello. */
	#restored = false;
	#owner = '';
	#startedAt = 0;
	#switched = false;
	#conversation: string | null = null;
	/** The visit's saved conversation (Ask Vidhura → History): started with the first line said, kept across reloads. */
	#hid: Promise<string | null> | string | null = null;
	/** Vidhura's words before the person's first line (kept back until there is a conversation to save). */
	#beforeFirst: { message: HistoryMessage; audio?: Promise<Recorded | null> }[] = [];
	/** History is written in order: a line waits for its voice note (if it has one) before the next goes in. */
	#logChain: Promise<void> = Promise.resolve();
	// Voice notes.
	/** Standard voice: the person's last recorded question, until its words are saved. */
	#questionClip: Recorded | null = null;
	/** Standard voice: the next reply's audio (the server voice's mp3), for the line just saved. */
	#sayAudio: ((r: Recorded | null) => void) | null = null;
	/** Live voice: the person's turn being recorded, and the last one finished (until its transcript arrives). */
	#userClip: Clip | null = null;
	#userDone: Promise<Recorded | null> | null = null;
	/** Live voice: Vidhura's reply being recorded, by reply, and transcripts waiting for theirs. */
	#voiceClip: Clip | null = null;
	#voiceByResponse = new Map<string, Clip>();
	#voiceWaiters = new Map<string, (clip: Clip | null) => void>();
	/** Exit: the visit is over and must not be saved again. */
	#left = false;
	#saveTimer: ReturnType<typeof setTimeout> | undefined;
	#stopSaving: (() => void) | null = null;
	#onVisibility = () => {
		if (this.engine === 'live' && this.#link) {
			// A hidden tab doesn't listen; it picks up again on return (unless the person muted it).
			if (document.hidden && !this.muted) {
				this.#hiddenMute = true;
				this.#link.setMuted(true);
			} else if (!document.hidden && this.#hiddenMute) {
				this.#hiddenMute = false;
				this.#link.setMuted(this.muted);
			}
			return;
		}
		if (document.hidden && (this.phase === 'listening' || this.phase === 'transcribing')) this.#abortListening(true);
	};

	constructor() {
		document.addEventListener('visibilitychange', this.#onVisibility);
		// A UPI QR on a bill is checked every few seconds until it is paid (or runs out).
		this.#upiTimer = setInterval(() => void this.#checkUpi(), 3000);
		// Whatever the visit keeps changes (a card, its state, a line said): save it a moment later, once.
		this.#stopSaving = $effect.root(() => {
			$effect(() => {
				void $state.snapshot(this.cards);
				void $state.snapshot(this.cardState);
				void $state.snapshot(this.#history);
				void this.focusId;
				void this.engine;
				this.#persist();
			});
		});
	}

	// ---- What the screen reads ----

	get focus(): FocusCard | null {
		return this.cards.find((c) => c.id === this.focusId) ?? null;
	}

	/** Earlier cards, newest first (up to 3). */
	get earlier(): FocusCard[] {
		return this.cards
			.filter((c) => c.id !== this.focusId)
			.sort((a, b) => b.at - a.at)
			.slice(0, 3);
	}

	/** Vidhura asked for a yes or no and is waiting for it. */
	get awaitingAnswer(): boolean {
		if (this.draftsNeedCheck) return false;
		if (this.engine === 'live') return isPending(this.focus ?? undefined);
		return this.#awaiting.some((id) => isPending(this.cards.find((c) => c.id === id)));
	}

	/** Drafts in front that couldn't be saved as they are: they need a look and a tap, not another yes. */
	get draftsNeedCheck(): boolean {
		const card = this.focus;
		return card?.kind === 'drafts' && (card.status === 'partial' || (card.status === 'pending' && !!this.cardState[card.id]?.error));
	}

	get orb(): 'idle' | 'listening' | 'thinking' | 'speaking' | 'acting' {
		if (this.connecting) return 'thinking';
		if (this.#acting > 0) return 'acting';
		return this.phase === 'transcribing' ? 'thinking' : this.phase;
	}

	/** Carry out a change with the orb showing it (counted, so overlapping changes keep it acting until all end). */
	async #act<T>(work: () => Promise<T>): Promise<T> {
		this.#acting++;
		try {
			return await work();
		} finally {
			this.#acting = Math.max(0, this.#acting - 1);
		}
	}

	/** The pause control: live voice mutes the microphone, standard voice stops listening. */
	get paused(): boolean {
		return this.engine === 'live' ? this.muted : !this.handsFree;
	}

	/** Live voice is connected now. */
	get live(): boolean {
		return this.engine === 'live' && !!this.#link?.connected;
	}

	stateOf(id: string): CardState {
		return this.cardState[id] ?? IDLE_CARD;
	}

	#cardStateFor(id: string): CardState {
		this.cardState[id] ??= { busy: null, error: '' };
		return this.cardState[id];
	}

	/** Loudness for the orb, 0 to 1: the microphone while listening, Vidhura's voice while speaking. */
	level = (): number => {
		const link = this.#link;
		if (this.engine === 'live' && link) {
			if (this.phase === 'speaking') return link.voiceLevel();
			if (this.phase === 'listening') return link.micLevel();
			return 0;
		}
		if (this.phase === 'listening') return this.#mic;
		if (this.phase !== 'speaking') return 0;
		if (this.#analyser && this.#samples) {
			this.#analyser.getByteTimeDomainData(this.#samples);
			let sum = 0;
			for (const v of this.#samples) sum += ((v - 128) / 128) ** 2;
			return Math.min(1, Math.sqrt(sum / this.#samples.length) * 2); // it reads the louder path, already lifted
		}
		// No meter (the browser's own voice): a speech-like rise and fall.
		const t = performance.now() / 1000;
		return Math.max(0, 0.34 + 0.24 * Math.sin(t * 9.3) * Math.sin(t * 2.7 + 1) + 0.1 * Math.sin(t * 17.1));
	};

	// ---- Starting and stopping ----

	/**
	 * Arrive. `canSound`: the page was opened by a tap in the app, so voice may start straight away.
	 * `owner`: the business and the person, so a visit from before a reload carries on (cards back, no second greeting).
	 */
	async open({ name, location, canSound, owner }: { name: string; location: string; canSound: boolean; owner: string }): Promise<void> {
		this.#name = name;
		this.#location = location;
		this.#owner = owner;
		const visit = readVisit(owner);
		if (visit) this.#restore(visit);
		else this.#startedAt = Date.now();
		this.#persist();
		if (!canSound) {
			this.spoken = 1;
			this.needsTap = true;
			this.phase = 'idle';
			return;
		}
		await this.#start();
	}

	/** Back from a reload: the same cards, the last thing Vidhura said, and what was said before it. */
	#restore(visit: Visit): void {
		this.#restored = true;
		this.#startedAt = visit.startedAt || Date.now();
		this.#switched = !!visit.switched;
		this.#conversation = visit.conversation ?? null;
		this.#hid = this.#conversation;
		this.#history = visit.transcript.filter((t) => (t?.role === 'user' || t?.role === 'assistant') && typeof t.text === 'string');
		this.cards = visit.cards;
		// "Open the Profit screen?" from before is not a question any more.
		for (const c of this.cards) if (c.kind === 'action' && str(c.action.kind) === 'open_screen' && c.action.status === 'pending') c.action.status = 'cancelled';
		const ids = new Set(this.cards.map((c) => c.id));
		this.focusId = visit.focusId && ids.has(visit.focusId) ? visit.focusId : null;
		// The card in front gets its moment again, rather than stepping back at once.
		this.#focusedAt = Date.now();
		this.#awaiting = (visit.awaiting ?? []).filter((id) => ids.has(id));
		const states: Record<string, CardState> = {};
		for (const [id, s] of Object.entries(visit.cardState ?? {})) if (ids.has(id)) states[id] = { busy: null, error: str(s?.error) };
		this.cardState = states;
		const last = [...this.#history].reverse().find((t) => t.role === 'assistant');
		if (last) {
			this.line = last.text;
			this.lineLang = visit.lineLang || i18n.lang;
			this.spoken = 1;
		}
	}

	/** Save the visit a moment from now (many changes in a row are saved once). */
	#persist(): void {
		clearTimeout(this.#saveTimer);
		this.#saveTimer = setTimeout(() => this.#save(), 300);
	}

	#save(): void {
		clearTimeout(this.#saveTimer);
		if (!this.#owner || this.#left || !this.#startedAt) return;
		const visit: Visit = {
			v: 1,
			owner: this.#owner,
			startedAt: this.#startedAt,
			savedAt: Date.now(),
			switched: this.#switched,
			cards: $state.snapshot(this.cards) as FocusCard[],
			focusId: this.focusId,
			awaiting: [...this.#awaiting],
			cardState: $state.snapshot(this.cardState),
			transcript: $state.snapshot(this.#history).slice(-TRANSCRIPT_KEEP),
			lineLang: this.lineLang,
			conversation: this.#conversation
		};
		try {
			sessionStorage.setItem(visitKey(this.#owner), JSON.stringify(visit));
		} catch {
			// storage full or blocked: this visit just won't survive a reload
		}
	}

	async #start(): Promise<void> {
		this.unlockAudio();
		this.#turnFocused = false;
		// The day's first visit gets one short hello by name; every other open, reload or reconnect just listens.
		const hello = !this.#restored && !!this.#owner && helloDue(this.#owner);
		if (canRealtime() && (await this.#goLive())) {
			if (hello) this.#sayHello();
			return;
		}
		if (!this.#alive) return;
		await this.#startStandard(hello);
	}

	/** "Hi Nisha, how can I help?": the day's first hello, in the app's language, and nothing more. */
	#helloLine(): string {
		const name = this.#name.trim();
		return name ? sayIn(i18n.lang, 'focus.say.hello', { name }) : sayIn(i18n.lang, 'focus.say.hello_plain');
	}

	/** Live voice: Vidhura says the day's hello (only that: no tools, no news), then listens. */
	#sayHello(): void {
		const link = this.#link;
		if (!link) return;
		helloSaid(this.#owner);
		const line = this.#helloLine();
		link.send({
			type: 'conversation.item.create',
			item: { type: 'message', role: 'system', content: [{ type: 'input_text', text: `Say the day's first hello now: exactly "${line}" and nothing else.` }] }
		});
		link.send({ type: 'response.create', response: { tool_choice: 'none' } });
	}

	/**
	 * Connect live voice and listen. Vidhura never speaks first: its first words answer the person. After a reload or
	 * a dropped call it is told what was said so far, so it carries on from there.
	 */
	async #goLive(): Promise<boolean> {
		this.connecting = true;
		this.phase = 'thinking';
		this.problem = null;
		this.rest = null;
		const link = new RealtimeLink(
			(event) => this.#onLive(event),
			(why) => this.#liveLost(why)
		);
		try {
			await link.connect(i18n.lang, this.#ctx);
		} catch (e) {
			this.connecting = false;
			const kind = e instanceof RealtimeError ? e.kind : 'network';
			this.liveIssue = e instanceof Error ? e.message : String(e);
			console.warn('Focus: live voice could not start.', this.liveIssue);
			if (kind === 'mic_blocked') this.micBlocked = true;
			if (kind === 'no_credits') this.problem = { kind: 'no_credits' };
			return false;
		}
		this.connecting = false;
		if (!this.#alive) {
			link.close();
			return false;
		}
		this.#link = link;
		this.liveIssue = '';
		this.engine = 'live';
		this.muted = false;
		this.phase = 'listening';
		this.#speakingLive = false;
		this.#responseActive = false;
		this.#queuedCreate = false;
		this.#lastActivity = this.#lastEvent = Date.now();
		clearInterval(this.#quietTimer);
		this.#quietTimer = setInterval(() => this.#checkQuiet(), 10_000);
		// Nothing is asked of the model now (no greeting, no look at what needs the person): it waits to be spoken to.
		// Carrying on after a reload or a dropped call, it gets what was said so far, as a note (still silent).
		const note = this.#earlierNote();
		if (note) link.send({ type: 'conversation.item.create', item: { type: 'message', role: 'system', content: [{ type: 'input_text', text: note }] } });
		return true;
	}

	/** For live voice after a reconnect: what was said so far, what is on the screen, and what waits for a yes. */
	#earlierNote(): string {
		const said = this.#history.slice(-TRANSCRIPT_KEEP).map((t) => `${t.role === 'user' ? 'Person' : 'Vidhura'}: ${clip(t.text.replace(/\s+/g, ' '), 240)}`);
		const onScreen = [...this.cards].sort((a, b) => b.at - a.at).slice(0, 4).map((c) => cardTitle(c));
		const waiting: string[] = [];
		for (const card of this.cards) {
			if (card.kind === 'drafts' && card.status === 'pending') {
				waiting.push(`drafts to save (${card.drafts.map((d) => d.title).join(', ')}); the screen saves or throws them away when the person says yes or no, so call no tool for that answer`);
				continue;
			}
			const action = pendingAction(card);
			if (action) waiting.push(`${action.summary} (action_id ${action.id})`);
			if (qrWaiting(card) && card.upi) {
				const test = card.upi.sandbox ? ' (a test QR: if the person says the customer paid, call mark_upi_paid_test)' : '';
				waiting.push(`a UPI QR for ${inrPaise(card.upi.amount_paise)}${card.upi.table ? ` for ${card.upi.table}` : ''} is on the screen for the customer to pay${test}`);
			}
		}
		const bill = this.currentBill;
		if (bill) waiting.push(`the current bill ('it', 'the bill') is the bill card with id ${bill}`);
		if (!said.length && !waiting.length) return '';
		return [
			'The call reconnected. Carry on from where the conversation was: no greeting, no opener, and wait for the person to speak.',
			said.length ? `Earlier in this conversation:\n${said.join('\n')}` : '',
			onScreen.length ? `On the screen now: ${onScreen.join(', ')}.` : '',
			waiting.length ? `Waiting now: ${waiting.join('; ')}.` : ''
		]
			.filter(Boolean)
			.join('\n');
	}

	/** Standard voice: the day's hello if it is due, else listen straight away. */
	async #startStandard(hello = false): Promise<void> {
		this.engine = 'standard';
		this.connecting = false;
		checkServerVoice();
		clearInterval(this.#feedTimer);
		this.#feedTimer = setInterval(() => this.#watch(), FEED_EVERY_MS);
		if (this.micBlocked) {
			this.typing = true;
			this.problem = { kind: 'mic_blocked' };
		}
		if (hello) {
			helloSaid(this.#owner);
			const line = this.#helloLine();
			this.#remember('assistant', line);
			void this.#say(line, i18n.lang, 'listen');
		} else {
			const canListen = this.handsFree && !this.typing && !this.micBlocked && !document.hidden && canRecord();
			if (canListen) void this.listen();
			else this.phase = 'idle';
		}
		// What needs the person now is only noted, so the regular check later brings up what is new, not this.
		const items = await this.#feed();
		items.forEach((i) => this.#seen.add(`${i.kind}:${i.title}`));
	}

	/** Leave Focus for good (Exit): the visit is over; the next one starts fresh. */
	leave(): void {
		this.#left = true;
		clearTimeout(this.#saveTimer);
		if (this.#owner) forgetVisit(this.#owner);
		void flushMessages();
		this.destroy();
	}

	destroy(): void {
		if (!this.#left && this.#alive) this.#save(); // a reload or a hot update: keep the visit as it is now
		this.#alive = false;
		this.closeCamera();
		this.#stopClips();
		clearTimeout(this.#saveTimer);
		this.#stopSaving?.();
		this.#stopSaving = null;
		this.#link?.close();
		this.#link = null;
		this.#abortListening(false);
		this.#stopSound();
		clearTimeout(this.#slowTimer);
		clearInterval(this.#feedTimer);
		clearInterval(this.#quietTimer);
		clearInterval(this.#upiTimer);
		document.removeEventListener('visibilitychange', this.#onVisibility);
		this.#ctx?.close().catch(() => {});
		this.#ctx = null;
	}

	/**
	 * A line said in this visit, by the person or by Vidhura: kept for the visit, and in the person's history with its
	 * voice note when there is one. On the standard voice, Vidhura's line is about to be read aloud: its audio is
	 * picked up by #say.
	 */
	#remember(role: Turn['role'], text: string, audio?: Promise<Recorded | null>): void {
		const words = text.trim();
		if (!words) return;
		this.#history.push({ role, text: words });
		if (this.#history.length > 2 * TRANSCRIPT_KEEP) this.#history.splice(0, this.#history.length - 2 * TRANSCRIPT_KEEP);
		if (!audio && role === 'assistant' && this.engine !== 'live') {
			let resolve: (r: Recorded | null) => void = () => {};
			audio = new Promise<Recorded | null>((r) => (resolve = r));
			this.#sayAudio?.(null);
			this.#sayAudio = resolve;
			setTimeout(() => resolve(null), 30_000);
		}
		this.#log({ role, text: words }, audio);
	}

	/** Live voice: the recording of this reply's voice, for its line in History (null if it never played). */
	#voiceNoteFor(responseId: string): Promise<Recorded | null> {
		const clip = this.#voiceByResponse.get(responseId);
		if (clip) {
			this.#voiceByResponse.delete(responseId);
			return clip.done;
		}
		// The words were ready before the voice started: wait a moment for it.
		return new Promise((resolve) => {
			this.#voiceWaiters.set(responseId, (c) => (c ? void c.done.then(resolve) : resolve(null)));
			setTimeout(() => {
				if (this.#voiceWaiters.delete(responseId)) resolve(null);
			}, 8000);
		});
	}

	/** Live voice: Vidhura's voice started for a reply (recorded until it stops or the next one starts). */
	#voiceStarted(responseId: string): void {
		this.#voiceClip?.stop();
		this.#voiceClip = Clip.start(this.#link?.voiceStream);
		if (!responseId) return;
		const waiter = this.#voiceWaiters.get(responseId);
		if (waiter) {
			this.#voiceWaiters.delete(responseId);
			waiter(this.#voiceClip);
		} else if (this.#voiceClip) this.#voiceByResponse.set(responseId, this.#voiceClip);
		// Replies whose words never came (a cancelled one) don't keep their recordings.
		if (this.#voiceByResponse.size > 6) this.#voiceByResponse.delete(this.#voiceByResponse.keys().next().value ?? '');
	}

	/** Every recording ends (the call ended, dropped, or Focus closed). */
	#stopClips(): void {
		this.#userClip?.stop();
		this.#userClip = null;
		this.#voiceClip?.stop();
		this.#voiceClip = null;
	}

	/** The standard voice's last recorded question, for the line about to be saved (once). */
	#takeQuestionClip(): Promise<Recorded | null> | undefined {
		const clip = this.#questionClip;
		this.#questionClip = null;
		return clip ? Promise.resolve(clip) : undefined;
	}

	/**
	 * Into the saved conversation, in order. The person's first line starts it; what Vidhura said or showed before
	 * that (the day's hello) waits and goes in just before it, so a visit where nothing was asked leaves nothing.
	 */
	#log(message: HistoryMessage, audio?: Promise<Recorded | null>): void {
		if (!this.#hid && message.role !== 'user') {
			this.#beforeFirst.push({ message, audio });
			return;
		}
		if (!this.#hid) {
			const started = startConversation('focus', i18n.lang, { location: this.#location || null });
			this.#hid = started;
			void started.then((id) => {
				if (this.#hid !== started) return;
				this.#hid = id;
				this.#conversation = id;
				if (!this.#left) this.#persist();
			});
		}
		const hid = this.#hid;
		for (const entry of [...this.#beforeFirst.splice(0), { message, audio }]) {
			this.#logChain = this.#logChain
				.then(async () => {
					// A voice note comes with its line; a recording that never finishes leaves the line on its own.
					const note = entry.audio ? await within(entry.audio, 60_000, null) : null;
					if (note) appendVoice(hid, { ...entry.message, audio: note.blob, seconds: note.seconds || null });
					else appendMessages(hid, entry.message);
				})
				.catch(() => {});
		}
	}

	/** Called on any tap or key: lets sound play and lets the orb hear voices. */
	unlockAudio(): void {
		try {
			this.#ctx ??= new AudioContext();
			if (this.#ctx.state === 'suspended') this.#ctx.resume().catch(() => {});
		} catch {
			this.#ctx = null;
		}
	}

	// ---- The orb, the space bar, pause, end ----

	/** Tap the orb: begin, talk, send now, interrupt Vidhura, or wake it up again. */
	tap(): void {
		this.unlockAudio();
		this.#touch();
		if (this.needsTap) {
			this.needsTap = false;
			void this.#start();
			return;
		}
		if (this.connecting) return;
		if (this.engine === 'live') {
			if (!this.#link) {
				// Ended (by the person, or after three quiet minutes): connect again, quietly.
				void this.#goLive().then((ok) => {
					if (!ok && this.#alive) this.#fallBack();
				});
				return;
			}
			if (this.muted) return this.setMuted(false);
			if (this.phase === 'speaking' || this.phase === 'thinking') return this.interrupt();
			return;
		}
		this.rest = null;
		if (this.#saying) return this.interrupt();
		if (this.phase === 'listening') {
			this.#recording?.stop();
			return;
		}
		if (this.phase === 'thinking' || this.phase === 'transcribing') return;
		this.handsFree = true;
		this.#quietTurns = 0;
		if (this.typing && !this.micBlocked) this.typing = false;
		void this.listen();
	}

	/** Stop Vidhura mid-sentence and listen at once. */
	interrupt(): void {
		if (this.engine === 'live' && this.#link) {
			this.#link.send({ type: 'response.cancel' });
			this.#link.send({ type: 'output_audio_buffer.clear' });
			this.#speakingLive = false;
			this.phase = this.muted ? 'idle' : 'listening';
			return;
		}
		this.#sayToken++;
		this.#stopSound();
		this.spoken = 1;
		this.handsFree = true;
		void this.listen();
	}

	setMuted(muted: boolean): void {
		if (this.engine !== 'live' || !this.#link) return;
		this.unlockAudio();
		this.muted = muted;
		this.#hiddenMute = false;
		if (muted) this.#userClip?.stop(); // nothing is recorded while muted
		this.#link.setMuted(muted);
		this.#touch();
		if (muted && this.phase === 'listening') this.phase = 'idle';
		if (!muted && this.phase === 'idle') this.phase = 'listening';
	}

	/** The pause control. */
	togglePause(): void {
		if (this.engine === 'live') return this.setMuted(!this.muted);
		if (this.handsFree) this.pause();
		else this.resume();
	}

	pause(): void {
		this.handsFree = false;
		this.#sayToken++;
		this.#stopSound();
		this.#abortListening(false);
		this.spoken = 1;
		if (this.phase !== 'thinking' && this.phase !== 'transcribing') this.phase = 'idle';
	}

	resume(): void {
		this.unlockAudio();
		this.handsFree = true;
		this.#quietTurns = 0;
		this.rest = null;
		void this.listen();
	}

	/** Hang up live voice (to save credits); tapping the orb connects again. */
	end(reason: Rest = 'ended'): void {
		const link = this.#link;
		if (!link) return;
		this.#stopClips();
		this.#link = null;
		link.close();
		clearInterval(this.#quietTimer);
		this.#speakingLive = false;
		this.connecting = false;
		this.phase = 'idle';
		this.rest = reason;
	}

	openTyping(): void {
		this.typing = true;
		if (this.engine === 'standard') {
			this.#abortListening(false);
			if (this.phase === 'listening') this.phase = 'idle';
		}
	}

	closeTyping(): void {
		this.typing = false;
	}

	/** Something typed: the same as saying it. */
	submit(text: string): void {
		const said = text.trim();
		if (!said) return;
		this.unlockAudio();
		this.#touch();
		if (this.engine === 'live' && !this.#link && !this.connecting) {
			// The call was ended: connect again quietly, then send it (standard voice if that fails).
			void this.#goLive().then((ok) => {
				if (!this.#alive) return;
				if (ok) this.submit(said);
				else {
					this.engine = 'standard';
					void this.handle(said, i18n.lang);
				}
			});
			return;
		}
		if (this.engine === 'live' && this.#link) {
			this.#newTurn(said);
			if (this.#speakingLive) this.interrupt();
			this.#remember('user', said);
			if (this.#answerCamera(said) || this.#answerDrafts(said) || this.#answerUpi(said)) return;
			this.#link.send({ type: 'conversation.item.create', item: { type: 'message', role: 'user', content: [{ type: 'input_text', text: said }] } });
			this.#link.send({ type: 'response.create' });
			this.phase = 'thinking';
			return;
		}
		if (this.#busy || this.phase === 'transcribing') return;
		this.#abortListening(false);
		this.#sayToken++;
		this.#stopSound();
		this.#questionClip = null; // typed: no voice note
		void this.handle(said, i18n.lang);
	}

	retry(): void {
		const again = this.problem?.retry;
		if (!again || this.#busy) return;
		this.unlockAudio();
		void this.handle(again.text, again.lang);
	}

	#newTurn(heard: string): void {
		this.#turnNo++;
		this.heard = heard;
		this.line = '';
		this.lineCost = null;
		this.spoken = 1;
		this.problem = null;
		this.rest = null;
		this.navigate = null;
		this.#turnFocused = false;
	}

	#touch(): void {
		this.#lastActivity = Date.now();
	}

	// ---- Cards ----

	bring(id: string): void {
		const card = this.cards.find((c) => c.id === id);
		if (!card) return;
		card.at = Date.now();
		this.#front(id);
		this.#focusedAt = Date.now();
	}

	putAway(id: string): void {
		if (this.focusId === id) this.focusId = null;
	}

	/**
	 * Every few seconds: a card that has had its moment steps back; old earlier cards fade away, except the newest
	 * few, so what was found stays within reach after a quiet spell. Also keeps the visit fresh for a reload.
	 */
	tick(now = Date.now()): void {
		const focus = this.focus;
		if (focus && !isWaiting(focus) && now - this.#focusedAt > CARD_MOMENT_MS && (this.phase === 'idle' || this.phase === 'listening')) {
			this.focusId = null;
		}
		const newest = new Set([...this.cards].sort((a, b) => b.at - a.at).slice(0, 4).map((c) => c.id));
		const keep = this.cards.filter((c) => c.id === this.focusId || isWaiting(c) || newest.has(c.id) || now - c.at < EARLIER_MS);
		if (keep.length !== this.cards.length) this.cards = keep;
		if (this.#alive) this.#persist();
	}

	#show(fresh: FocusCard[]): void {
		if (!fresh.length) return;
		const now = Date.now();
		for (const card of fresh) {
			card.at = now;
			const isNew = !this.cards.some((c) => c.id === card.id);
			if (isNew) this.cards.push(card);
			// A card appearing (or figures shown again) goes into the history as a chip.
			if (isNew || card.kind === 'visual') this.#log({ role: 'assistant', text: '', card: { kind: card.kind === 'visual' ? card.type : card.kind, title: cardTitle(card) } });
		}
		const lead = fresh.find((c) => isWaiting(c)) ?? fresh[0];
		if (!this.#turnFocused || !this.focus || isWaiting(lead)) {
			this.#front(lead.id);
			this.#focusedAt = now;
			this.#turnFocused = true;
		}
		if (this.cards.length > KEEP_CARDS) {
			const drop = this.cards.filter((c) => c.id !== this.focusId && !isWaiting(c)).sort((a, b) => a.at - b.at);
			const extra = new Set(drop.slice(0, this.cards.length - KEEP_CARDS).map((c) => c.id));
			this.cards = this.cards.filter((c) => !extra.has(c.id));
		}
	}

	/** The card already showing this action, or the bill card for its order. */
	#cardFor(action: Action): FocusCard | null {
		const same = this.cards.find((c) => actionsIn(c).some((a) => a.id === action.id));
		if (same) return same;
		if (!BILL_KINDS.has(action.kind) || action.kind === 'hold_bill') return null;
		const order = orderOf(action);
		if (!order) return null;
		return this.cards.find((c) => c.kind === 'bill' && (actionsIn(c).some((a) => orderOf(a) === order) || billOf(c) === order)) ?? null;
	}

	/** A QR from the server goes on its bill's card (a new card if that bill isn't on screen); an older QR is cancelled. */
	#attachUpi(raw: unknown, out: FocusCard[], at: number): void {
		const up = obj(raw);
		if (!str(up.id) || !str(up.order)) return;
		const qr: UpiQr = {
			id: str(up.id),
			order: str(up.order),
			amount_paise: Number(up.amount_paise) || 0,
			status: str(up.status) || 'pending',
			qr: str(up.qr),
			expires_at: str(up.expires_at) || null,
			sandbox: !!up.sandbox,
			table: str(up.table),
			bank_reference: str(up.bank_reference),
			lines: list(up.lines)
		};
		const mine = (c: FocusCard): c is BillCard => c.kind === 'bill' && billOf(c) === qr.order;
		const card: BillCard = out.find(mine) ?? this.cards.find(mine) ?? { id: uid('bill'), at, kind: 'bill', hold: null, settle: null, send: null, place: qr.table || undefined, order: qr.order };
		const old = card.upi;
		if (old && old.id !== qr.id && old.status === 'pending') void this.#cancelQr(old.id);
		card.upi = qr;
		if (!out.includes(card)) out.push(card);
	}

	async #cancelQr(id: string): Promise<void> {
		try {
			await api.POST('/api/payments/upi/{id}/cancel/', { params: { path: { id } } });
		} catch {
			// it runs out by itself in a few minutes
		}
	}

	/** Cards for what Vidhura found or offered: updates a card already on screen, else makes a new one. */
	#cardsFrom(found: Found): FocusCard[] {
		const out: FocusCard[] = [];
		const at = Date.now();
		for (const raw of list(found.actions)) {
			const action = raw as unknown as Action;
			if (!action.id) continue;
			const existing = this.#cardFor(action);
			if (existing) {
				this.#setAction(existing, action);
				if (!out.includes(existing)) out.push(existing);
				continue;
			}
			if (!BILL_KINDS.has(action.kind)) {
				out.push({ id: action.id, at, kind: 'action', action });
				continue;
			}
			const card: BillCard = { id: uid('bill'), at, kind: 'bill', hold: null, settle: null, send: null };
			this.#setAction(card, action);
			out.push(card);
		}
		// A bill as it is now (made, changed, paid, dropped or read back): the card already showing it (its hold or pay
		// action just set above) is updated in place and leads; else a new one.
		const details = obj(found.billDetails);
		if (str(details.id)) {
			const card = this.#billCard(details, at, out);
			const at0 = out.indexOf(card);
			if (at0 >= 0) out.splice(at0, 1);
			out.unshift(card);
		}
		if (found.upi) this.#attachUpi(found.upi, out, at);
		const drafts = obj(found.drafts);
		const draftList = list(drafts.drafts) as unknown as Draft[];
		if (draftList.length) {
			out.push({ id: uid('drafts'), at, kind: 'drafts', drafts: draftList, review: str(drafts.review), status: 'pending', saved: 0, failed: 0 });
		}
		if (found.bill && list(obj(found.bill).lines).length) out.push({ id: uid('order'), at, kind: 'order', bill: found.bill as AiBill });
		const types = new Set<string>();
		for (const visual of found.visuals ?? []) {
			const v = obj(visual);
			const type = str(v.type);
			if (!type || types.has(type)) continue;
			types.add(type);
			// The same figures asked for again: the card already there shows the fresh ones (no second "Sales today").
			const same = this.cards.find((c) => c.kind === 'visual' && c.type === type);
			if (same?.kind === 'visual') {
				same.data = obj(v.data) as Data;
				same.asked = this.heard;
				out.push(same);
				continue;
			}
			out.push({ id: uid(type), at, kind: 'visual', type, data: obj(v.data) as Data, asked: this.heard });
		}
		return out;
	}

	/** The card for a bill's details: the one already showing that bill (its QR kept in step), else a new one. */
	#billCard(details: Data, at: number, fresh: FocusCard[] = []): BillCard {
		const order = str(details.id);
		const same = (c: FocusCard) => c.kind === 'bill' && billOf(c) === order;
		const card: BillCard =
			((fresh.find(same) ?? this.cards.find(same)) as BillCard | undefined) ??
			({ id: uid('bill'), at, kind: 'bill', hold: null, settle: null, send: null, order } satisfies BillCard);
		card.order = order;
		card.details = details;
		const place = str(details.customer_name) || str(details.resource_name);
		if (place && !card.place) card.place = place;
		// The QR on the card as the bill says it is now (withdrawn after a change, or closed when paid another way).
		const qr = card.upi;
		if (qr?.status === 'pending') {
			const now = list(details.upi).find((q) => str(q.id) === qr.id);
			const status = now ? str(now.status) : '';
			if ((status && status !== 'pending') || str(details.status) !== 'open') {
				qr.status = status && status !== 'pending' ? status : 'cancelled';
				qr.qr = '';
			}
		}
		return card;
	}

	/** The bill "it" means now: the bill card in front, else the latest bill card on the screen. */
	get currentBill(): string {
		const front = billOf(this.focus);
		if (front) return front;
		const last = this.cards.filter((c) => c.kind === 'bill' && billOf(c)).sort((a, b) => b.at - a.at)[0];
		return billOf(last);
	}

	/** "Go back": the card that was in front before this one comes back (nothing changes or closes). */
	goBack(): Data {
		const here = this.focusId;
		while (this.#trail.length) {
			const id = this.#trail.pop()!;
			const card = this.cards.find((c) => c.id === id);
			if (!card || id === here) continue;
			card.at = Date.now();
			this.focusId = id;
			this.#focusedAt = Date.now();
			return { status: 'shown', card: cardTitle(card), note: `The previous card (${cardTitle(card)}) is in front again. Say so in a few words.` };
		}
		return { status: 'nothing_before', note: 'There is no earlier card to go back to. Say so in a few words.' };
	}

	/** A card comes to the front: the one it replaces is remembered for "go back". */
	#front(id: string): void {
		if (this.focusId && this.focusId !== id) {
			this.#trail = [...this.#trail.filter((x) => x !== this.focusId), this.focusId].slice(-12);
		}
		this.focusId = id;
	}

	#setAction(card: FocusCard, action: Action): void {
		if (card.kind === 'action') {
			const was = card.action.status;
			card.action = action;
			// A task added or ticked off: the checklist card on screen shows it (read again).
			const op = str(obj(action.params).operation_id);
			if (was !== 'done' && action.status === 'done' && (action.kind === 'add_task' || op.startsWith('tasks_'))) void this.#refreshChecklists(card.id);
		}
		else if (card.kind === 'bill') {
			if (action.kind === 'hold_bill') card.hold = action;
			else if (action.kind === 'settle_bill') card.settle = action;
			else if (action.kind === 'send_bill') card.send = action;
			// "Take ₹280 by cash for Table 4": keep the place for the card's heading.
			const where = str(obj(action.params).table_name) || (action.kind === 'settle_bill' ? (action.summary.match(/ for (.+)$/)?.[1] ?? '') : '');
			if (where && !card.place) card.place = where;
			// Paid another way (cash, card) while its QR was up: the QR goes.
			if (action.kind === 'settle_bill' && action.status === 'done' && card.upi?.status === 'pending' && !str(obj(action.params).online_payment)) {
				void this.#cancelQr(card.upi.id);
				card.upi.status = 'cancelled';
				card.upi.qr = '';
			}
		}
	}

	/** The checklist card on screen, read again after a task changed; it comes back to the front if the task's card is
	 * still there (so the new task, or its tick, is seen). */
	async #refreshChecklists(from: string): Promise<void> {
		const shown = this.cards.find((c) => c.kind === 'visual' && c.type === 'floor_and_checklists');
		if (shown?.kind !== 'visual') return;
		try {
			const { data } = await api.POST('/api/ai/realtime/tool/', {
				body: { name: 'floor_and_checklists', arguments: '{}' },
				signal: AbortSignal.timeout(TOOL_TIMEOUT_MS)
			});
			const fresh = obj(obj(data).output);
			if (!this.#alive || !Object.keys(fresh).length || fresh.error) return;
			shown.data = fresh;
			if (this.focusId === from) setTimeout(() => this.focusId === from && this.bring(shown.id), 1800);
		} catch {
			// the card keeps what it showed
		}
	}

	// ---- Live voice ----

	#onLive(event: ServerEvent): void {
		if (!this.#alive) return;
		this.#lastEvent = Date.now();
		switch (event.type) {
			case 'input_audio_buffer.speech_started':
				// The person is talking (the server has already stopped Vidhura if it was speaking).
				this.#touch();
				this.#newTurn('');
				this.#speakingLive = false;
				this.#retriedFailed = false;
				this.phase = 'listening';
				this.#speechAt = Date.now();
				// Their words, recorded for History (never while muted: the microphone sends nothing then).
				this.#userClip?.stop();
				this.#userClip = this.muted ? null : Clip.start(this.#link?.micStream);
				break;
			case 'input_audio_buffer.speech_stopped':
				this.#touch();
				this.phase = 'thinking';
				if (this.#userClip) {
					this.#userClip.stop();
					this.#userDone = this.#userClip.done;
					this.#userClip = null;
				}
				break;
			case 'conversation.item.input_audio_transcription.delta':
				this.heard += str(event.delta);
				break;
			case 'conversation.item.input_audio_transcription.completed': {
				const words = str(event.transcript).trim();
				if (words) {
					this.heard = words;
					this.#remember('user', words, this.#userDone ?? undefined);
					this.#userDone = null;
					if (!this.#answerCamera(words) && !this.#answerDrafts(words) && !this.#answerUpi(words)) this.#replyIfMissed();
				}
				break;
			}
			case 'response.created':
				this.#touch();
				this.#replyAt = Date.now();
				this.#responseActive = true;
				this.#responseId = str(obj(event.response).id);
				if (this.phase !== 'speaking') this.phase = 'thinking';
				break;
			case 'response.output_audio_transcript.delta':
			case 'response.audio_transcript.delta': {
				this.#touch();
				const id = str(event.response_id);
				if (id !== this.#lineResponse) {
					this.#lineResponse = id;
					this.line = '';
				}
				this.line += str(event.delta);
				this.spoken = 1;
				this.phase = 'speaking';
				break;
			}
			case 'response.output_audio_transcript.done':
			case 'response.audio_transcript.done': {
				const words = str(event.transcript);
				if (words) {
					this.line = words;
					this.#remember('assistant', words, this.#voiceNoteFor(str(event.response_id)));
				}
				break;
			}
			case 'output_audio_buffer.started':
				this.#speakingLive = true;
				this.phase = 'speaking';
				this.#voiceStarted(str(event.response_id) || this.#responseId);
				break;
			case 'output_audio_buffer.stopped':
			case 'output_audio_buffer.cleared':
				this.#voiceClip?.stop();
				this.#voiceClip = null;
				this.#speakingLive = false;
				this.#touch();
				if (this.phase === 'speaking') this.phase = this.muted ? 'idle' : 'listening';
				break;
			case 'response.function_call_arguments.done':
				this.#liveTool(event);
				break;
			case 'response.done':
				void this.#liveDone(event);
				break;
			case 'error':
				this.#liveError(event);
				break;
		}
	}

	/**
	 * Words said while Vidhura was still talking (the day's hello) can end with no reply of their own: the voice
	 * service was busy and didn't start one. A moment after they are written down, if no reply has started since the
	 * person began talking, ask for it (after the reply under way, if any).
	 */
	#replyIfMissed(): void {
		const link = this.#link;
		const spoke = this.#speechAt;
		setTimeout(() => {
			if (!this.#alive || link !== this.#link || !link || this.#replyAt >= spoke || this.#speechAt !== spoke) return;
			if (this.#responseActive) this.#queuedCreate = true;
			else link.send({ type: 'response.create' });
		}, 1200);
	}

	/** Vidhura asked for a tool: run it on our server (cards go on screen), then hand the result back. */
	#liveTool(event: ServerEvent): void {
		this.#touch();
		const callId = str(event.call_id);
		const name = str(event.name);
		const responseId = str(event.response_id);
		if (!callId || !name) return;
		this.phase = 'thinking';
		// The result goes back on the call that asked for it (never to a newer call after a reconnect).
		const link = this.#link;
		const reply = (output: unknown) => {
			if (link && link === this.#link) link.send({ type: 'conversation.item.create', item: { type: 'function_call_output', call_id: callId, output: JSON.stringify(output) } });
		};
		if (this.#dropped.has(responseId)) {
			// A reply stopped because the screen already answered: its tools don't run.
			reply({ status: 'skipped', note: 'The screen already handled this answer.' });
			return;
		}
		if (name === 'open_screen') {
			// Asked on this screen first ("Open the Profit screen?"); the next reply asks it aloud.
			reply(this.#openScreenTool(str(event.arguments)));
			this.#toolJobs.set(responseId, [...(this.#toolJobs.get(responseId) ?? []), Promise.resolve()]);
			return;
		}
		if (name === 'confirm_action' || name === 'cancel_action') {
			let actionId = '';
			try {
				actionId = str(obj(JSON.parse(str(event.arguments) || '{}')).action_id);
			} catch {
				// not ours to answer
			}
			const open = this.#pendingOpen([actionId]);
			if (open && name === 'confirm_action') {
				// The spoken yes to opening a screen: Focus stops and the screen opens (nothing more to say).
				reply({ status: 'opening', note: 'Focus is closing to open the screen. Say nothing more.' });
				this.#openScreen(open, false);
				return;
			}
			if (open) {
				open.action.status = 'cancelled';
				reply({ status: 'cancelled', note: 'Say okay in a few words.' });
				this.#toolJobs.set(responseId, [...(this.#toolJobs.get(responseId) ?? []), Promise.resolve()]);
				return;
			}
		}
		if (name === 'answer_drafts' || name === 'mark_upi_paid_test' || name === 'cancel_upi_qr') {
			// Answered on this screen, the same way as the card's buttons.
			const answered = this.#act(() => (name === 'answer_drafts' ? this.#answerDraftsTool(str(event.arguments)) : this.#upiTool(name))).then(reply);
			this.#toolJobs.set(responseId, [...(this.#toolJobs.get(responseId) ?? []), answered]);
			return;
		}
		if (name === 'go_back' || name === 'camera') {
			// Moving between cards, and the camera: done on this screen; the result says what happened.
			const done = (name === 'go_back' ? Promise.resolve(this.goBack()) : this.#cameraTool(str(event.arguments))).then(reply);
			this.#toolJobs.set(responseId, [...(this.#toolJobs.get(responseId) ?? []), done]);
			return;
		}
		// A tool that changes something (a confirmed action, a QR) shows on the orb while it runs.
		const run = ACTING_TOOLS.has(name) ? <T>(work: () => Promise<T>) => this.#act(work) : <T>(work: () => Promise<T>) => work();
		// Recording something: the outlet this screen works in is the default when the person didn't name one.
		let args = str(event.arguments) || '{}';
		// "It", "the bill", "this invoice": the bill card in front (or the latest bill card) is the bill meant.
		const bill = BILL_AWARE_TOOLS.has(name) ? this.currentBill : '';
		// Reads too ("pending bills here"): with several outlets, "here" is the outlet this screen works in.
		const outlet = (name === 'prepare_operation' || name === 'read') && this.#location ? this.#location : '';
		if (outlet || bill) {
			try {
				args = JSON.stringify({
					...obj(JSON.parse(args)),
					...(outlet ? { _focus_outlet: outlet } : {}),
					...(bill ? { _focus_bill: bill } : {})
				});
			} catch {
				// sent as it came
			}
		}
		if (name === 'suggestions_next' && this.cards.some(isWaiting)) {
			// A yes or a payment is waiting on the screen: nothing unrelated is brought up (the server checks too).
			try {
				args = JSON.stringify({ ...obj(JSON.parse(args)), _focus_busy: true });
			} catch {
				// sent as it came
			}
		}
		const job = run(async () => {
			let output: unknown;
			try {
				const { data, error, response } = await this.#toolCall(name, args);
				if (!this.#alive) return;
				if (data) {
					const found = obj(data);
					output = found.output ?? {};
					this.#showFound(found);
					// A bill sent on WhatsApp: open the message (the card keeps a button in case the pop-up is blocked).
					for (const a of list(found.actions) as unknown as Action[]) {
						const wa = str(obj(a.params).wa_url);
						if (a.kind === 'send_bill' && a.status === 'done' && wa) openOutside(wa);
					}
				} else {
					output = {
						error: errorText(error) || `That didn't work (${response.status}).`,
						note: 'Say in one short sentence that this did not work just now, and offer to try again.'
					};
				}
			} catch (e) {
				const late = e instanceof DOMException && (e.name === 'TimeoutError' || e.name === 'AbortError');
				output = {
					error: late ? 'The server took too long to answer.' : "Couldn't reach the server.",
					note: 'Say in one short sentence that this did not work just now, and offer to try again.'
				};
			}
			reply(output);
		});
		const jobs = this.#toolJobs.get(responseId) ?? [];
		jobs.push(job);
		this.#toolJobs.set(responseId, jobs);
	}

	/**
	 * One tool call on our server. The server restarting (a deploy, or a hot reload while developing) answers with a
	 * 5xx or not at all for a few seconds: try again twice, a little later each time, before saying it didn't work.
	 * Safe to repeat: a yes is taken once (the second finds it already decided) and reads change nothing.
	 */
	async #toolCall(name: string, args: string) {
		for (let attempt = 0; ; attempt++) {
			try {
				const res = await api.POST('/api/ai/realtime/tool/', { body: { name, arguments: args }, signal: AbortSignal.timeout(TOOL_TIMEOUT_MS) });
				if (res.data || res.response.status < 500 || attempt >= 2 || !this.#alive) return res;
			} catch (e) {
				const late = e instanceof DOMException && (e.name === 'TimeoutError' || e.name === 'AbortError');
				if (late || attempt >= 2 || !this.#alive) throw e;
			}
			await new Promise((resolve) => setTimeout(resolve, 1500 * (attempt + 1)));
		}
	}

	/** A reply finished: meter it, and if it called tools, ask for the next reply once their results are in. */
	async #liveDone(event: ServerEvent): Promise<void> {
		this.#touch();
		const response = obj(event.response);
		const id = str(response.id);
		const usage = obj(response.usage);
		if (Object.keys(usage).length) {
			const turn = this.#turnNo;
			api
				.POST('/api/ai/realtime/usage/', { body: { usage, model: this.#link?.model ?? '' } })
				.then(({ data }) => {
					if (turn === this.#turnNo && this.#alive) this.lineCost = addCost(this.lineCost, costOf(data));
				})
				.catch(() => {});
		}
		const link = this.#link;
		// A note was added while this reply was under way: its reply comes now (or with the tools' results below).
		this.#responseActive = false;
		const queued = this.#queuedCreate;
		this.#queuedCreate = false;
		const sendQueued = () => {
			if (queued && link && link === this.#link) link.send({ type: 'response.create' });
		};
		if (this.#dropped.delete(id)) {
			// Stopped because the screen answered (drafts saved by a spoken yes): its own reply about that comes next.
			this.#toolJobs.delete(id);
			sendQueued();
			return;
		}
		const jobs = this.#toolJobs.get(id);
		if (jobs?.length) {
			this.#toolJobs.delete(id);
			await Promise.allSettled(jobs);
			if (link && link === this.#link) link.send({ type: 'response.create' });
			return;
		}
		if (str(response.status) === 'failed') {
			// The voice service couldn't finish the reply: ask once more, then say so and listen again.
			const details = obj(response.status_details);
			console.warn('Focus: live reply failed', str(obj(details.error).code) || str(details.reason));
			if (!this.#retriedFailed && link && link === this.#link) {
				this.#retriedFailed = true;
				link.send({ type: 'response.create' });
				return;
			}
			this.problem = { kind: 'other' };
		}
		if (queued) return sendQueued();
		if (!this.#speakingLive && (this.phase === 'thinking' || this.phase === 'speaking')) this.phase = this.muted ? 'idle' : 'listening';
	}

	#liveError(event: ServerEvent): void {
		const error = obj(event.error);
		const code = str(error.code);
		if (HARMLESS.has(code)) return;
		console.warn('Focus: live voice error', code, str(error.message));
		this.liveIssue = `${code}: ${str(error.message)}`;
		if (code === 'session_expired' || str(error.type) === 'server_error' || /expired|invalid_api_key|quota/.test(code)) this.#liveLost(code);
	}

	/** Live voice dropped: connect again quietly (a few tries, further apart), else carry on with the standard voice. */
	#liveLost(why: string): void {
		const link = this.#link;
		this.#stopClips();
		this.#link = null;
		link?.close();
		clearInterval(this.#quietTimer);
		this.#speakingLive = false;
		this.#toolJobs.clear();
		if (!this.#alive || this.engine !== 'live') return;
		console.warn('Focus: live voice dropped,', why);
		this.liveIssue = why;
		void this.#reconnect();
	}

	async #reconnect(): Promise<void> {
		if (this.#reconnecting) return;
		this.#reconnecting = true;
		this.connecting = true;
		this.phase = 'thinking';
		try {
			for (const wait of RECONNECT_WAITS) {
				await new Promise((resolve) => setTimeout(resolve, wait));
				if (!this.#alive || this.#link || this.engine !== 'live') return;
				if (await this.#goLive()) return;
				if (this.micBlocked || this.problem?.kind === 'no_credits') break;
				this.connecting = true;
				this.phase = 'thinking';
			}
		} finally {
			this.#reconnecting = false;
		}
		if (this.#alive && !this.#link && this.engine === 'live') this.#fallBack();
	}

	/** Live voice can't be had: the standard voice takes over, said once a visit. */
	#fallBack(): void {
		this.engine = 'standard';
		this.connecting = false;
		this.#speakingLive = false;
		this.rest = null;
		clearInterval(this.#feedTimer);
		this.#feedTimer = setInterval(() => this.#watch(), FEED_EVERY_MS);
		if (this.#switched) {
			this.phase = 'idle';
			void this.listen();
			return;
		}
		this.#switched = true;
		this.#save();
		const lang = speechLang(this.#lang);
		void this.#say(sayIn(lang, 'focus.say.switching'), lang, 'listen');
	}

	#checkQuiet(): void {
		if (this.engine !== 'live' || !this.#link) return;
		const now = Date.now();
		if (this.phase === 'thinking' && now - this.#lastEvent > STUCK_MS) {
			// Thinking, and nothing has come from the voice service for a long while: the reply was lost. Say so, listen.
			console.warn('Focus: no reply from live voice, listening again.');
			this.#toolJobs.clear();
			this.#responseActive = false;
			this.#queuedCreate = false;
			this.problem = { kind: 'other' };
			this.phase = this.muted ? 'idle' : 'listening';
			this.#touch();
			return;
		}
		if (this.#speakingLive || this.phase === 'speaking' || this.phase === 'thinking') return;
		if (now - this.#lastActivity > LIVE_QUIET_MS) this.end('quiet');
	}

	/**
	 * Live voice's answer_drafts tool: Vidhura heard the answer to "Shall I save them?" (when it wasn't a plain yes or
	 * no this screen could read itself). Saved or thrown away here, like the card's buttons; returns what happened.
	 */
	async #answerDraftsTool(args: string): Promise<unknown> {
		let answer: YesNo = 'yes';
		try {
			answer = str(obj(JSON.parse(args || '{}')).answer) === 'no' ? 'no' : 'yes';
		} catch {
			// no arguments: a yes is what the tool is called for
		}
		const card = this.#draftsWaiting() ?? [...this.cards].reverse().find((c) => c.kind === 'drafts' && c.status === 'pending') ?? null;
		if (!card || this.#busy) return { status: 'nothing_waiting', note: 'No drafts are waiting for an answer now; they may already be done. Say so briefly.' };
		this.#busy = true;
		try {
			const { lines } = await this.#apply(answer, [card.id], speechLang(this.#lang));
			const status = card.kind !== 'drafts' ? '' : answer === 'no' ? 'thrown_away' : card.status === 'saved' ? 'saved' : card.status === 'partial' ? 'partly_saved' : 'not_saved';
			const check = status === 'partly_saved' || status === 'not_saved';
			return { status, result: lines.join(' '), ...(check ? { note: 'Tell them to tap Review on the card to fix the rest, then save.' } : {}) };
		} finally {
			this.#busy = false;
		}
	}

	/** Live voice: the drafts on screen that a spoken (or typed) yes or no is for, if Vidhura asked about them. */
	#draftsWaiting(): FocusCard | null {
		const card = this.focus;
		return card?.kind === 'drafts' && card.status === 'pending' && !this.draftsNeedCheck ? card : null;
	}

	/**
	 * Live voice: drafts can't be saved by the voice model, so a plain yes or no to them is answered here, the same
	 * way as the card's Save and Throw away. Returns true when it was such an answer.
	 */
	#answerDrafts(words: string): boolean {
		if (this.engine !== 'live' || !this.#link || this.#busy) return false;
		const card = this.#draftsWaiting();
		const answer = card ? yesOrNo(words) : null;
		if (!card || !answer) return false;
		// Vidhura may already be answering the words themselves; stop that (and any tool it asked for), then say what happened.
		if (this.#responseId) this.#dropped.add(this.#responseId);
		this.#link.send({ type: 'response.cancel' });
		this.#link.send({ type: 'output_audio_buffer.clear' });
		this.#speakingLive = false;
		this.phase = 'thinking';
		void this.decide(answer, [card.id], words);
		return true;
	}

	/** On-screen Yes or No during live voice: tell Vidhura what happened, so it can say so. */
	#tellLive(note: string): void {
		const link = this.#link;
		if (!link) return;
		if (this.#speakingLive) {
			link.send({ type: 'response.cancel' });
			link.send({ type: 'output_audio_buffer.clear' });
		}
		this.#sayLive(note, 'user');
	}

	/** A note for live voice and a reply to it: now, or as soon as the reply under way has finished. */
	#sayLive(note: string, role: 'user' | 'system' = 'system'): void {
		const link = this.#link;
		if (!link) return;
		link.send({ type: 'conversation.item.create', item: { type: 'message', role, content: [{ type: 'input_text', text: note }] } });
		if (this.#responseActive) this.#queuedCreate = true;
		else link.send({ type: 'response.create' });
	}

	// ---- Opening a screen of the app (asked first; Focus stops when it opens) ----

	/** An open-a-screen card waiting for a yes, among these ids (or by its action id). */
	#pendingOpen(ids: string[]): ActionCard | null {
		for (const id of ids) {
			const card = this.cards.find((c) => c.id === id || (c.kind === 'action' && c.action.id === id));
			if (card?.kind === 'action' && str(card.action.kind) === 'open_screen' && card.action.status === 'pending') return card;
		}
		return null;
	}

	/** Live voice's open_screen: find the screen this person may open, then ask "Open the Profit screen?" on a card. */
	#openScreenTool(args: string): unknown {
		let said = '';
		try {
			said = str(obj(JSON.parse(args || '{}')).screen);
		} catch {
			// no screen named
		}
		const screen = findScreen(said);
		if (!screen) return { error: `There's no screen called "${said}" that this person can open.`, note: 'Say so in one short line.' };
		const action = {
			id: uid('open'),
			kind: 'open_screen',
			summary: t('focus.open.summary', { screen: screen.label }),
			status: 'pending',
			result: '',
			params: { href: screen.href, label: screen.label },
			created_at: new Date().toISOString(),
			decided_at: null
		} as unknown as Action;
		this.#turnFocused = false;
		this.#show([{ id: action.id, at: Date.now(), kind: 'action', action }]);
		return {
			status: 'waiting_for_confirmation',
			action_id: action.id,
			screen: screen.label,
			note: `Ask "Shall I open the ${screen.label} screen?" in one short sentence. On a clear yes call confirm_action with this action_id; on no, cancel_action. Opening it ends Focus.`
		};
	}

	/** Yes to opening a screen: Focus stops (the visit kept, history saved, the mic off), then the screen opens. */
	#openScreen(card: ActionCard, gesture: boolean): void {
		const p = obj(card.action.params);
		const href = str(p.href);
		if (card.action.status !== 'pending' || !isAppPath(href)) return;
		card.action.status = 'done';
		card.action.result = t('focus.open.opening', { screen: str(p.label) });
		this.stopForScreen();
		// A tap opens it in a new tab, and this one stays here, quiet. A spoken yes isn't a tap, so the browser may block
		// the new tab: then this tab goes there instead.
		if (gesture && openOutside(href)) return;
		if (!gesture && openOutside(href)) return;
		void goto(href);
	}

	/** Leaving Focus for another screen (opened from here, or History): history saved, the call ended, the mic off. */
	stopForScreen(): void {
		this.#save();
		void flushMessages();
		this.#stopSound();
		if (this.engine === 'live') this.end('ended');
		else {
			this.pause();
			this.rest = 'ended';
		}
	}

	// ---- The camera: a bill, receipt or invoice photo read into drafts ("scan this bill") ----

	/** The camera view hands over how to take its picture while it shows. */
	setGrab(grab: (() => Promise<Blob | null>) | null): void {
		this.#grab = grab;
	}

	/** Open the camera (the back one on a phone). Blocked or missing: the view offers choosing a photo instead. */
	async openCamera(): Promise<'ready' | 'blocked' | 'none'> {
		this.unlockAudio();
		if (this.cameraStream && this.camera?.status === 'ready') return 'ready';
		this.camera = { status: 'starting', error: '' };
		if (!navigator.mediaDevices?.getUserMedia) {
			this.camera = { status: 'blocked', error: t('focus.cam.none') };
			return 'none';
		}
		try {
			const stream = await navigator.mediaDevices.getUserMedia({
				video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
				audio: false
			});
			if (!this.camera || !this.#alive) {
				stream.getTracks().forEach((track) => track.stop());
				return 'none';
			}
			this.cameraStream = stream;
			this.camera = { status: 'ready', error: '' };
			return 'ready';
		} catch (e) {
			const blocked = e instanceof DOMException && (e.name === 'NotAllowedError' || e.name === 'SecurityError');
			if (this.camera) this.camera = { status: 'blocked', error: t(blocked ? 'focus.cam.blocked' : 'focus.cam.none') };
			return blocked ? 'blocked' : 'none';
		}
	}

	#stopCameraStream(): void {
		this.cameraStream?.getTracks().forEach((track) => track.stop());
		this.cameraStream = null;
	}

	closeCamera(): void {
		this.#stopCameraStream();
		this.camera = null;
	}

	/** Take the photo now (the button, "take it", or Vidhura's camera tool) and read it into drafts. */
	async takePhoto(): Promise<Data> {
		if (this.camera?.status !== 'ready' || !this.#grab) return { status: 'no_camera', note: 'The camera is not open. Open it first (camera with action open).' };
		const shot = await this.#grab();
		if (!shot) return { status: 'failed', error: "The photo couldn't be taken.", note: 'Say so in one short sentence and offer to try again.' };
		return this.readPhoto(shot, 'photo.jpg');
	}

	/**
	 * A photo (taken, or chosen from the device) read into drafts, the same way as adding by photo. Nothing is saved:
	 * the drafts card asks "Shall I save them?". `tell`: chosen or taken by a tap, so Vidhura is told what was found.
	 */
	async readPhoto(file: Blob, name: string, tell = false): Promise<Data> {
		this.#stopCameraStream();
		this.camera = { status: 'reading', error: '' };
		const form = new FormData();
		form.append('text', '');
		form.append('source', 'file');
		form.append('files', file, name);
		let out: Data;
		try {
			const { data, error, response } = await this.#act(() =>
				api.POST('/api/ai/entries/read/', { body: { text: '', source: 'file' }, bodySerializer: () => form, signal: AbortSignal.timeout(90_000) })
			);
			if (!this.#alive) return { status: 'gone' };
			if (!data) {
				const reason = errorText(error) || `That didn't work (${response.status}).`;
				this.camera = { status: 'failed', error: reason };
				out = { status: 'failed', error: reason, note: 'Say in one short sentence that the photo could not be read, and offer to try again.' };
			} else if (!data.length) {
				this.camera = { status: 'failed', error: t('focus.cam.nothing') };
				out = { status: 'nothing_found', note: 'Nothing to record was found in the photo. Say so and offer to try again.' };
			} else {
				const drafts = data.map((d) => ({ id: String(d.id), kind: d.kind, title: d.title }));
				this.closeCamera();
				this.#turnFocused = false;
				this.#show([{ id: uid('drafts'), at: Date.now(), kind: 'drafts', drafts, review: `/app/add?batch=${data[0].batch}`, status: 'pending', saved: 0, failed: 0 }]);
				out = {
					status: 'drafts_ready',
					drafts: drafts.map((d) => d.title),
					note: "Nothing is saved yet. The drafts are on the screen: say what was found in a few words and ask 'Shall I save them?'. When they answer, call answer_drafts."
				};
			}
		} catch {
			this.camera = { status: 'failed', error: t('focus.err.network') };
			out = { status: 'failed', error: "Couldn't reach the server.", note: 'Say so in one short sentence and offer to try again.' };
		}
		if (tell) this.#tellPhoto(out, '');
		return out;
	}

	/** Tell live voice what the photo gave (taken by a tap or by "take it" heard here, so no tool result says it). */
	#tellPhoto(out: Data, said: string): void {
		if (!this.#alive || !(this.engine === 'live' && this.#link)) return;
		const how = said ? `I said "${clip(said, 60)}" and the photo` : 'The photo';
		const found = Array.isArray(out.drafts) ? (out.drafts as unknown[]).map(String).join('; ') : '';
		if (out.status === 'drafts_ready') this.#sayLive(`Event: ${how} was read into drafts: ${found}. ${str(out.note)}`);
		else this.#sayLive(`Event: ${how} wasn't read (${str(out.error) || str(out.status)}). ${str(out.note) || 'Say so in one short sentence.'}`);
	}

	/** The camera's own Take button: taken and read here, and Vidhura is told what was found. */
	async snap(): Promise<void> {
		this.unlockAudio();
		this.#touch();
		const out = await this.takePhoto();
		this.#tellPhoto(out, '');
	}

	/** Vidhura's camera tool: open, take or close, on this screen. */
	async #cameraTool(args: string): Promise<Data> {
		let action = 'open';
		try {
			action = str(obj(JSON.parse(args || '{}')).action) || 'open';
		} catch {
			// open is what it is called for
		}
		if (action === 'close') {
			this.closeCamera();
			return { status: 'closed' };
		}
		if (action === 'take') {
			// "Take it" was already heard and taken on this screen: the photo is being read (or was just read).
			if (this.camera?.status === 'reading') return { status: 'reading', note: 'The photo is being read already; the screen tells you what it found. Say nothing more now.' };
			if (!this.camera && this.cards.some((c) => c.kind === 'drafts' && c.status === 'pending' && Date.now() - c.at < 30_000)) {
				return { status: 'already_taken', note: "The photo was taken and its drafts are on the screen. Ask 'Shall I save them?' if you haven't." };
			}
			return this.takePhoto();
		}
		const opened = await within(this.openCamera(), 8000, 'starting' as const);
		if (opened === 'ready') return { status: 'camera_open', note: "The camera is open on the screen. Say 'Hold it up to the camera and say take it' in one short sentence." };
		if (opened === 'starting') return { status: 'camera_starting', note: 'The browser is asking to use the camera. Say: allow the camera on the screen, then hold the bill up and say take it.' };
		return {
			status: 'camera_blocked',
			note: 'The camera is blocked or missing in this browser. Say so plainly in one short sentence, and that they can tap Choose a photo on the screen instead.'
		};
	}

	/** "Take it" said while the camera is up: taken here at once (Vidhura says what was found when it is read). */
	#answerCamera(words: string): boolean {
		if (this.camera?.status !== 'ready' || !TAKE_WORDS.test(normalise(words))) return false;
		if (this.engine === 'live' && this.#link) {
			if (this.#responseId) this.#dropped.add(this.#responseId);
			this.#link.send({ type: 'response.cancel' });
			this.#link.send({ type: 'output_audio_buffer.clear' });
			this.#speakingLive = false;
			this.phase = 'thinking';
		}
		void this.takePhoto().then((out) => this.#tellPhoto(out, words));
		return true;
	}

	// ---- Billing by voice: the UPI QR on a bill card ----

	/** The bill in front whose QR is waiting to be paid, if any (the hint and spoken answers are about it). */
	get upiWaiting(): BillCard | null {
		const card = this.focus;
		return qrWaiting(card) ? card : null;
	}

	/** Every few seconds: has a waiting QR been paid (or run out)? Not while the tab is hidden. */
	async #checkUpi(): Promise<void> {
		if (!this.#alive || document.hidden) return;
		for (const card of this.cards) {
			if (!qrWaiting(card) || !card.upi) continue;
			const id = card.upi.id;
			if (this.#upiBusy.has(id)) continue;
			this.#upiBusy.add(id);
			try {
				const { data } = await api.GET('/api/payments/upi/{id}/', { params: { path: { id } }, signal: AbortSignal.timeout(10_000) });
				if (data) await this.#upiNow(card.id, id, data.status, data.bank_reference);
			} catch {
				// the next check tries again
			} finally {
				this.#upiBusy.delete(id);
			}
		}
	}

	/** What the gateway says about a QR now. Paid: close the bill. Ran out, failed, cancelled: say so. */
	async #upiNow(cardId: string, qrId: string, status: string, ref = '', quiet = false): Promise<{ status: string; bill?: string; error?: string }> {
		const card = this.cards.find((c) => c.id === cardId);
		if (card?.kind !== 'bill' || card.upi?.id !== qrId || card.upi.status !== 'pending') return { status: card?.kind === 'bill' ? str(card.upi?.status) : '' };
		const qr = card.upi;
		if (status === 'paid') {
			// Marked before anything is awaited, so two checks that both see it paid close the bill once.
			qr.status = 'paid';
			qr.qr = '';
			if (ref) qr.bank_reference = ref;
			return this.#settleUpi(cardId, quiet);
		}
		if (status === 'expired' || status === 'failed' || status === 'cancelled') {
			qr.status = status;
			qr.qr = '';
			if (!quiet) this.#upiEnded(cardId, status);
		}
		return { status };
	}

	/** The QR was paid: close its bill as paid by UPI, linked to that payment (as the Sell screen does), then say so. */
	async #settleUpi(cardId: string, quiet: boolean): Promise<{ status: string; bill?: string; error?: string }> {
		const card = this.cards.find((c) => c.id === cardId);
		if (card?.kind !== 'bill' || !card.upi) return { status: 'paid' };
		const qr = card.upi;
		const state = this.#cardStateFor(cardId);
		const lang = speechLang(this.#lang);
		let bill = '';
		let error = '';
		for (let attempt = 0; attempt < 2; attempt++) {
			try {
				const { data, error: failed, response } = await this.#act(() =>
					api.POST('/api/ai/realtime/tool/', {
						body: { name: 'settle_upi', arguments: JSON.stringify({ payment: qr.id, order: qr.order }) },
						signal: AbortSignal.timeout(TOOL_TIMEOUT_MS)
					})
				);
				if (!this.#alive) return { status: 'paid' };
				if (!data) {
					error = errorText(failed) || `That didn't work (${response.status}).`;
					break;
				}
				const found = obj(data);
				const output = obj(found.output);
				// The final paid bill on its card (number, lines, taxes, payment, the link to view or print).
				this.#showFound({ actions: found.actions, bill_details: found.bill_details, output: found.output });
				error = str(output.error);
				bill = str(output.bill_number);
				break;
			} catch {
				error = sayIn(lang, 'focus.err.network'); // tried once more, then left for the Sell screen
			}
		}
		if (error) {
			state.error = error;
			if (!quiet) {
				this.#announce(
					sayIn(lang, 'focus.say.upi_close_failed'),
					`Event: a UPI payment of ${inrPaise(qr.amount_paise)} came in, but the bill couldn't be closed (${error}). Say so in one short sentence: it can be closed on the Sell screen.`
				);
			}
			return { status: 'paid', error };
		}
		if (!quiet) this.#announcePaid(cardId, bill);
		return { status: 'paid', bill };
	}

	/** Say something about a payment: aloud on the standard voice; on live voice, a note Vidhura then puts in words. */
	#announce(line: string, liveNote: string): void {
		if (this.engine === 'live' && this.#link) {
			this.#sayLive(liveNote);
			return;
		}
		this.#remember('assistant', line);
		void this.#say(line, speechLang(this.#lang), 'listen');
	}

	/** Paid: the counter's soundbox line ("280 rupees received") unless Vidhura is talking, then Vidhura says it. */
	#announcePaid(cardId: string, bill: string): void {
		const card = this.cards.find((c) => c.id === cardId);
		if (card?.kind !== 'bill' || !card.upi) return;
		const lang = speechLang(this.#lang);
		const paise = card.upi.amount_paise;
		const amount = inrPaise(paise);
		const where = card.upi.table || card.place || '';
		const line = sayIn(lang, 'focus.say.upi_paid', { amount });
		const who = card.details ? str(card.details.customer_name) : '';
		const end = card.details ? str(card.details.customer_phone_end) : '';
		const note =
			`Event: a UPI payment of ${amount} was received${where ? ` for ${where}` : ''}${bill ? `, bill ${bill}` : ''}; the bill is now closed as paid by UPI and the final bill is on the screen. ` +
			`Say "Payment of ${amount} received" and the bill number in one short sentence, then ask: "Shall I send the paid bill${who ? ` to ${who}` : ''} on WhatsApp or email?"${end ? ` (number ending ${end})` : ''}. ` +
			'If a workflow job is under way, call workflow_update (no slots) first and follow its next.';
		const live = this.engine === 'live' && !!this.#link;
		if (live ? this.#speakingLive || this.phase === 'speaking' : this.#saying) return this.#announce(line, note);
		let done = false;
		const then = () => {
			if (done) return;
			done = true;
			if (live) this.#link?.setMuted(this.muted); // listening again: the soundbox wasn't the person talking
			if (this.#alive) this.#announce(line, note);
		};
		if (live) this.#link?.setMuted(true);
		else this.#abortListening(false);
		setTimeout(then, 6000);
		void speakServer(sayIn(lang, 'focus.say.upi_received', { amount: String(Math.round(paise / 100)) }), lang, then, undefined, this.#ctx).then((ok) => {
			if (!ok) then();
		});
	}

	/** A QR that ran out, failed or was cancelled: say so and offer another way. */
	#upiEnded(cardId: string, status: string): void {
		const card = this.cards.find((c) => c.id === cardId);
		if (card?.kind !== 'bill' || !card.upi) return;
		const lang = speechLang(this.#lang);
		const amount = inrPaise(card.upi.amount_paise);
		const key = status === 'cancelled' ? 'focus.say.upi_cancelled' : status === 'failed' ? 'focus.say.upi_failed' : 'focus.say.upi_expired';
		const what = status === 'cancelled' ? 'was cancelled' : status === 'failed' ? "wasn't paid (the payment failed)" : 'ran out before it was paid';
		const offer = status === 'cancelled' ? 'cash or card' : 'a new QR (collect_upi), or cash or card';
		this.#announce(sayIn(lang, key), `Event: the UPI QR for ${amount} ${what}. Say so in one short sentence and offer ${offer}.`);
	}

	/**
	 * The QR card's buttons, a spoken "customer paid" (a test QR only) or "cancel", and Vidhura's own tools for them.
	 * `quiet`: Vidhura asked (its tool's result says what happened), so nothing is announced here.
	 */
	async upiAction(cardId: string, what: 'test_paid' | 'cancel', said = '', quiet = false): Promise<{ status: string; bill?: string; error?: string }> {
		const card = this.cards.find((c) => c.id === cardId);
		if (card?.kind !== 'bill' || !card.upi || card.upi.status !== 'pending') return { status: 'nothing_waiting', error: 'No UPI QR is waiting.' };
		this.unlockAudio();
		this.#touch();
		const qr = card.upi;
		const state = this.#cardStateFor(cardId);
		const lang = speechLang(this.#lang);
		const live = this.engine === 'live' && !!this.#link;
		if (said) this.heard = said;
		if (!live && !quiet) {
			this.#abortListening(false);
			this.#sayToken++;
			this.#stopSound();
			this.phase = 'thinking';
		}
		state.error = '';
		if (what === 'cancel') {
			state.busy = 'no';
			await this.#act(() => this.#cancelQr(qr.id));
			state.busy = null;
			return this.#upiNow(cardId, qr.id, 'cancelled', '', quiet);
		}
		if (!qr.sandbox) return { status: 'pending', error: 'This is a real QR: it confirms itself when the customer pays.' };
		state.busy = 'yes';
		try {
			const { data, error } = await this.#act(() => api.POST('/api/payments/upi/{id}/simulate/', { params: { path: { id: qr.id } } }));
			state.busy = null;
			if (data) {
				const result = await this.#upiNow(cardId, qr.id, data.status, data.bank_reference, quiet);
				// Not through yet: the regular check closes the bill (and says so) when it is.
				if (result.status === 'pending' && !live && !quiet) void this.listen();
				return result;
			}
			state.error = errorText(error) || sayIn(lang, 'focus.say.failed_plain');
		} catch {
			state.busy = null;
			state.error = sayIn(lang, 'focus.err.network');
		}
		if (!quiet) this.#announce(state.error, `Event: marking the test QR paid didn't work (${state.error}). Say so in one short sentence.`);
		return { status: 'pending', error: state.error };
	}

	/** Said while a QR is up: "customer paid" (a test QR only) or "cancel" is done here, like the card's buttons. */
	#answerUpi(words: string): boolean {
		const card = this.upiWaiting;
		if (!card?.upi || this.#busy) return false;
		const said = normalise(words);
		const paid = card.upi.sandbox && PAID_WORDS.test(said);
		const cancel = !paid && (/\bcancel\b|रद्द|ರದ್ದು|రద్దు/.test(said) || yesOrNo(words) === 'no');
		if (!paid && !cancel) return false;
		if (this.engine === 'live' && this.#link) {
			// Vidhura may already be answering the words; stop that (and its tools), the screen answers instead.
			if (this.#responseId) this.#dropped.add(this.#responseId);
			this.#link.send({ type: 'response.cancel' });
			this.#link.send({ type: 'output_audio_buffer.clear' });
			this.#speakingLive = false;
			this.phase = 'thinking';
		}
		void this.upiAction(card.id, paid ? 'test_paid' : 'cancel', words);
		return true;
	}

	/** Live voice's mark_upi_paid_test and cancel_upi_qr: done on this screen; the result tells Vidhura what happened. */
	async #upiTool(name: string): Promise<unknown> {
		const card = this.upiWaiting ?? [...this.cards].reverse().find(qrWaiting) ?? null;
		if (!card) return { error: 'No UPI QR is waiting on the screen.' };
		const result = await this.upiAction(card.id, name === 'cancel_upi_qr' ? 'cancel' : 'test_paid', '', true);
		if (result.error) return { error: result.error };
		if (result.status === 'paid') {
			const who = card.details ? str(card.details.customer_name) : '';
			const end = card.details ? str(card.details.customer_phone_end) : '';
			return {
				status: 'paid_and_closed',
				bill_number: result.bill ?? '',
				note:
					'The bill is closed as paid by UPI and the final bill is on the screen. Say the payment was received and the bill number, then ask: ' +
					`"Shall I send the paid bill${who ? ` to ${who}` : ''} on WhatsApp or email?"${end ? ` (number ending ${end})` : ''}. ` +
					'If a workflow job is under way, call workflow_update (no slots) first and follow its next.'
			};
		}
		if (result.status === 'cancelled') return { status: 'cancelled', note: 'Say the QR is cancelled and offer cash or card.' };
		return { status: result.status, note: 'The screen is still waiting for the payment and will tell you when it comes.' };
	}

	/** Standard voice's answer "UPI" for an open bill: its QR goes up. Live voice calls collect_upi itself. */
	async #collectUpi(cardId: string): Promise<string> {
		const card = this.cards.find((c) => c.id === cardId);
		const lang = speechLang(this.#lang);
		if (card?.kind !== 'bill' || card.upi?.status === 'pending') return '';
		const order = billOf(card);
		if (!order) return '';
		try {
			const { data } = await api.POST('/api/ai/realtime/tool/', {
				body: { name: 'collect_upi', arguments: JSON.stringify({ order }) },
				signal: AbortSignal.timeout(TOOL_TIMEOUT_MS)
			});
			const found = obj(data);
			if (found.upi) {
				this.#show(this.#cardsFrom({ upi: found.upi }));
				return sayIn(lang, 'focus.say.qr_ready', { amount: inrPaise(Number(obj(found.upi).amount_paise) || 0) });
			}
		} catch {
			// said below
		}
		return sayIn(lang, 'focus.say.qr_failed');
	}

	// ---- Standard voice: listening ----

	async listen(): Promise<void> {
		if (!this.#alive) return;
		if (!canRecord()) {
			this.problem = { kind: 'no_mic' };
			this.typing = true;
			this.phase = 'idle';
			return;
		}
		this.#sayToken++;
		this.#stopSound();
		this.problem = null;
		this.rest = null;
		this.phase = 'listening';
		const token = ++this.#listenToken;
		const rec = await record({
			onLevel: (l) => (this.#mic = l),
			onError: (kind) => {
				if (token !== this.#listenToken) return;
				this.#recording = null;
				if (kind === 'blocked') {
					this.micBlocked = true;
					this.typing = true;
					this.problem = { kind: 'mic_blocked' };
					this.phase = 'idle';
				} else if (kind === 'no_speech') this.#quietTurn();
				else {
					this.problem = { kind: 'voice' };
					this.phase = 'idle';
				}
			},
			onDone: (clip, seconds) => {
				if (token !== this.#listenToken) return;
				this.#recording = null;
				this.#quietTurns = 0;
				this.#questionClip = { blob: clip, seconds: Math.round(seconds * 10) / 10 }; // its voice note in History
				void this.#hear(clip, seconds, token);
			}
		});
		if (token !== this.#listenToken || !this.#alive) {
			rec?.abort();
			return;
		}
		this.#recording = rec;
	}

	/** Nothing was said: listen once more, then rest until tapped. */
	#quietTurn(): void {
		this.#quietTurns++;
		if (this.#quietTurns >= QUIET_TURNS || !this.handsFree) {
			this.#quietTurns = 0;
			this.rest = 'quiet';
			this.phase = 'idle';
			return;
		}
		void this.listen();
	}

	#abortListening(toIdle: boolean): void {
		this.#listenToken++;
		const rec = this.#recording;
		this.#recording = null;
		rec?.abort();
		this.#mic = 0;
		if (toIdle) this.phase = 'idle';
	}

	async #hear(clip: Blob, seconds: number, token: number): Promise<void> {
		this.phase = 'transcribing';
		// A transcription that never comes back must not leave the orb thinking.
		const late: Awaited<ReturnType<typeof transcribe>> = { code: 'error', detail: '' };
		const result = await within(transcribe(clip, seconds), TRANSCRIBE_TIMEOUT_MS, late);
		if (token !== this.#listenToken || !this.#alive) return;
		if ('text' in result) {
			if (!result.text.trim()) return this.#quietTurn();
			return this.handle(result.text.trim(), result.language ?? i18n.lang);
		}
		this.phase = 'idle';
		this.typing = result.code !== 'error';
		this.problem = { kind: result.code === 'no_credits' ? 'voice_credits' : result.code === 'voice_unavailable' ? 'voice_down' : 'voice' };
	}

	// ---- Standard voice: understanding ----

	/** What the person said (or typed), in the language they used. */
	async handle(text: string, lang: string): Promise<void> {
		if (this.#busy) return;
		this.#lang = lang;
		this.#newTurn(text);
		if (this.#answerUpi(text)) {
			this.#remember('user', text, this.#takeQuestionClip());
			return;
		}
		if (this.#answerPay(text)) return; // "UPI" after "How would you like to receive it?"
		const waiting = this.#awaiting.filter((id) => isPending(this.cards.find((c) => c.id === id)));
		if (waiting.length) {
			const answer = yesOrNo(text);
			if (answer) return this.decide(answer, waiting, text);
		}
		return this.#ask(text, lang, waiting);
	}

	async #ask(text: string, lang: string, waiting: string[]): Promise<void> {
		if (this.#busy) return;
		this.#busy = true;
		const token = ++this.#askToken;
		this.phase = 'thinking';
		this.slow = false;
		clearTimeout(this.#slowTimer);
		this.#slowTimer = setTimeout(() => (this.slow = true), 2800);
		const language = (REPLY_LANGUAGES.has(lang) ? lang : i18n.lang) as ReplyLanguage;
		const recent = this.#recentTurns();
		let data: components['schemas']['AskOut'] | undefined;
		let problem: AiProblem | null = null;
		try {
			const res = await api.POST('/api/ai/ask/', {
				body: { message: text, history: recent, language, spoken: true, screen: 'focus' },
				signal: AbortSignal.timeout(ASK_TIMEOUT_MS)
			});
			data = res.data;
			if (!data) problem = aiProblem(res.response, res.error);
		} catch {
			problem = 'network';
		}
		clearTimeout(this.#slowTimer);
		this.slow = false;
		this.#busy = false;
		if (token !== this.#askToken || !this.#alive) return;
		if (!data) {
			this.problem = { kind: problem ?? 'other', retry: { text, lang } };
			const key = problem === 'no_credits' ? 'focus.err.no_credits' : problem === 'unavailable' ? 'focus.err.unavailable' : problem === 'network' ? 'focus.err.network' : 'focus.err.other';
			return this.#say(sayIn(lang, key), speechLang(lang), 'idle');
		}
		const reply = plain(data.reply);
		this.#remember('user', text, this.#takeQuestionClip());
		this.#remember('assistant', reply);
		const fresh = this.#cardsFrom({ actions: data.actions, drafts: data.drafts, bill: data.bill, visuals: data.visuals });
		const offers = fresh.filter((c) => isPending(c)).map((c) => c.id);
		// A new offer replaces the one waiting for a yes ("no, make it two coffees"): cancel the old one quietly.
		if (offers.length && waiting.length) void this.#cancelQuietly(waiting.filter((id) => !offers.includes(id)));
		// Only the latest answer's offer takes a spoken yes or no; an older one keeps its buttons on its card.
		this.#awaiting = offers;
		this.#show(fresh);
		this.navigate = isAppPath(data.navigate) ? data.navigate : null;
		return this.#say(reply, language, 'listen', costOf(data));
	}

	/** The last few turns for the standard voice's brain: starting with the person, one turn per speaker. */
	#recentTurns(): Turn[] {
		const turns: Turn[] = [];
		for (const t of $state.snapshot(this.#history).slice(-HISTORY_TURNS - 2)) {
			const last = turns[turns.length - 1];
			if (last?.role === t.role) last.text = `${last.text} ${t.text}`;
			else turns.push({ ...t });
		}
		while (turns[0]?.role === 'assistant') turns.shift();
		return turns.slice(-HISTORY_TURNS);
	}

	async #cancelQuietly(ids: string[]): Promise<void> {
		for (const id of ids) {
			const card = this.cards.find((c) => c.id === id);
			if (!card || card.kind === 'drafts') continue; // drafts stay to review; nothing is saved without a yes
			const action = pendingAction(card);
			if (!action) continue;
			try {
				const { data } = await api.POST('/api/ai/actions/{id}/cancel/', { params: { path: { id: action.id } } });
				if (data) this.#setAction(card, data);
			} catch {
				// left pending on the server; it can't happen without a confirm
			}
		}
	}

	// ---- Yes and no ----

	/** A yes or no, spoken or tapped, for the cards waiting for it. Vidhura says what happened. */
	async decide(answer: YesNo, ids?: string[], said = ''): Promise<void> {
		// Opening a screen is answered here at once (a tapped Yes may open a new tab only while it is still the tap).
		const open = this.#pendingOpen(ids ?? this.#awaiting);
		if (open) {
			if (answer === 'yes') return this.#openScreen(open, !said);
			open.action.status = 'cancelled';
			if (this.engine === 'live' && this.#link) this.#tellLive(`${said ? `I said "${clip(said, 60)}"` : 'I tapped No'}: don't open the screen. Say okay in a few words.`);
			else void this.#say(sayIn(speechLang(this.#lang), 'focus.say.cancelled'), speechLang(this.#lang), 'listen');
			return;
		}
		if (this.#busy) return;
		this.#busy = true;
		this.unlockAudio();
		this.#touch();
		const live = this.engine === 'live' && !!this.#link;
		const targets = ids ?? this.#awaiting;
		const lang = speechLang(this.#lang);
		if (!live) {
			this.#abortListening(false);
			this.#sayToken++;
			this.#stopSound();
			this.heard = said || sayIn(lang, answer === 'yes' ? 'focus.yes' : 'focus.no');
			this.problem = null;
			this.phase = 'thinking';
		}
		const { lines, summaries } = await this.#act(() => this.#apply(answer, targets, lang));
		this.#busy = false;
		if (!this.#alive) return;
		if (live) {
			const what = summaries.filter(Boolean).join('; ');
			const outcome = lines.filter(Boolean).join(' ') || (answer === 'yes' ? 'Done.' : 'Cancelled.');
			const how = said ? `I said "${clip(said, 80)}"` : `I tapped ${answer === 'yes' ? 'Yes' : 'No'} on the screen`;
			// The same next step as a spoken yes: ask how they'd like to pay (no QR yet), or offer to send the paid bill.
			const next = this.#serverNext.splice(0).join(' ');
			this.#tellLive(
				`${how}${what ? ` to: ${what}` : ''}. The screen has already handled it: ${outcome} ` +
					"Don't call confirm_action, cancel_action or any other tool for it. Say what happened in a few words, in the language we are speaking" +
					(next ? `, then do this: ${next}` : '.')
			);
			return;
		}
		this.#serverNext = [];
		const reply = lines.filter(Boolean).join(' ') || sayIn(lang, 'focus.say.done');
		this.#remember('user', this.heard, this.#takeQuestionClip());
		this.#remember('assistant', reply);
		return this.#say(reply, lang, 'listen');
	}

	/** Carry out a yes or no on these cards, the same way as their buttons. Returns what to say, and what it was for. */
	async #apply(answer: YesNo, targets: string[], lang: string): Promise<{ lines: string[]; summaries: string[] }> {
		const lines: string[] = [];
		const summaries: string[] = [];
		for (const id of targets) {
			const card = this.cards.find((c) => c.id === id);
			if (!card) continue;
			const state = this.#cardStateFor(id);
			state.busy = answer;
			state.error = '';
			summaries.push(card.kind === 'drafts' ? card.drafts.map((d) => d.title).join(', ') : (pendingAction(card)?.summary ?? ''));
			// A bill just saved: the server's next step is the payment question (no QR until they choose UPI).
			lines.push(card.kind === 'drafts' ? await this.#decideDrafts(card, answer, lang) : await this.#decideAction(card, answer, lang));
			state.busy = null;
			if (card.id !== this.focusId) this.bring(card.id);
		}
		this.#awaiting = this.#awaiting.filter((id) => !targets.includes(id));
		return { lines, summaries };
	}

	async #decideAction(card: FocusCard, answer: YesNo, lang: string): Promise<string> {
		const action = pendingAction(card);
		if (!action) return '';
		const state = this.#cardStateFor(card.id);
		try {
			if (answer === 'yes') return await this.#confirmOnServer(card, action, lang);
			const path = { params: { path: { id: action.id } } };
			const { data, error } = await api.POST('/api/ai/actions/{id}/cancel/', path);
			if (!data) {
				state.error = errorText(error);
				return state.error ? sayIn(lang, 'focus.say.failed', { reason: state.error }) : sayIn(lang, 'focus.say.failed_plain');
			}
			this.#setAction(card, data);
			return this.#outcome(data, lang);
		} catch {
			state.error = sayIn(lang, 'focus.err.network');
			return state.error;
		}
	}

	/**
	 * A tapped or standard-voice yes, carried out the same way as live voice's own (confirm_action on the server): the
	 * bill card shows the bill as it is now, and what comes next is the same question (how to pay, the offer to send).
	 */
	async #confirmOnServer(card: FocusCard, action: Action, lang: string): Promise<string> {
		const state = this.#cardStateFor(card.id);
		const bill = this.currentBill;
		const { data, error } = await this.#toolCall('confirm_action', JSON.stringify({ action_id: action.id, ...(bill ? { _focus_bill: bill } : {}) }));
		if (!data) {
			state.error = errorText(error);
			return state.error ? sayIn(lang, 'focus.say.failed', { reason: state.error }) : sayIn(lang, 'focus.say.failed_plain');
		}
		const found = obj(data);
		const output = obj(found.output);
		const done = (list(found.actions) as unknown as Action[]).find((a) => a.id === action.id) ?? null;
		if (done) this.#setAction(card, done);
		this.#showFound(found);
		// Live voice puts the next step in its own words; the standard voice says it below.
		const next = [str(output.error), str(output.delivery), str(output.bill_linked), str(output.upi_qr), str(output.next)].filter(Boolean).join(' ');
		if (next) this.#serverNext.push(next);
		if (!done || done.status === 'failed') {
			state.error = str(output.error) || str(done?.result);
			return state.error ? sayIn(lang, 'focus.say.failed', { reason: state.error }) : sayIn(lang, 'focus.say.failed_plain');
		}
		const lines = [this.#outcome(done, lang)];
		const facts = obj(output.bill);
		const methods = Array.isArray(output.payment_methods) ? output.payment_methods.map((m) => String(m)) : [];
		if (methods.length && str(facts.id)) {
			// Saved as an open bill: how would they like to pay? ("UPI" puts its QR up here.)
			this.#payChoice = str(facts.id);
			const names = methods.map((m) => sayIn(lang, `focus.method.${m}`)).join(', ');
			lines.push(sayIn(lang, 'focus.say.ask_pay', { total: inrPaise(Math.round(Number(facts.total_rupees) * 100) || 0), methods: names }));
		} else if (str(facts.status) === 'paid' && str(output.next)) {
			lines.push(sayIn(lang, 'focus.say.offer_send'));
		}
		return lines.filter(Boolean).join(' ');
	}

	/** A job's progress from the server (workflow results): the strip above the card shows it; a finished job stays a
	 * little while, ticked, then goes. Its reminder is kept until another job starts. */
	#placeJob(data: Data): void {
		const id = str(data.id);
		const kept = this.job && str(this.job.id) === id ? str(this.job.reminder) : '';
		this.job = { ...data, ...(kept ? { reminder: kept } : {}) };
		const status = str(data.status);
		if (status === 'done' || status === 'cancelled') {
			setTimeout(() => {
				if (this.job && str(this.job.id) === id && !str(this.job.reminder)) this.job = null;
			}, 20_000);
		}
	}

	/** "By the way, …" after a job ended: shown as a chip in the strip (Vidhura doesn't always say it). */
	#remind(output: Data): void {
		const say = str(obj(output.by_the_way).say);
		if (say) this.job = { ...(this.job ?? {}), reminder: say };
	}

	/** A tool's result: a job's progress goes to the strip, everything else becomes cards. */
	#showFound(found: Data): void {
		const visual = obj(found.visual);
		const job = str(visual.type) === 'workflow';
		if (job) this.#placeJob(obj(visual.data));
		this.#remind(obj(found.output));
		this.#show(
			this.#cardsFrom({
				actions: found.actions,
				drafts: found.drafts,
				bill: found.bill,
				visuals: found.visual && !job ? [found.visual] : [],
				upi: found.upi,
				billDetails: found.bill_details
			})
		);
	}

	/** Standard voice, after "How would you like to receive it?": "UPI" puts that bill's QR up here (a QR moves no money,
	 * so there is no yes for it); cash or card goes on to Vidhura, who asks "Have you received it?". */
	#answerPay(words: string): boolean {
		// The question just asked, or the open bill in front with its payment buttons ("UPI QR" tapped).
		const front = this.focus?.kind === 'bill' && list(this.focus.details?.pay_options).length ? billOf(this.focus) : '';
		const order = this.#payChoice || front;
		if (!order || this.#busy || !UPI_WORDS.test(normalise(words))) return false;
		const card = this.cards.find((c) => c.kind === 'bill' && billOf(c) === order);
		this.#payChoice = '';
		if (card?.kind !== 'bill' || card.upi?.status === 'pending' || (card.details && str(card.details.status) !== 'open')) return false;
		void this.#payByUpi(card.id, words);
		return true;
	}

	async #payByUpi(cardId: string, said: string): Promise<void> {
		const lang = speechLang(this.#lang);
		this.#busy = true;
		this.#abortListening(false);
		this.#sayToken++;
		this.#stopSound();
		this.heard = said;
		this.phase = 'thinking';
		const line = await this.#act(() => this.#collectUpi(cardId));
		this.#busy = false;
		if (!this.#alive) return;
		this.#remember('user', said, this.#takeQuestionClip());
		this.#remember('assistant', line);
		return this.#say(line, lang, 'listen');
	}

	/** What Vidhura says after a yes or no: "Done. Table 4's bill is open: ₹380." */
	#outcome(action: Action, lang: string): string {
		if (action.status === 'cancelled') return sayIn(lang, 'focus.say.cancelled');
		if (action.status === 'failed') return sayIn(lang, 'focus.say.failed_plain');
		const p = obj(action.params);
		const total = inrPaise(Number(p.total_paise ?? p.approx_total_paise ?? 0));
		if (action.kind === 'hold_bill') {
			const table = str(p.table_name);
			return table ? sayIn(lang, 'focus.say.bill_open_table', { table, total }) : sayIn(lang, 'focus.say.bill_open', { total });
		}
		if (action.kind === 'settle_bill') {
			return sayIn(lang, 'focus.say.paid', { total, method: sayIn(lang, `focus.method.${str(p.method) || 'cash'}`) });
		}
		if (action.kind === 'send_bill') {
			const wa = str(p.wa_url);
			if (wa) return sayIn(lang, openOutside(wa) ? 'focus.say.sent_wa' : 'focus.say.sent_wa_blocked');
			return sayIn(lang, 'focus.say.sent_email', { to: str(p.to) });
		}
		return sayIn(lang, 'focus.say.done');
	}

	async #decideDrafts(card: FocusCard, answer: YesNo, lang: string): Promise<string> {
		if (card.kind !== 'drafts' || card.status !== 'pending') return '';
		const state = this.#cardStateFor(card.id);
		const ids = card.drafts.map((d) => d.id);
		try {
			if (answer === 'yes') {
				const { data, error } = await api.POST('/api/ai/entries/approve-all/', { body: { ids } });
				if (!data) {
					state.error = errorText(error);
					return sayIn(lang, 'focus.say.failed_plain');
				}
				const saved = list(data.saved).length;
				const failed = list(data.failed).length;
				card.saved = saved;
				card.failed = failed;
				card.status = failed ? (saved ? 'partial' : 'pending') : 'saved';
				if (failed && !saved) {
					state.error = list(data.failed)
						.map((f) => str(f.detail))
						.filter(Boolean)
						.join(' ');
					return sayIn(lang, 'focus.say.drafts_check');
				}
				return failed ? sayIn(lang, 'focus.say.drafts_partial', { saved, failed }) : sayIn(lang, 'focus.say.drafts_saved', { count: saved });
			}
			for (const id of ids) await api.POST('/api/ai/entries/{id}/', { params: { path: { id }, query: { action: 'discard' } } });
			card.status = 'discarded';
			return sayIn(lang, 'focus.say.drafts_discarded');
		} catch {
			state.error = sayIn(lang, 'focus.err.network');
			return state.error;
		}
	}

	// ---- Standard voice: speaking ----

	async #say(text: string, lang: string, after: 'listen' | 'idle', cost: Cost | null = null): Promise<void> {
		const token = ++this.#sayToken;
		// The line just saved to History gets this reading as its voice note (the server voice's audio, once fetched).
		const note = this.#sayAudio;
		this.#sayAudio = null;
		this.#stopSound();
		this.line = text;
		this.lineLang = lang;
		this.lineCost = cost;
		this.spoken = 0;
		this.#saying = true;
		const finish = () => {
			note?.(null);
			if (token !== this.#sayToken) return;
			this.#saying = false;
			this.spoken = 1;
			this.#audio = null;
			this.#analyser = null;
			cancelAnimationFrame(this.#progressRaf);
			if (!this.#alive) return;
			const canListen = after === 'listen' && this.handsFree && !this.typing && !this.micBlocked && !document.hidden && canRecord();
			if (canListen) void this.listen();
			else this.phase = 'idle';
		};
		if (!text) return finish();
		const words = speakable(text);
		await checkServerVoice();
		if (token !== this.#sayToken) return;
		if (serverVoice.available) {
			const ok = await speakServer(
				words,
				lang,
				finish,
				(audio, out) => this.#hook(audio, out, token),
				this.#ctx,
				(spent) => {
					if (token === this.#sayToken) this.lineCost = addCost(this.lineCost, spent);
				},
				// The reply's audio (mp3), kept as the voice note of its line in History.
				(mp3) => note?.({ blob: mp3, seconds: 0 })
			);
			if (token !== this.#sayToken) return;
			if (ok) return;
		}
		if (this.#speakInBrowser(words, lang, token, finish)) return;
		// No voice at all: show the whole line and carry on.
		this.spoken = 1;
		this.phase = 'speaking';
		setTimeout(finish, Math.min(6000, 900 + words.split(/\s+/).length * 120));
	}

	/**
	 * The voice's audio, just before it plays: measure it for the orb and light the words as they are said.
	 * `out` is the louder path speakServer already plays it through (null: the plain element plays it, unmeasured).
	 */
	#hook(audio: HTMLAudioElement, out: AudioNode | null, token: number): void {
		if (token !== this.#sayToken || !this.#alive) {
			audio.muted = true; // a reply that was interrupted while its voice was still being fetched
			audio.addEventListener('play', () => audio.pause(), { once: true });
			return;
		}
		this.#audio = audio;
		this.phase = 'speaking';
		this.#analyser = null;
		if (out) {
			try {
				// Listen in on what already plays; the analyser goes nowhere (out reaches the speakers itself).
				const analyser = out.context.createAnalyser();
				analyser.fftSize = 1024;
				analyser.smoothingTimeConstant = 0.5;
				out.connect(analyser);
				this.#analyser = analyser;
				this.#samples = new Uint8Array(new ArrayBuffer(analyser.fftSize));
			} catch {
				this.#analyser = null;
			}
		}
		const follow = () => {
			if (this.#audio !== audio) return;
			const d = audio.duration;
			if (d && Number.isFinite(d)) {
				// Words light up a touch ahead of the voice, so the eye leads the ear.
				const p = Math.min(1, audio.currentTime / d + 0.06);
				if (Math.abs(p - this.spoken) > 0.015) this.spoken = p;
			}
			this.#progressRaf = requestAnimationFrame(follow);
		};
		this.#progressRaf = requestAnimationFrame(follow);
	}

	#speakInBrowser(text: string, lang: string, token: number, finish: () => void): boolean {
		if (!ttsSupported() || !isLang(lang)) return false;
		const voice = pickVoice(speechSynthesis.getVoices(), lang);
		if (!voice) return false;
		const utterance = new SpeechSynthesisUtterance(text);
		utterance.voice = voice;
		utterance.lang = voice.lang;
		utterance.onstart = () => {
			if (token !== this.#sayToken) return;
			this.phase = 'speaking';
			this.spoken = 1;
		};
		utterance.onend = finish;
		utterance.onerror = finish;
		speechSynthesis.cancel();
		speechSynthesis.speak(utterance);
		return true;
	}

	#stopSound(): void {
		this.#saying = false;
		cancelAnimationFrame(this.#progressRaf);
		const audio = this.#audio;
		this.#audio = null;
		this.#analyser = null;
		audio?.pause();
		stopVoice();
		if (ttsSupported()) speechSynthesis.cancel();
	}

	// ---- What needs the person (standard voice; live voice asks needs_attention itself) ----

	async #feed(): Promise<FeedItem[]> {
		try {
			const query = this.#location ? { location: this.#location } : {};
			const { data } = await api.GET('/api/home/feed/', { params: { query } });
			return data ?? [];
		} catch {
			return [];
		}
	}

	/** Every two minutes: anything new and urgent is brought up when Vidhura is free. */
	async #watch(): Promise<void> {
		if (!this.#alive || this.engine !== 'standard' || document.hidden || this.phase !== 'idle' || this.needsTap) return;
		// Vidhura never speaks first: nothing is brought up before the person has said something.
		if (!this.#history.some((t) => t.role === 'user')) return;
		const items = await this.#feed();
		const fresh = items.filter((i) => i.severity === 'high' && !this.#seen.has(`${i.kind}:${i.title}`));
		items.forEach((i) => this.#seen.add(`${i.kind}:${i.title}`));
		if (!fresh.length || this.phase !== 'idle' || !this.#alive) return;
		this.#turnFocused = false;
		this.#show([{ id: uid('needs'), at: Date.now(), kind: 'attention', items: fresh }]);
		const lang = i18n.lang;
		const line = lang === 'en' ? `${sayIn(lang, 'focus.say.new_thing')} ${fresh[0].title}` : sayIn(lang, 'focus.say.new_thing');
		if (this.handsFree) void this.#say(line, lang, 'idle');
		else {
			this.line = line;
			this.spoken = 1;
		}
	}
}

/** Open a link in a new tab; false when the browser blocked it (no tap to allow a pop-up). */
export function openOutside(url: string): boolean {
	try {
		const win = window.open(url, '_blank');
		if (win) win.opener = null;
		return !!win;
	} catch {
		return false;
	}
}
