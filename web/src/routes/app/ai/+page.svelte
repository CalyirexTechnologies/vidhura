<script lang="ts">
	import { afterNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount, tick, untrack } from 'svelte';
	import {
		ASK_INPUT_ID,
		ASK_PATH,
		command,
		errorText,
		GENERAL_SUGGESTIONS,
		isAppPath,
		isOn,
		navItemFor,
		screenFor,
		suggestionText,
		type Answer,
		type Card,
		type Spoken,
		type Suggestion,
		type Turn
	} from '#lib/ai/command.svelte.ts';
	import { handBill, SELL_HREF, type AiBill } from '#lib/ai/bill.ts';
	import { addCost, aiProblem, costText, plain, type AiProblem, type Cost, type Proposal } from '#lib/ai/shared.ts';
	import { pickVoice, recognitionCtor, SPEECH_LANG, speakable, ttsSupported, type Recognition } from '#lib/ai/speech.ts';
	import { canRecord, checkServerVoice, record, serverVoice, speakServer, stopVoice, transcribe, type Recording } from '#lib/ai/voice.svelte.ts';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { has, i18n, LANGS, t, type Lang } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { receiptPhoto } from '../money/money.ts';
	import type { ConversationDetail } from '#lib/ai/history.ts';
	import { desk, MAX_BYTES, MAX_FILES, USE } from './drafts.svelte.ts';
	import History, { cardLabel } from './History.svelte';
	import VoiceNote, { stopNotes } from './VoiceNote.svelte';
	import Proposals from './Proposals.svelte';
	import TurnDrafts from './TurnDrafts.svelte';
	import WaitingPanel from './WaitingPanel.svelte';

	// Ask Vidhura: ask or tell the AI something by typing or by voice. What it offers to do comes back as action cards
	// that only happen when the person taps Confirm. Opened from a screen (?from=/app/sell), it suggests what to ask
	// there and tells the AI which screen that was. The conversation lives in `command`, so it is still here after
	// visiting another screen; this page adds today's brief, the proposals and reading replies aloud.
	// History lists this person's saved chats and Focus visits: an Ask chat opens here to carry on, a Focus visit reads
	// as it was said and can be carried on here. The open chat survives a reload (command keeps its id for this tab).
	// It is also where things get added: tell Vidhura (or attach a bill, a menu, a list) and the drafts it prepares
	// show in the conversation to check, edit and approve. ?batch=<id> opens one message's drafts.

	const SPEAKER_KEY = 'eq.ai.speaker';
	/** How long "Opening Reports…" shows here, over the reply, before the AI opens that screen. */
	const OPEN_DELAY_MS = 900;

	/** Ask questions (POST /api/ai/ask/). */
	const canAsk = $derived(app.can('ai.chat.use'));
	/** Give Vidhura things to add (drafts). Someone who can only add still gets the chat, and what they type is read into drafts. */
	const canAdd = $derived(USE.some((x) => app.can(x)));
	const canChat = $derived(canAsk || canAdd);
	const canView = $derived(app.can('ai.proposals.view'));
	const canTopUp = $derived(app.can('business.credits.view'));

	// ---- The screen the person came from ----
	const from = $derived.by(() => {
		const value = page.url.searchParams.get('from');
		if (!isAppPath(value)) return null;
		const path = value.split(/[?#]/)[0];
		return isOn(path, ASK_PATH) ? null : path;
	});
	const navItems = $derived(app.session?.nav.flatMap((group) => group.items) ?? []);
	const fromItem = $derived(from ? navItemFor(navItems, from) : undefined);
	/** In English, for the AI. Null when opened from the menu: no screen to mention. */
	const screenName = $derived(from ? (screenFor(from).name ?? fromItem?.label ?? 'App') : null);
	/** In the UI language, for the person. */
	const screenLabel = $derived(fromItem ? navLabel(fromItem, app.template) : '');
	const suggestions = $derived(from ? screenFor(from).suggestions : GENERAL_SUGGESTIONS);

	// ---- Morning brief ----
	let brief = $state<{ text: string; day: string } | null>(null);
	let briefLoading = $state(false);
	let briefProblem = $state<AiProblem | null>(null);
	let briefRequest = 0;

	async function loadBrief(lang: Lang, refresh = false) {
		const request = ++briefRequest;
		briefLoading = true;
		briefProblem = null;
		try {
			const query = refresh ? { language: lang, refresh: true } : { language: lang };
			const { data, error, response } = await api.GET('/api/ai/brief/', { params: { query } });
			if (request !== briefRequest) return;
			if (data) brief = { text: data.text, day: data.day };
			else {
				brief = null;
				briefProblem = aiProblem(response, error);
			}
		} catch {
			if (request === briefRequest) {
				brief = null;
				briefProblem = 'network';
			}
		}
		if (request === briefRequest) briefLoading = false;
	}

	// The brief is written in the UI language, so a language switch fetches that language's brief.
	$effect(() => {
		const lang = i18n.lang;
		if (canAsk) untrack(() => loadBrief(lang));
	});

	const briefDay = $derived(
		brief ? new Intl.DateTimeFormat(i18n.locale, { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date(`${brief.day}T00:00:00`)) : ''
	);

	// ---- Chat ----
	let input = $state('');
	let proposals = $state<Proposal[]>([]);
	let threadEl = $state<HTMLElement>();
	let endEl = $state<HTMLElement>();
	let inputEl = $state<HTMLInputElement>();
	let finePointer = false;
	let alive = true;
	/** The AI is opening another screen: let it finish reading the reply aloud there. */
	let leavingForScreen = false;

	async function scrollToEnd(smooth = true) {
		await tick();
		const behavior = smooth ? 'smooth' : 'auto';
		// Desktop: the thread scrolls inside its card. Phone: the page scrolls, above the fixed question bar.
		if (threadEl && threadEl.scrollHeight > threadEl.clientHeight + 1) threadEl.scrollTo({ top: threadEl.scrollHeight, behavior });
		else endEl?.scrollIntoView({ block: 'nearest', behavior });
	}

	/** `spoken`: asked by voice, so the reply is read aloud as well as shown, whatever the speaker switch says. */
	/** `voice`: the recording of a spoken question, kept with it in the history as a voice note. */
	async function send(text: string, language?: string, spoken = false, voice?: Spoken) {
		if (command.sending) return;
		// With files (or without the Ask permission), Vidhura reads it all into drafts to approve.
		if (attached.length || !canAsk) return addThings(text, spoken, voice);
		if (!text.trim()) return;
		stopSpeaking();
		const answer = command.send(text, screenName, language ?? i18n.lang, spoken, voice);
		input = '';
		scrollToEnd();
		settle(await answer, spoken);
	}

	// ---- Adding things: files and text read into drafts (POST /api/ai/entries/read/) ----
	type Attached = { key: number; file: File; url: string };
	let attached = $state.raw<Attached[]>([]);
	let fileNote = $state('');
	let reading = $state(false);
	let dropOver = $state(false);
	let dropDepth = 0;
	let fileKey = 1;
	const OK_TYPE = /^(image\/|application\/pdf$|text\/csv$|text\/plain$|application\/vnd\.ms-excel$|application\/vnd\.openxmlformats-officedocument\.spreadsheetml\.sheet$)/;
	const OK_NAME = /\.(pdf|xlsx|csv|txt|jpe?g|png|webp|heic|heif)$/i;

	async function attach(list: File[]) {
		fileNote = '';
		const room = MAX_FILES - attached.length;
		if (list.length > room) fileNote = t('add.file.too_many', { n: MAX_FILES });
		const out: Attached[] = [];
		for (const f of list.slice(0, Math.max(0, room))) {
			if (!OK_TYPE.test(f.type) && !OK_NAME.test(f.name)) {
				fileNote = t('add.file.type', { name: f.name });
				continue;
			}
			// Phone photos are big (and sometimes HEIC): send a JPEG the server can read.
			const file = f.type.startsWith('image/') ? await receiptPhoto(f) : f;
			if (file.size > MAX_BYTES) {
				fileNote = t('add.file.big', { name: f.name });
				continue;
			}
			out.push({ key: fileKey++, file, url: file.type.startsWith('image/') ? URL.createObjectURL(file) : '' });
		}
		attached = [...attached, ...out];
	}

	function takeFiles(event: Event) {
		const el = event.currentTarget as HTMLInputElement;
		const list = [...(el.files ?? [])];
		el.value = '';
		if (list.length) attach(list);
	}

	function unattach(a: Attached) {
		if (a.url) URL.revokeObjectURL(a.url);
		attached = attached.filter((x) => x.key !== a.key);
	}

	function clearAttached() {
		for (const a of attached) if (a.url) URL.revokeObjectURL(a.url);
		attached = [];
	}

	const hasFiles = (e: DragEvent) => [...(e.dataTransfer?.types ?? [])].includes('Files');
	function onDragEnter(e: DragEvent) {
		if (!hasFiles(e) || !canAdd) return;
		e.preventDefault();
		dropDepth++;
		dropOver = true;
	}
	function onDragOver(e: DragEvent) {
		if (!hasFiles(e) || !canAdd) return;
		e.preventDefault();
		if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
	}
	function onDragLeave() {
		dropDepth = Math.max(0, dropDepth - 1);
		if (!dropDepth) dropOver = false;
	}
	function onDrop(e: DragEvent) {
		if (!hasFiles(e) || !canAdd) return;
		e.preventDefault();
		dropDepth = 0;
		dropOver = false;
		const list = [...(e.dataTransfer?.files ?? [])];
		if (list.length) attach(list);
	}

	/** Read what was typed or said, and the attached files, into drafts that show in the chat as Vidhura's reply. */
	async function addThings(text: string, spoken = false, voice?: Spoken) {
		const files = attached.map((a) => a.file);
		if (!text.trim() && !files.length) return;
		stopSpeaking();
		input = '';
		fileNote = '';
		clearAttached();
		reading = true;
		scrollToEnd();
		const turn = await command.local(text.trim(), files.map((f) => f.name), async () => {
			const r = await desk.read(text, files, spoken ? 'voice' : 'text');
			if ('drafts' in r) {
				const n = r.drafts.length;
				const batch = r.drafts[0]?.batch ?? '';
				return {
					text: n === 1 ? t('add.chat.prepared_one') : t('add.chat.prepared', { n: formatNumber(n) }),
					drafts: { drafts: r.drafts.map((d) => ({ id: d.id, kind: d.kind, title: d.title })), review: `${ASK_PATH}?batch=${batch}` }
				};
			}
			if (r.status === 402) return { text: '', problem: 'no_credits' as const };
			if (r.status === 503) return { text: '', problem: 'unavailable' as const };
			if (r.status === 0 || (r.status >= 502 && r.status <= 504)) return { text: '', problem: 'network' as const };
			if (r.status >= 500) return { text: '', problem: 'other' as const };
			return { text: r.text };
		}, i18n.lang, voice);
		reading = false;
		if (!turn || !alive) return;
		if (!turn.problem && (speakerOn || spoken)) speak(turn);
		scrollToEnd();
	}

	// ---- Drafts: the cards live in `desk` (kept while the app is open); ?batch= opens one message's drafts ----
	$effect(() => desk.belongTo(`${app.me?.user.id ?? ''}:${app.session?.tenant.id ?? ''}`));

	let openedBatch = '';
	async function openBatch(batch: string) {
		if (batch === openedBatch) return; // the first load arrives twice (mount and navigation)
		openedBatch = batch;
		const cards = await desk.batch(batch);
		if (!alive || !cards.length) return;
		const ids = new Set(cards.map((c) => c.id));
		let turn = command.turns.find((x) => x.drafts?.drafts.some((d) => ids.has(d.id)));
		turn ??= command.reply({
			text: t('add.chat.from_link'),
			drafts: { drafts: cards.map((c) => ({ id: c.id, kind: c.draft.kind, title: c.title })), review: `${ASK_PATH}?batch=${batch}` }
		});
		await tick();
		document.getElementById(`turn-${turn.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}

	// ---- A dictated order: the Sell screen takes it from here ----
	const billWords = (bill: AiBill) =>
		[
			(bill.lines ?? []).map((l) => `${formatNumber(l.qty)} × ${l.name}`).join(', '),
			bill.table?.name ?? '',
			bill.guests ? t('add.bill.guests', { n: formatNumber(bill.guests) }) : ''
		]
			.filter(Boolean)
			.join(' · ');

	function openBill(bill: AiBill) {
		handBill(bill);
		goto(SELL_HREF);
	}

	function retry(turn: Turn) {
		if (!turn.retry || command.sending) return;
		const answer = command.retry(turn, i18n.lang);
		scrollToEnd();
		answer.then(settle);
	}

	/** After an answer: the proposals it brought, reading it aloud, and opening a screen it asked for. */
	function settle(answer: Answer | null, spoken = false) {
		if (!answer || !alive) return;
		const { turn, navigate, proposals: open } = answer;
		if (canView && open) {
			// The answer carries up to 10 open proposals: a short list is the whole set, a full one only adds.
			const fresh = new Set(open.map((p) => p.id));
			proposals = open.length < 10 ? open : [...open, ...proposals.filter((p) => !fresh.has(p.id))];
		}
		if (!turn.problem && (speakerOn || spoken)) speak(turn);
		scrollToEnd();
		// An action waiting for Confirm keeps the person here.
		const waiting = turn.cards?.some((c) => c.action.status === 'pending') ?? false;
		if (isAppPath(navigate) && !waiting && !isOn(navigate.split(/[?#]/)[0], ASK_PATH)) openScreen(navigate);
	}

	function openScreen(href: string) {
		const target = navItemFor(navItems, href.split(/[?#]/)[0]);
		command.flash(target ? t('cmd.opening_screen', { screen: navLabel(target, app.template) }) : t('cmd.opening'));
		setTimeout(() => {
			if (!alive) return; // the person has moved on since asking
			leavingForScreen = true;
			// If the screen doesn't open, the reply is still here to read.
			goto(href).catch(() => (leavingForScreen = false));
		}, OPEN_DELAY_MS);
	}

	function submit(event: SubmitEvent) {
		event.preventDefault();
		send(input);
	}

	async function pick(suggestion: Suggestion) {
		if (!suggestion.fill) return send(suggestionText(suggestion.key, app.template));
		// Half a sentence for the person to finish, e.g. with a dish name.
		input = t(suggestion.fill);
		await tick();
		inputEl?.focus();
		inputEl?.setSelectionRange(input.length, input.length);
	}

	function newChat() {
		stopSpeaking();
		command.clear();
		input = '';
		if (finePointer) inputEl?.focus();
	}

	// ---- History: saved chats and Focus visits ----
	// `?history=1` (e.g. Focus mode's History button) opens the list straight away.
	let historyOpen = $state(page.url.searchParams.get('history') === '1');

	function openSaved(detail: ConversationDetail) {
		stopSpeaking();
		command.open(detail);
		input = '';
		scrollToEnd(false);
	}

	async function carryOn(visit: ConversationDetail): Promise<boolean> {
		stopSpeaking();
		const when = new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }).format(new Date(visit.started_at));
		const ok = await command.carryOn(visit, t('ai.hist.seed', { when }), i18n.lang);
		if (ok) {
			input = '';
			scrollToEnd(false);
		}
		return ok;
	}

	function forgotten(id: string) {
		if (id === command.conversation) newChat();
	}

	// After a reload (or coming back to this business), the chat that was open loads back in.
	$effect(() => {
		if (canAsk && command.conversation && !command.turns.length && !command.sending) untrack(() => command.restore().then(() => scrollToEnd(false)));
	});

	function toolLabel(name: string): string {
		if (name === 'customers_overview') return navLabel({ key: 'customers', label: 'Customers' }, app.template);
		if (name === 'open_proposals' || name === 'find_opportunities') return t('ai.tool.proposals');
		return has(`ai.tool.${name}`) ? t(`ai.tool.${name}`) : '';
	}
	const toolLabels = (tools: string[] | undefined) => [...new Set((tools ?? []).map(toolLabel).filter(Boolean))];

	function showProposals() {
		document.getElementById('proposals')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}

	// ---- Actions: nothing happens until Confirm ----
	async function decide(card: Card, how: 'confirm' | 'cancel') {
		if (card.busy || card.settled || card.action.status !== 'pending') return;
		card.busy = how;
		card.error = '';
		try {
			const params = { params: { path: { id: card.action.id } } };
			const { data, error, response } =
				how === 'confirm' ? await api.POST('/api/ai/actions/{id}/confirm/', params) : await api.POST('/api/ai/actions/{id}/cancel/', params);
			if (data) card.action = data;
			else {
				card.error = errorText(error) || t('cmd.action.failed');
				// A refusal (no permission, already decided) won't change on a second tap; a server hiccup might.
				card.settled = response.status < 500;
			}
		} catch {
			card.error = t('ai.err.network');
		}
		card.busy = null;
	}

	// ---- Arriving: from a screen, the menu, or back from a screen the AI opened ----
	function arrive(hash: string, restoreScroll = false) {
		command.unread = false;
		if (canAdd) {
			const batch = page.url.searchParams.get('batch');
			if (batch) {
				openBatch(batch);
				return;
			}
			desk.load();
		}
		if (hash) return; // e.g. /app/ai#proposals from Home
		if (command.turns.length && !restoreScroll) scrollToEnd(false);
		// On phones, leave the keyboard down so the suggestions and the mic stay in view.
		if (finePointer) inputEl?.focus({ preventScroll: true });
	}

	afterNavigate(({ type, to }) => arrive(to?.url.hash ?? '', type === 'popstate'));

	// ---- Voice in: speech to text ----
	let voiceChecked = $state(false);
	let voiceSupported = $state(false);
	let listening = $state(false);
	let heard = $state('');
	let voiceNote = $state('');
	let recognition: Recognition | null = null;
	// Server voice: record the question, then the server turns it into text in whichever language was spoken.
	let recordable = $state(false);
	let recording = $state.raw<Recording | null>(null);
	let transcribing = $state(false);
	let level = $state(0);
	const micAvailable = $derived((serverVoice.available && recordable) || voiceSupported);

	/** Stop listening without sending what was heard (leaving the page). */
	function abortListening() {
		const rec = recognition;
		recognition = null;
		recording?.abort();
		recording = null;
		listening = false;
		heard = '';
		rec?.abort();
	}

	async function startRecording() {
		stopSpeaking();
		voiceNote = '';
		heard = '';
		listening = true;
		const rec = await record({
			onLevel: (l) => (level = l),
			onError: (kind) => {
				listening = false;
				recording = null;
				voiceNote = t(kind === 'blocked' ? 'ai.voice.blocked' : kind === 'no_speech' ? 'ai.voice.no_speech' : 'ai.voice.error');
			},
			onDone: async (clip, seconds) => {
				listening = false;
				recording = null;
				transcribing = true;
				const result = await transcribe(clip, seconds);
				transcribing = false;
				if (!alive) return;
				if ('text' in result) {
					if (result.text) send(result.text, result.language ?? undefined, true, { clip, seconds });
					else voiceNote = t('ai.voice.no_speech');
				} else voiceNote = result.code === 'no_credits' ? t('ai.voice.no_credits') : t('ai.voice.error');
			}
		});
		if (rec && listening) recording = rec;
		else if (rec) rec.abort(); // stopped while the microphone was starting
	}

	function toggleMic() {
		if (listening) {
			if (recording) recording.stop();
			else recognition?.stop();
			return;
		}
		if (command.sending || transcribing) return;
		if (serverVoice.available && recordable) {
			startRecording();
			return;
		}
		const Ctor = recognitionCtor();
		if (!Ctor) return;
		stopSpeaking();
		voiceNote = '';
		heard = '';
		const rec = new Ctor();
		rec.lang = SPEECH_LANG[i18n.lang];
		rec.interimResults = true;
		rec.continuous = false;
		rec.maxAlternatives = 1;
		let finalText = '';
		rec.onresult = (event) => {
			let interim = '';
			for (let i = event.resultIndex; i < event.results.length; i++) {
				const result = event.results[i];
				if (result.isFinal) finalText += result[0].transcript;
				else interim += result[0].transcript;
			}
			heard = `${finalText}${interim}`.trim();
		};
		rec.onerror = (event) => {
			if (event.error === 'not-allowed' || event.error === 'service-not-allowed') voiceNote = t('ai.voice.blocked');
			else if (event.error === 'no-speech') voiceNote = t('ai.voice.no_speech');
			else if (event.error !== 'aborted') voiceNote = t('ai.voice.error');
		};
		rec.onend = () => {
			if (recognition !== rec) return; // abortListening() already let go of it
			listening = false;
			recognition = null;
			const said = finalText.trim();
			// Without a final result, leave what was heard in the box to edit and send by hand.
			if (said) send(said, undefined, true);
			else if (heard) input = heard;
			heard = '';
		};
		try {
			rec.start();
			recognition = rec;
			listening = true;
		} catch {
			voiceNote = t('ai.voice.error');
		}
	}

	// ---- Voice out: read replies aloud ----
	function readSpeaker(): boolean {
		try {
			return localStorage.getItem(SPEAKER_KEY) === '1';
		} catch {
			return false;
		}
	}

	let canSpeak = $state(false);
	let voices = $state.raw<SpeechSynthesisVoice[]>([]);
	let voicesChecked = $state(false);
	let speakerOn = $state(readSpeaker());
	let speakingId = $state<number | null>(null);
	const voice = $derived(pickVoice(voices, i18n.lang));
	const canListen = $derived(serverVoice.available || (canSpeak && !!voice));
	const languageName = $derived(LANGS.find((l) => l.code === i18n.lang)?.label ?? i18n.lang);

	function toggleSpeaker() {
		speakerOn = !speakerOn;
		if (!speakerOn) stopSpeaking();
		try {
			localStorage.setItem(SPEAKER_KEY, speakerOn ? '1' : '0');
		} catch {
			// per-device convenience only
		}
	}

	function speak(turn: Turn) {
		if (!turn.text) return;
		stopNotes();
		if (serverVoice.available) {
			stopSpeaking();
			const id = turn.id;
			speakingId = id;
			speakServer(
				speakable(plain(turn.text)),
				turn.lang ?? i18n.lang,
				() => {
					if (speakingId === id) speakingId = null;
				},
				undefined,
				undefined,
				(cost) => addSpoken(id, cost),
				(mp3) => command.keepVoice(id, mp3) // kept as the reply's voice note: playing it again is free
			).then((ok) => {
				if (!ok && speakingId === id) {
					speakingId = null;
					speakInBrowser(turn);
				}
			});
			return;
		}
		speakInBrowser(turn);
	}

	/** Reading an answer aloud used credits too: they join the cost line under it (found by id, so it stays reactive). */
	function addSpoken(id: number, cost: Cost) {
		const turn = command.turns.find((x) => x.id === id);
		if (turn) turn.cost = addCost(turn.cost, cost);
	}

	function speakInBrowser(turn: Turn) {
		if (!canSpeak || !voice || !turn.text) return;
		speechSynthesis.cancel();
		const utterance = new SpeechSynthesisUtterance(speakable(plain(turn.text)));
		utterance.voice = voice;
		utterance.lang = voice.lang;
		const finished = () => {
			if (speakingId === turn.id) speakingId = null;
		};
		utterance.onend = finished;
		utterance.onerror = finished;
		speakingId = turn.id;
		speechSynthesis.speak(utterance);
	}

	function stopSpeaking() {
		stopVoice();
		if (canSpeak) speechSynthesis.cancel();
		speakingId = null;
	}

	onMount(() => {
		finePointer = matchMedia('(pointer: fine)').matches;
		voiceSupported = !!recognitionCtor();
		recordable = canRecord();
		// Server voice is for people who may ask (the server says no to everyone else).
		if (canAsk) checkServerVoice().then(() => (voiceChecked = true));
		else voiceChecked = true;
		let cleanupVoices = () => {};
		if (ttsSupported()) {
			canSpeak = true;
			const loadVoices = () => {
				voices = speechSynthesis.getVoices();
				if (voices.length) voicesChecked = true;
			};
			loadVoices();
			speechSynthesis.addEventListener('voiceschanged', loadVoices);
			// Some browsers never fire voiceschanged when no voices exist.
			const timer = setTimeout(() => (voicesChecked = true), 1500);
			cleanupVoices = () => {
				clearTimeout(timer);
				speechSynthesis.removeEventListener('voiceschanged', loadVoices);
			};
		}
		// A first load (or a reload) has no navigation to wait for.
		arrive(location.hash);
		return () => {
			alive = false;
			clearAttached();
			abortListening();
			if (!leavingForScreen) stopSpeaking();
			cleanupVoices();
		};
	});
</script>

{#snippet problemText(problem: AiProblem, onDark: boolean)}
	{#if problem === 'no_credits'}
		{t('ai.err.no_credits')}
		{#if canTopUp}
			<a href="/app/settings/credits" class="font-bold underline underline-offset-2 {onDark ? 'text-on-dark' : 'text-ink'}">{t('ai.err.top_up')}</a>
		{:else}
			{t('ai.err.ask_owner_credits')}
		{/if}
	{:else if problem === 'unavailable'}
		{t('ai.err.unavailable')}
	{:else if problem === 'network'}
		{t('ai.err.network')}
	{:else}
		{t('ai.err.other')}
	{/if}
{/snippet}

{#snippet sparkIcon(size: string)}
	<svg viewBox="0 0 20 20" class={size} fill="currentColor" aria-hidden="true"
		><path d="M10 1.5l1.9 4.6 4.6 1.9-4.6 1.9L10 14.5l-1.9-4.6L3.5 8l4.6-1.9L10 1.5ZM15.5 13l.8 1.7 1.7.8-1.7.8-.8 1.7-.8-1.7-1.7-.8 1.7-.8.8-1.7Z" /></svg
	>
{/snippet}

{#snippet suggestionList(compact: boolean)}
	<!-- Under a conversation: one swipeable row on phones, wrapped from tablet width up. -->
	<div class={compact ? '-mx-4 mb-3 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] lg:-mx-5 lg:px-5' : 'flex flex-wrap gap-2'}>
		{#each suggestions as suggestion (suggestion.key)}
			<button
				type="button"
				class="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-paper px-3.5 py-2 text-left text-sm font-semibold text-ink ring-1 ring-rule-2 transition hover:bg-accent-100 hover:ring-accent-400 disabled:opacity-50 {compact
					? 'whitespace-nowrap'
					: ''}"
				disabled={command.sending && !suggestion.fill}
				onclick={() => pick(suggestion)}
			>
				{suggestionText(suggestion.key, app.template)}
				{#if suggestion.fill}
					<svg viewBox="0 0 20 20" class="size-3.5 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
						><path d="M13.6 2.9a2 2 0 0 1 2.83 0l.67.67a2 2 0 0 1 0 2.83l-8.6 8.6a2 2 0 0 1-.9.52l-3.3.9a.75.75 0 0 1-.92-.92l.9-3.3a2 2 0 0 1 .52-.9l8.8-8.4Z" /></svg
					>
					<span class="sr-only">({t('cmd.fill_hint')})</span>
				{/if}
			</button>
		{/each}
	</div>
{/snippet}

{#snippet actionCard(card: Card)}
	{@const status = card.action.status}
	{@const open = status === 'pending' && !card.settled}
	<div class="rounded-xl bg-paper p-3.5 ring-1 {status === 'done' ? 'ring-success/40' : open ? 'ring-accent-400' : 'ring-rule'}">
		{#if status === 'done'}
			<p class="flex items-start gap-2 text-sm font-bold text-success" role="status">
				<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
					><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
				>
				<span>{t('cmd.action.done', { summary: card.action.summary })}</span>
			</p>
		{:else if status === 'cancelled'}
			<p class="text-sm font-semibold text-slate" role="status">{t('cmd.action.cancelled', { summary: card.action.summary })}</p>
		{:else}
			{#if open}<p class="eyebrow mb-1 !text-accent-txt">{t('cmd.action.ready')}</p>{/if}
			<p class="font-bold text-ink">{card.action.summary}</p>
			{@const op = (card.action.params ?? {}) as { rows?: { label: string; value: string }[]; sends_messages?: boolean; recipients?: string; money?: boolean }}
			{#if op.rows?.length}
				<!-- exactly what will change, so the OK is an informed one -->
				<dl class="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
					{#each op.rows.slice(0, 8) as row (row.label)}
						<dt class="text-slate">{row.label}</dt>
						<dd class="font-semibold text-ink [overflow-wrap:anywhere]">{row.value}</dd>
					{/each}
				</dl>
			{/if}
			{#if open && op.sends_messages}<p class="mt-2 text-sm font-semibold text-warning">{t('cmd.action.sends', { to: op.recipients || '—' })}</p>{/if}
			{#if open && op.money}<p class="mt-1 text-sm font-semibold text-warning">{t('cmd.action.money')}</p>{/if}
			{#if card.error || status === 'failed'}
				<p class="mt-2 flex items-start gap-2 text-sm font-semibold text-danger" role="alert">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
						><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg
					>
					<span>{card.error || card.action.result || t('cmd.action.failed')}</span>
				</p>
			{/if}
			{#if open}
				<div class="mt-3 flex gap-2">
					<Button class="flex-1" loading={card.busy === 'confirm'} disabled={!!card.busy} onclick={() => decide(card, 'confirm')}>{t('cmd.action.confirm')}</Button>
					<Button variant="secondary" class="flex-1" loading={card.busy === 'cancel'} disabled={!!card.busy} onclick={() => decide(card, 'cancel')}
						>{t('common.cancel')}</Button
					>
				</div>
			{/if}
		{/if}
	</div>
{/snippet}

{#snippet billCard(bill: AiBill)}
	{@const out = (bill.lines ?? []).filter((l) => l.sold_out).map((l) => l.name)}
	<div class="rounded-xl bg-paper p-3.5 ring-1 ring-accent-400">
		<p class="eyebrow mb-1 !text-accent-txt">{t('add.bill.ready')}</p>
		<p class="font-bold text-ink [overflow-wrap:anywhere]">{billWords(bill)}</p>
		{#if out.length}<p class="mt-1 text-sm text-warning">{t('add.bill.sold_out', { names: out.join(', ') })}</p>{/if}
		<Button class="mt-3 min-h-11 w-full sm:w-auto" onclick={() => openBill(bill)}>{t('add.bill.open')}</Button>
	</div>
{/snippet}

<header class="mb-6 max-w-2xl">
	{#if from && screenLabel}
		<a href={from} class="-ml-1 mb-2 inline-flex items-center gap-1 rounded-lg px-1 py-1 text-sm font-bold text-ink-2 hover:bg-surface hover:text-ink">
			<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="currentColor" aria-hidden="true"
				><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.25-5.25a.75.75 0 0 1 0-1.06l5.25-5.25a.75.75 0 0 1 1.06 0Z" /></svg
			>
			{t('cmd.back', { screen: screenLabel })}
		</a>
	{:else if app.session}
		<p class="eyebrow mb-2">{app.session.tenant.name}</p>
	{/if}
	<div class="flex items-center gap-3">
		<span class="grid size-10 shrink-0 place-items-center rounded-full bg-accent text-paper sm:size-11" aria-hidden="true">{@render sparkIcon('size-5 sm:size-6')}</span>
		<h1 class="text-3xl font-extrabold sm:text-4xl">{t('nav.ai')}</h1>
	</div>
	<p class="mt-2 text-slate">{canAsk || !canAdd ? t('ai.intro') : t('add.intro')}</p>
</header>

{#if !canChat && !canView}
	<Notice>{t('ai.no_access')}</Notice>
{:else}
	<!-- Phone: the chat, then today's brief and the proposals. Desktop: the chat on the left, these beside it; the chat
	     is sized so its question box shows on arrival, and stays in view while the proposals scroll. -->
	<div class="grid gap-6 lg:items-start {canChat ? 'pb-44 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)] lg:pb-0' : ''}">
		{#if canChat}
			<section
				class="flex min-w-0 flex-col rounded-2xl bg-paper lg:sticky lg:top-24 lg:h-[calc(100dvh-15.5rem)] lg:min-h-[28rem] {dropOver ? 'ring-2 ring-accent' : 'ring-1 ring-rule'}"
				aria-labelledby="chat-title"
				ondragenter={onDragEnter}
				ondragover={onDragOver}
				ondragleave={onDragLeave}
				ondrop={onDrop}
			>
				<h2 id="chat-title" class="sr-only">{t('ai.chat.title')}</h2>
				{#if canAsk || canSpeak || serverVoice.available || command.turns.length}
					<div class="flex flex-wrap items-center justify-end gap-1 border-b border-rule px-3 py-2 sm:px-4">
						{#if canAsk}
							<button
								type="button"
								class="mr-auto inline-flex min-h-11 items-center gap-2 rounded-lg px-2.5 text-sm font-bold text-ink hover:bg-surface"
								aria-haspopup="dialog"
								aria-expanded={historyOpen}
								onclick={() => (historyOpen = true)}
							>
								<svg viewBox="0 0 20 20" class="size-[1.125rem] shrink-0 text-accent-txt" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
									><path d="M3.2 10a6.8 6.8 0 1 0 2-4.8M3 3.5v3h3" /><path d="M10 6.5V10l2.4 1.6" /></svg
								>
								{t('ai.hist.open')}
							</button>
						{/if}
						{#if canSpeak || serverVoice.available}
							<button
								type="button"
								role="switch"
								aria-checked={speakerOn}
								class="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm font-semibold text-ink-2 hover:bg-surface"
								onclick={toggleSpeaker}
							>
								<span class="relative h-5 w-9 shrink-0 rounded-full transition {speakerOn ? 'bg-accent' : 'bg-rule-2'}" aria-hidden="true">
									<span class="absolute top-0.5 size-4 rounded-full bg-paper shadow transition-all {speakerOn ? 'left-[1.125rem]' : 'left-0.5'}"></span>
								</span>
								{t('ai.speaker.toggle')}
							</button>
						{/if}
						{#if command.turns.length}
							<Button variant="ghost" disabled={command.sending} onclick={newChat}>{t('ai.chat.clear')}</Button>
						{/if}
					</div>
				{/if}
				{#if canSpeak && speakerOn && voicesChecked && !voice && serverVoice.checked && !serverVoice.available}
					<p class="border-b border-rule bg-warning-100 px-4 py-2 text-sm text-warning sm:px-5">{t('ai.speaker.no_voice', { language: languageName })}</p>
				{/if}

				<div bind:this={threadEl} class="flex flex-col gap-4 p-4 sm:p-5 lg:min-h-0 lg:flex-1 lg:overflow-y-auto" aria-live="polite">
					{#if command.loading && !command.turns.length}
						<p class="flex items-center gap-2 text-sm font-semibold text-ink-2" role="status">
							<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
							{t('ai.hist.loading_chat')}
						</p>
					{:else if !command.turns.length && canAsk}
						<div>
							<p class="eyebrow mb-2">{t('cmd.try')}</p>
							{@render suggestionList(false)}
						</div>
					{/if}

					{#each command.turns as turn (turn.id)}
						{#if turn.role === 'user'}
							<div class="ml-auto flex max-w-[85%] flex-col items-end gap-1.5">
								<p class="sr-only">{t('ai.chat.you')}:</p>
								{#if turn.text}<p class="rounded-2xl rounded-br-md bg-ink px-4 py-2.5 break-words whitespace-pre-line text-paper">{turn.text}</p>{/if}
								{#if turn.voice}<VoiceNote url={turn.voice.url} seconds={turn.voice.seconds} who={t('ai.chat.you')} />{/if}
								{#if turn.files?.length}
									<ul class="flex flex-wrap justify-end gap-1.5" aria-label={t('add.attached')}>
										{#each turn.files as name, i (i)}
											<li class="inline-flex max-w-full items-center gap-1.5 rounded-lg bg-surface px-2.5 py-1 text-xs font-semibold text-ink-2">
												<svg viewBox="0 0 20 20" class="size-3.5 shrink-0" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
													><path d="m15.5 9.2-5.6 5.6a3.5 3.5 0 0 1-5-5l6-6a2.3 2.3 0 0 1 3.3 3.3l-6 6a1.2 1.2 0 0 1-1.6-1.6l5.5-5.5" /></svg
												>
												<span class="truncate">{name}</span>
											</li>
										{/each}
									</ul>
								{/if}
							</div>
						{:else if turn.problem}
							<div class="max-w-[92%] rounded-2xl rounded-bl-md bg-warning-100 px-4 py-3 text-sm text-warning" role="alert">
								<p class="font-semibold">{@render problemText(turn.problem, false)}</p>
								{#if turn.retry}
									<button
										type="button"
										class="mt-2 font-bold text-ink underline underline-offset-2 disabled:opacity-50"
										disabled={command.sending}
										onclick={() => retry(turn)}>{t('ai.chat.retry')}</button
									>
								{/if}
							</div>
						{:else}
							{@const looked = toolLabels(turn.tools)}
							<div id="turn-{turn.id}" class="flex scroll-mt-24 flex-col gap-2 {turn.drafts?.drafts?.length ? 'w-full' : 'max-w-[92%]'}">
								{#if turn.text}
									<div class="rounded-2xl rounded-bl-md bg-accent-100 px-4 py-3 ring-1 ring-accent-200">
										<p class="eyebrow mb-1 !text-accent-txt">{t('app.name')}</p>
										<p class="leading-relaxed break-words whitespace-pre-line text-ink">{plain(turn.text)}</p>
									</div>
								{/if}
								{#each turn.cards ?? [] as card (card.action.id)}
									{@render actionCard(card)}
								{/each}
								{#if turn.drafts?.drafts?.length}
									<TurnDrafts ids={turn.drafts.drafts.map((d) => d.id)} review={turn.drafts.review} />
								{/if}
								{#if turn.bill?.lines?.length}
									{@render billCard(turn.bill)}
								{/if}
								{#if turn.saved?.length}
									<ul class="flex flex-wrap gap-1.5 px-1" aria-label={t('ai.chat.looked_at')}>
										{#each turn.saved as card, i (i)}
											<li class="rounded-full bg-surface px-2 py-0.5 text-xs font-semibold text-ink-2">{cardLabel(card)}</li>
										{/each}
									</ul>
								{/if}
								{#if looked.length || (canListen && turn.text) || turn.cost || turn.voice}
									<div class="flex flex-wrap items-center gap-1.5 px-1">
										{#if looked.length}
											<span class="text-xs text-slate">{t('ai.chat.looked_at')}:</span>
											{#each looked as label (label)}
												<span class="rounded-full bg-surface px-2 py-0.5 text-xs font-semibold text-ink-2">{label}</span>
											{/each}
										{/if}
										{#if turn.cost}
											<span class="text-xs text-slate tabular {looked.length ? 'ml-1' : ''}" title={t('ai.cost_hint')}>{costText(turn.cost)}</span>
										{/if}
										{#if turn.voice && speakingId !== turn.id}
											<span class="ml-auto"><VoiceNote url={turn.voice.url} seconds={turn.voice.seconds} who={t('app.name')} /></span>
										{:else if canListen && turn.text}
											<button
												type="button"
												class="ml-auto inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-bold text-ink-2 hover:bg-surface"
												onclick={() => (speakingId === turn.id ? stopSpeaking() : speak(turn))}
											>
												<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true"
													><path d="M9.4 3.2a.75.75 0 0 1 1.1.66v12.28a.75.75 0 0 1-1.1.66L5.5 14H3.75A1.75 1.75 0 0 1 2 12.25v-4.5C2 6.78 2.78 6 3.75 6H5.5l3.9-2.8ZM14.2 6.3a.75.75 0 0 1 1.05.13 5.75 5.75 0 0 1 0 7.14.75.75 0 1 1-1.18-.93 4.25 4.25 0 0 0 0-5.28.75.75 0 0 1 .13-1.06Z" /></svg
												>
												{speakingId === turn.id ? t('ai.speaker.stop') : t('ai.speaker.listen')}
											</button>
										{/if}
									</div>
								{/if}
								{#if turn.ideas && canView}
									<button
										type="button"
										class="self-start rounded-lg bg-accent px-3 py-1.5 text-sm font-bold text-paper hover:bg-accent-500"
										onclick={showProposals}>{t('ai.chat.see_ideas', { count: formatNumber(turn.ideas) })}</button
									>
								{/if}
							</div>
						{/if}
					{/each}

					{#if command.sending}
						<div class="flex max-w-[92%] items-center gap-3 rounded-2xl rounded-bl-md bg-accent-100 px-4 py-3 ring-1 ring-accent-200" role="status">
							<span class="flex shrink-0 gap-1" aria-hidden="true">
								{#each [0, 1, 2] as dot (dot)}
									<span class="size-2 animate-bounce rounded-full bg-accent" style="animation-delay: {dot * 150}ms"></span>
								{/each}
							</span>
							<span class="text-sm text-ink-2">{reading ? t('add.reading') : t('ai.chat.thinking')}</span>
						</div>
					{/if}
					<div bind:this={endEl} class="scroll-mb-48 lg:scroll-mb-4" aria-hidden="true"></div>
				</div>

				<!-- Phone: fixed to the bottom of the screen. Desktop: the foot of the chat card. -->
				<div
					class="fixed inset-x-0 bottom-0 z-20 border-t border-rule bg-paper/95 px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur lg:static lg:z-auto lg:rounded-b-2xl lg:bg-paper lg:px-5 lg:pb-4 lg:backdrop-blur-none"
				>
					<div class="mx-auto max-w-3xl lg:max-w-none">
						{#if command.turns.length && canAsk}{@render suggestionList(true)}{/if}
						{#if listening || heard}
							<p class="mb-2 flex items-center gap-2 text-sm" role="status">
								<span class="font-bold text-accent-txt">{t('ai.voice.listening')}</span>
								{#if recording}
									<span class="h-1.5 w-20 overflow-hidden rounded-full bg-rule" aria-hidden="true"
										><span class="block h-full rounded-full bg-accent transition-[width] duration-75" style="width: {Math.round(level * 100)}%"></span
									></span>
								{/if}
								<span class="text-ink">{heard}</span>
							</p>
						{:else if transcribing}
							<p class="mb-2 text-sm font-bold text-accent-txt" role="status">{t('ai.voice.understanding')}</p>
						{/if}
						{#if voiceNote}<p class="mb-2 text-sm text-warning" role="alert">{voiceNote}</p>{/if}
						{#if attached.length}
							<ul class="mb-2 flex flex-wrap gap-2" aria-label={t('add.attached')}>
								{#each attached as a (a.key)}
									<li class="flex max-w-full min-w-0 items-center gap-2 rounded-xl bg-wash py-1 pr-1 pl-1.5 ring-1 ring-rule">
										{#if a.url}
											<img src={a.url} alt="" class="size-9 shrink-0 rounded-lg object-cover" />
										{:else}
											<span class="grid size-9 shrink-0 place-items-center rounded-lg bg-paper text-[0.625rem] font-extrabold text-danger ring-1 ring-rule" aria-hidden="true"
												>{(a.file.name.split('.').pop() ?? '').toUpperCase().slice(0, 4)}</span
											>
										{/if}
										<span class="max-w-[10rem] min-w-0 truncate text-sm font-semibold">{a.file.name}</span>
										<button
											type="button"
											class="grid size-11 shrink-0 place-items-center rounded-lg text-slate hover:bg-surface hover:text-ink"
											aria-label={t('add.remove_file', { name: a.file.name })}
											onclick={() => unattach(a)}
										>
											<svg viewBox="0 0 24 24" class="size-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg>
										</button>
									</li>
								{/each}
							</ul>
						{/if}
						{#if fileNote}<p class="mb-2 text-sm text-danger" role="alert">{fileNote}</p>{/if}
						<form class="flex items-center gap-2" onsubmit={submit}>
							{#if micAvailable}
								<button
									type="button"
									class="grid size-12 shrink-0 place-items-center rounded-full transition disabled:opacity-50
										{listening ? 'animate-pulse bg-accent text-paper ring-4 ring-accent-200' : 'bg-ink text-paper hover:bg-ink-2'}"
									aria-label={listening ? t('ai.voice.stop') : t('ai.voice.start')}
									aria-pressed={listening}
									title={listening ? t('ai.voice.stop') : t('ai.voice.start')}
									disabled={(command.sending || transcribing) && !listening}
									onclick={toggleMic}
								>
									{#if listening}
										<span class="size-4 rounded-sm bg-paper" aria-hidden="true"></span>
									{:else}
										<svg viewBox="0 0 24 24" class="size-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"
											><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" /></svg
										>
									{/if}
								</button>
							{/if}
							{#if canAdd}
								<label
									class="grid size-12 shrink-0 cursor-pointer place-items-center rounded-full bg-paper text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition focus-within:ring-4 focus-within:ring-accent/20 hover:bg-wash {command.sending
										? 'pointer-events-none opacity-50'
										: ''}"
									title={t('add.attach_hint')}
								>
									<span class="sr-only">{t('add.attach_hint')}</span>
									<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
										><path d="m15.5 9.2-5.6 5.6a3.5 3.5 0 0 1-5-5l6-6a2.3 2.3 0 0 1 3.3 3.3l-6 6a1.2 1.2 0 0 1-1.6-1.6l5.5-5.5" /></svg
									>
									<input type="file" accept="image/*,application/pdf,.pdf,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,.csv,text/csv,.txt,text/plain" multiple class="sr-only" disabled={command.sending} onchange={takeFiles} />
								</label>
							{/if}
							<label for={ASK_INPUT_ID} class="sr-only">{t('cmd.placeholder')}</label>
							<input
								bind:this={inputEl}
								id={ASK_INPUT_ID}
								class="input min-w-0 flex-1"
								placeholder={attached.length ? t('add.files_placeholder') : canAsk ? t('cmd.placeholder') : t('add.box.title')}
								autocomplete="off"
								enterkeyhint="send"
								maxlength="1900"
								bind:value={input}
							/>
							<Button type="submit" disabled={!input.trim() && !attached.length} loading={command.sending}>{t('ai.chat.send')}</Button>
						</form>
						{#if voiceChecked && !micAvailable}<p class="mt-2 text-xs text-slate">{t('ai.voice.unsupported')}</p>{/if}
					</div>
				</div>
			</section>
		{/if}

		<div class="flex min-w-0 flex-col gap-6">
			{#if canAsk}
				<section class="rounded-2xl bg-accent p-5 text-on-dark sm:p-6" aria-labelledby="brief-title" aria-busy={briefLoading}>
					<div class="mb-3 flex items-start justify-between gap-3">
						<div class="min-w-0">
							<h2 id="brief-title" class="eyebrow !text-on-dark-2">{t('ai.brief.eyebrow')}</h2>
							{#if briefDay}<p class="mt-1 text-sm font-semibold text-on-dark-2">{briefDay}</p>{/if}
						</div>
						<button
							type="button"
							class="shrink-0 rounded-lg px-3 py-1.5 text-sm font-bold text-on-dark ring-1 ring-on-dark/50 transition hover:bg-on-dark/10 disabled:opacity-50"
							disabled={briefLoading}
							onclick={() => loadBrief(i18n.lang, true)}>{t('ai.brief.refresh')}</button
						>
					</div>
					{#if briefLoading}
						<p class="flex items-center gap-2 font-semibold text-on-dark-2" role="status">
							<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
							{t('ai.brief.loading')}
						</p>
						<div class="mt-4 flex flex-col gap-2" aria-hidden="true">
							<span class="h-3 w-full animate-pulse rounded bg-on-dark/20"></span>
							<span class="h-3 w-5/6 animate-pulse rounded bg-on-dark/20"></span>
							<span class="h-3 w-2/3 animate-pulse rounded bg-on-dark/20"></span>
						</div>
					{:else if brief}
						<p class="leading-relaxed whitespace-pre-line">{plain(brief.text)}</p>
					{:else if briefProblem}
						<p class="font-semibold">{t('ai.brief.error')} {@render problemText(briefProblem, true)}</p>
					{/if}
				</section>
			{/if}

			{#if canAdd}<WaitingPanel />{/if}
			{#if canView}<Proposals bind:open={proposals} />{/if}
		</div>
	</div>
	{#if canAsk}
		<History
			bind:open={historyOpen}
			current={command.conversation}
			busy={command.sending || reading}
			onopen={openSaved}
			oncarry={carryOn}
			onnew={newChat}
			ondeleted={forgotten}
		/>
	{/if}
{/if}
