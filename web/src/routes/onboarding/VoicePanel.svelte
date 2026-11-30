<script lang="ts">
	// Sign-up by voice: Vidhura's orb on a dark panel beside the sign-up form (above it on phones). Vidhura leads:
	// it asks one question at a time and calls the page's tools, which fill the real form, so each answer lands where
	// the person can see it. The person can tap the form to change anything, mute, or switch to typing at any time.
	import { onDestroy, onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import Orb, { type OrbState } from '#lib/focus/Orb.svelte';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { SignupVoice, VoiceError, type ServerEvent } from './voice.ts';

	export type Review = { rows: { label: string; value: string }[] };
	export type Ended = 'typing' | 'done' | 'mic_blocked' | 'unsupported' | 'unavailable' | 'throttled' | 'lost' | 'time';
	type Tool = (args: Record<string, unknown>) => unknown | Promise<unknown>;

	let {
		tools,
		review = null,
		done = false,
		stepText = '',
		onyes,
		onchange,
		onend
	}: {
		/** The page's sign-up tools, by name. Each returns what is filled now and what is still missing. */
		tools: Record<string, Tool>;
		/** Everything, read back before creating (null until Vidhura asks "Shall I set it up?"). */
		review?: Review | null;
		/** The business is made: let Vidhura finish its line, then hang up. */
		done?: boolean;
		stepText?: string;
		/** The review card's "Yes, set it up": the same as a spoken yes. Returns what the create tool returns. */
		onyes: () => Promise<unknown>;
		/** The review card's "Change something". */
		onchange: () => void;
		/** Voice ended; `retryAfter` (seconds) when it was started too soon after the last time. */
		onend: (why: Ended, retryAfter?: number) => void;
	} = $props();

	const HARMLESS = new Set(['response_cancel_not_active', 'conversation_already_has_active_response', 'input_audio_buffer_commit_empty']);
	/** Tools that change the form show the orb "acting" while they run. */
	const QUIET = new Set(['review', 'go_to_step']);

	let phase = $state<'connecting' | 'listening' | 'thinking' | 'speaking' | 'acting'>('connecting');
	let line = $state('');
	let heard = $state('');
	let muted = $state(false);
	let tapping = $state(false);
	let link: SignupVoice | null = null;
	let ctx: AudioContext | null = null;
	let alive = true;
	let lineResponse = '';
	let speaking = false;
	let retried = false;
	let ending = false;
	/** After the business is made: the reply that says goodbye, and whether it has finished. */
	let byeId = '';
	let byeDone = false;
	let capTimer: ReturnType<typeof setTimeout> | undefined;
	let endTimer: ReturnType<typeof setTimeout> | undefined;
	/** The tool calls of each reply, so the next reply waits for their results. */
	const jobs = new Map<string, Promise<unknown>[]>();

	const still = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
	const orbMode = $derived<OrbState>(phase === 'connecting' ? 'thinking' : muted && phase === 'listening' ? 'idle' : phase);
	const status = $derived(
		phase === 'connecting'
			? t('onb.voice.connecting')
			: muted
				? t('onb.voice.muted')
				: phase === 'listening'
					? t('onb.voice.listening')
					: phase === 'speaking'
						? t('onb.voice.speaking')
						: phase === 'acting'
							? t('onb.voice.filling')
							: t('onb.voice.thinking')
	);

	const str = (v: unknown) => (typeof v === 'string' ? v : '');
	const obj = (v: unknown): Record<string, unknown> => (v && typeof v === 'object' ? (v as Record<string, unknown>) : {});

	function level(): number {
		if (!link) return 0;
		return phase === 'speaking' ? link.voiceLevel() : phase === 'listening' && !muted ? link.micLevel() : 0;
	}

	onMount(() => {
		void start();
	});

	onDestroy(() => {
		alive = false;
		clearTimeout(capTimer);
		clearTimeout(endTimer);
		link?.close();
		link = null;
		ctx?.close().catch(() => {});
	});

	async function start() {
		try {
			ctx = new AudioContext();
			if (ctx.state === 'suspended') await ctx.resume().catch(() => {});
		} catch {
			ctx = null;
		}
		const voice = new SignupVoice(onEvent, () => end('lost'));
		link = voice;
		try {
			await voice.connect(i18n.lang, ctx);
		} catch (e) {
			if (!alive) return;
			const kind = e instanceof VoiceError ? e.kind : 'network';
			link = null;
			onend(kind === 'network' ? 'unavailable' : kind, e instanceof VoiceError ? e.retryAfter : 0);
			return;
		}
		if (!alive) return voice.close();
		phase = 'thinking';
		// Vidhura speaks first: the greeting and the first question.
		voice.send({ type: 'response.create' });
		capTimer = setTimeout(() => end('time'), voice.maxSeconds * 1000);
	}

	function end(why: Ended) {
		if (!alive) return;
		alive = false;
		clearTimeout(capTimer);
		clearTimeout(endTimer);
		link?.close();
		link = null;
		onend(why);
	}

	// The business is made: Vidhura says it's ready, then the call ends (or after a while, if it stays quiet).
	$effect(() => {
		if (!done || ending) return;
		ending = true;
		endTimer = setTimeout(() => end('done'), 12_000);
	});

	export function toggleMute() {
		muted = !muted;
		link?.setMuted(muted);
	}

	/** Tap the orb: stop Vidhura mid-sentence, or unmute. */
	function tapOrb() {
		if (ctx?.state === 'suspended') ctx.resume().catch(() => {});
		if (muted) return toggleMute();
		if (link && (phase === 'speaking' || phase === 'thinking')) {
			link.send({ type: 'response.cancel' });
			link.send({ type: 'output_audio_buffer.clear' });
			speaking = false;
			phase = 'listening';
		}
	}

	async function tapYes() {
		if (tapping || !link) return;
		tapping = true;
		link.send({ type: 'response.cancel' });
		link.send({ type: 'output_audio_buffer.clear' });
		phase = 'acting';
		try {
			const out = obj(await onyes());
			const made = str(out.status) === 'created';
			link?.note(
				made
					? `The person tapped "Yes, set it up" on the screen and the business "${str(out.business)}" was created. Say in one short sentence that it's ready, and goodbye. Don't call create_business.`
					: `The person tapped "Yes, set it up" but it didn't work: ${str(out.error) || 'unknown problem'}. Say what's needed in one short sentence.`
			);
		} finally {
			tapping = false;
		}
	}

	function tapChange() {
		onchange();
		link?.send({ type: 'response.cancel' });
		link?.send({ type: 'output_audio_buffer.clear' });
		link?.note('The person tapped "Change something" on the screen. Ask what they would like to change.');
	}

	function onEvent(event: ServerEvent) {
		if (!alive) return;
		switch (event.type) {
			case 'input_audio_buffer.speech_started':
				heard = '';
				speaking = false;
				retried = false;
				phase = 'listening';
				break;
			case 'input_audio_buffer.speech_stopped':
				phase = 'thinking';
				break;
			case 'conversation.item.input_audio_transcription.delta':
				heard += str(event.delta);
				break;
			case 'conversation.item.input_audio_transcription.completed': {
				const words = str(event.transcript).trim();
				if (words) heard = words;
				break;
			}
			case 'response.created':
				if (done && !byeId) byeId = str(obj(event.response).id);
				if (phase !== 'speaking' && phase !== 'acting') phase = 'thinking';
				break;
			case 'response.output_audio_transcript.delta':
			case 'response.audio_transcript.delta': {
				const id = str(event.response_id);
				if (id !== lineResponse) {
					lineResponse = id;
					line = '';
				}
				line += str(event.delta);
				phase = 'speaking';
				break;
			}
			case 'response.output_audio_transcript.done':
			case 'response.audio_transcript.done': {
				const words = str(event.transcript);
				if (words) line = words;
				break;
			}
			case 'output_audio_buffer.started':
				speaking = true;
				phase = 'speaking';
				break;
			case 'output_audio_buffer.stopped':
			case 'output_audio_buffer.cleared':
				speaking = false;
				if (phase === 'speaking') phase = 'listening';
				// Hang up once the goodbye (the first reply after the business was made) has been heard to the end.
				if (byeDone && event.type === 'output_audio_buffer.stopped') {
					clearTimeout(endTimer);
					endTimer = setTimeout(() => end('done'), 600);
				}
				break;
			case 'response.function_call_arguments.done':
				runTool(event);
				break;
			case 'response.done':
				void replyDone(event);
				break;
			case 'error': {
				const error = obj(event.error);
				const code = str(error.code);
				if (HARMLESS.has(code)) break;
				console.warn('Sign-up voice: error', code, str(error.message));
				if (code === 'session_expired' || str(error.type) === 'server_error') end('lost');
				break;
			}
		}
	}

	/** Vidhura asked for a tool: the page fills the form, and the result goes back on the same call. */
	function runTool(event: ServerEvent) {
		const callId = str(event.call_id);
		const name = str(event.name);
		const responseId = str(event.response_id);
		if (!callId || !name) return;
		const call = link;
		if (!QUIET.has(name)) phase = 'acting';
		const job = (async () => {
			let output: unknown;
			const tool = tools[name];
			try {
				const args = obj(JSON.parse(str(event.arguments) || '{}'));
				output = tool ? await tool(args) : { error: `No tool called ${name}.` };
			} catch (e) {
				output = { error: e instanceof Error ? e.message : "That didn't work.", note: 'Say so in one short sentence and ask again.' };
			}
			if (call && call === link) {
				call.send({ type: 'conversation.item.create', item: { type: 'function_call_output', call_id: callId, output: JSON.stringify(output ?? {}) } });
			}
		})();
		jobs.set(responseId, [...(jobs.get(responseId) ?? []), job]);
	}

	/** Meter one reply (the platform pays for sign-up). A server that's briefly away gets two more tries. */
	function meter(usage: Record<string, unknown>, tries: number) {
		const again = () => {
			if (tries > 0) setTimeout(() => meter(usage, tries - 1), 2000);
		};
		api
			.POST('/api/ai/realtime/onboarding-usage/', { body: { usage } })
			.then(({ data, response }) => {
				if (data?.stop) end('time');
				else if (response.status >= 500) again();
			})
			.catch(again);
	}

	/** A reply finished: meter it; if it called tools, ask for the next reply once their results are in. */
	async function replyDone(event: ServerEvent) {
		const response = obj(event.response);
		const id = str(response.id);
		const usage = obj(response.usage);
		if (Object.keys(usage).length) meter(usage, 2);
		if (byeId && id === byeId) {
			byeDone = true;
			clearTimeout(endTimer);
			endTimer = setTimeout(() => {
				if (!speaking) end('done');
				else endTimer = setTimeout(() => end('done'), 10_000); // the voice's own "stopped" ends it sooner
			}, 1500);
		}
		const call = link;
		const mine = jobs.get(id);
		if (mine?.length) {
			jobs.delete(id);
			await Promise.allSettled(mine);
			if (call && call === link && alive) call.send({ type: 'response.create' });
			return;
		}
		if (str(response.status) === 'failed' && !retried && call) {
			retried = true;
			call.send({ type: 'response.create' });
			return;
		}
		if (!speaking && (phase === 'thinking' || phase === 'speaking' || phase === 'acting')) phase = 'listening';
	}
</script>

<section class="vp" class:has-review={!!review} aria-label={t('onb.voice.panel')}>
	<div class="vp-top">
		<p class="vp-eyebrow">{t('onb.voice.eyebrow')}{#if stepText}<span class="vp-step">&nbsp;· {stepText}</span>{/if}</p>
		<button type="button" class="vp-icon" onclick={() => end('typing')} aria-label={t('onb.voice.to_typing')} title={t('onb.voice.to_typing')}>
			<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg>
		</button>
	</div>

	<!-- Phones: the orb beside the words, so the form below stays in view. Wide screens: the orb above, centred. -->
	<div class="vp-body">
		<button type="button" class="vp-orb" onclick={tapOrb} aria-label={phase === 'speaking' ? t('onb.voice.interrupt') : status}>
			<Orb mode={orbMode} {level} {still} />
		</button>
		<div class="vp-words">
			<p class="vp-status" role="status">{status}</p>
			<p class="vp-caption" aria-live="polite">{line || (phase === 'connecting' ? t('onb.voice.hello') : '')}</p>
			{#if heard}
				<p class="vp-heard"><span class="vp-heard-label">{t('onb.voice.you_said')}</span> {heard}</p>
			{/if}
		</div>
	</div>

	{#if review}
		<div class="vp-card">
			<p class="vp-eyebrow">{t('onb.voice.review')}</p>
			<dl class="vp-rows">
				{#each review.rows as row (row.label)}
					<div class="vp-row"><dt>{row.label}</dt><dd>{row.value}</dd></div>
				{/each}
			</dl>
			<div class="vp-actions">
				<button type="button" class="vp-yes" onclick={tapYes} disabled={tapping}>
					{#if tapping}<span class="vp-spin" aria-hidden="true"></span>{/if}
					{t('onb.voice.yes')}
				</button>
				<button type="button" class="vp-no" onclick={tapChange} disabled={tapping}>{t('onb.voice.change')}</button>
			</div>
		</div>
	{/if}

	<div class="vp-foot">
		<button type="button" class="vp-ctrl" aria-pressed={muted} onclick={toggleMute} disabled={phase === 'connecting'}>
			{#if muted}
				<svg viewBox="0 0 24 24" class="size-[1.125rem]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
					><path d="M9 9v2a3 3 0 0 0 5.1 2.1M15 9.4V6a3 3 0 0 0-5.7-1.3M18 11a6 6 0 0 1-.8 3M6 11a6 6 0 0 0 9.4 4.9M12 17v3M4 4l16 16" /></svg
				>
				{t('onb.voice.unmute')}
			{:else}
				<svg viewBox="0 0 24 24" class="size-[1.125rem]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
					><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M6 11a6 6 0 0 0 12 0M12 17v3" /></svg
				>
				{t('onb.voice.mute')}
			{/if}
		</button>
		<button type="button" class="vp-ctrl" onclick={() => end('typing')}>
			<svg viewBox="0 0 24 24" class="size-[1.125rem]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
				><path d="M4 20h4L19 9a2.1 2.1 0 0 0-3-3L5 17v3ZM14 7l3 3" /></svg
			>
			{t('onb.voice.to_typing')}
		</button>
	</div>
	<p class="vp-hint">{t('onb.voice.tap_hint')}</p>
</section>

<style>
	/* The dark Focus look: warm charcoal, the brand's red-orange and amber, white text (WCAG AA on the panel). */
	.vp {
		--vp-ink-2: #ece8e3;
		--vp-mute: #bdb6ad;
		--vp-faint: #8f877d;
		--vp-amber: #ffa24c;
		position: relative;
		display: flex;
		flex-direction: column;
		min-width: 0;
		color: #fff;
		border-radius: 1.5rem;
		padding: 0.5rem 1rem 0.875rem;
		background:
			radial-gradient(120% 70% at 30% 0%, rgb(255 120 60 / 0.09), transparent 60%),
			radial-gradient(90% 60% at 50% 110%, rgb(227 46 18 / 0.12), transparent 65%),
			linear-gradient(180deg, #1b1815 0%, #141210 55%, #100e0c 100%);
		box-shadow: 0 24px 50px -28px rgb(28 25 23 / 0.6);
		overflow: hidden;
	}
	.vp :focus-visible {
		outline: 2px solid var(--vp-amber);
		outline-offset: 3px;
	}
	.vp-top {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem;
	}
	.vp-eyebrow {
		min-width: 0;
		font-size: 0.75rem;
		font-weight: 600;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--vp-mute);
	}
	.vp-step {
		letter-spacing: 0.02em;
		text-transform: none;
		font-weight: 500;
	}
	:global(:lang(hi)) .vp-eyebrow,
	:global(:lang(kn)) .vp-eyebrow,
	:global(:lang(te)) .vp-eyebrow {
		letter-spacing: 0.02em;
		font-size: 0.8125rem;
	}
	.vp-icon {
		display: grid;
		flex: none;
		place-items: center;
		width: 2.75rem;
		height: 2.75rem;
		margin-right: -0.625rem;
		border-radius: 9999px;
		color: var(--vp-mute);
		transition:
			background-color 0.15s,
			color 0.15s;
	}
	.vp-icon:hover {
		background: rgb(255 255 255 / 0.08);
		color: #fff;
	}
	.vp-body {
		display: flex;
		align-items: center;
		gap: 0.625rem;
		min-width: 0;
	}
	.vp-orb {
		flex: none;
		width: 6rem;
		height: 6rem;
		margin: -0.5rem -0.25rem -0.5rem -0.75rem;
		border-radius: 9999px;
		cursor: pointer;
		touch-action: manipulation;
	}
	.vp-words {
		min-width: 0;
		flex: 1 1 auto;
	}
	.vp-status {
		font-size: 0.8125rem;
		font-weight: 600;
		color: var(--vp-amber);
	}
	.vp-caption {
		margin-top: 0.2rem;
		min-height: 1.4em;
		font-size: 1rem;
		line-height: 1.4;
		font-weight: 500;
		letter-spacing: -0.01em;
		display: -webkit-box;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	:global(:lang(hi)) .vp-caption,
	:global(:lang(kn)) .vp-caption,
	:global(:lang(te)) .vp-caption {
		line-height: 1.5;
		letter-spacing: 0;
	}
	.vp-heard {
		margin-top: 0.35rem;
		font-size: 0.8125rem;
		line-height: 1.4;
		color: var(--vp-ink-2);
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.vp-heard-label {
		color: var(--vp-mute);
	}
	.vp-card {
		margin-top: 0.75rem;
		padding: 0.875rem 1rem 1rem;
		border-radius: 1.25rem;
		background: linear-gradient(180deg, rgb(255 255 255 / 0.085), rgb(255 255 255 / 0.04));
		box-shadow:
			inset 0 0 0 1px rgb(255 255 255 / 0.09),
			inset 0 1px 0 rgb(255 255 255 / 0.08);
	}
	.vp-rows {
		margin-top: 0.5rem;
		display: grid;
		gap: 0.3rem;
		font-size: 0.875rem;
	}
	.vp-row {
		display: grid;
		grid-template-columns: minmax(5.5rem, auto) minmax(0, 1fr);
		gap: 0.75rem;
	}
	.vp-row dt {
		color: var(--vp-mute);
	}
	.vp-row dd {
		color: #fff;
		overflow-wrap: anywhere;
	}
	.vp-actions {
		margin-top: 0.875rem;
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(8.75rem, 1fr));
		gap: 0.5rem;
	}
	.vp-yes,
	.vp-no {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: 0.5rem;
		min-height: 2.875rem;
		padding: 0 0.75rem;
		border-radius: 0.875rem;
		font-size: 0.9375rem;
		font-weight: 650;
		white-space: nowrap;
		color: #fff;
		transition:
			transform 0.12s,
			filter 0.15s,
			background-color 0.15s;
	}
	.vp-yes {
		background: linear-gradient(180deg, #e9431b, #c9280f);
		box-shadow:
			inset 0 1px 0 rgb(255 255 255 / 0.22),
			0 10px 28px -10px rgb(227 46 18 / 0.75);
	}
	.vp-yes:hover {
		filter: brightness(1.08);
	}
	.vp-no {
		background: rgb(255 255 255 / 0.08);
		box-shadow: inset 0 0 0 1px rgb(255 255 255 / 0.16);
	}
	.vp-no:hover {
		background: rgb(255 255 255 / 0.13);
	}
	.vp-yes:active,
	.vp-no:active {
		transform: scale(0.98);
	}
	.vp-yes:disabled,
	.vp-no:disabled {
		opacity: 0.6;
	}
	.vp-spin {
		width: 1rem;
		height: 1rem;
		border-radius: 9999px;
		border: 2px solid rgb(255 255 255 / 0.35);
		border-right-color: transparent;
		animation: vp-spin 0.8s linear infinite;
	}
	@keyframes vp-spin {
		to {
			transform: rotate(360deg);
		}
	}
	.vp-foot {
		margin-top: 0.75rem;
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
	}
	.vp-ctrl {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: 0.45rem;
		min-height: 2.75rem;
		padding: 0 1rem;
		border-radius: 9999px;
		color: var(--vp-ink-2);
		background: rgb(255 255 255 / 0.06);
		box-shadow: inset 0 0 0 1px rgb(255 255 255 / 0.1);
		font-size: 0.875rem;
		font-weight: 560;
		transition:
			background-color 0.15s,
			color 0.15s;
	}
	.vp-ctrl:hover {
		background: rgb(255 255 255 / 0.11);
		color: #fff;
	}
	.vp-ctrl[aria-pressed='true'] {
		color: #fff;
		background: rgb(255 107 69 / 0.2);
		box-shadow: inset 0 0 0 1px rgb(255 107 69 / 0.45);
	}
	.vp-ctrl:disabled {
		opacity: 0.55;
	}
	.vp-hint {
		margin-top: 0.5rem;
		font-size: 0.75rem;
		color: var(--vp-faint);
	}

	/* Wide screens: a full-height column beside the form; the orb above the words, centred. */
	@media (min-width: 1024px) {
		/* In view while a long step (the tools) scrolls: as tall as the screen allows, never taller than the card. */
		.vp {
			position: sticky;
			top: 0;
			height: calc(100dvh - 7.5rem);
			max-height: 100%;
			overflow-y: auto;
			scrollbar-width: none;
			border-radius: 0;
			padding: 1.5rem 1.75rem 1.25rem;
			box-shadow: none;
		}
		.vp-body {
			flex: 1 1 auto;
			flex-direction: column;
			justify-content: center;
			gap: 0;
			text-align: center;
		}
		.vp-orb {
			width: clamp(13rem, 19vw, 17rem);
			height: clamp(13rem, 19vw, 17rem);
			margin: -1.5rem 0 -0.75rem;
			transition:
				width 0.6s cubic-bezier(0.22, 0.8, 0.2, 1),
				height 0.6s cubic-bezier(0.22, 0.8, 0.2, 1);
		}
		.vp-words {
			flex: none;
			width: 100%;
			max-width: 30rem;
		}
		.vp-caption {
			margin-top: 0.35rem;
			font-size: clamp(1.125rem, 0.95rem + 0.45vw, 1.375rem);
			text-wrap: balance;
			-webkit-line-clamp: 6;
			line-clamp: 6;
		}
		.vp-heard {
			margin-top: 0.5rem;
			font-size: 0.9375rem;
		}
		/* The read-back card needs the room: the orb steps back and the words get shorter. */
		.has-review .vp-body {
			flex: none;
		}
		.has-review .vp-orb {
			width: 8.5rem;
			height: 8.5rem;
			margin: -0.75rem 0 -0.5rem;
		}
		.has-review .vp-caption {
			font-size: 1.0625rem;
			-webkit-line-clamp: 3;
			line-clamp: 3;
		}
		.has-review .vp-heard {
			display: none;
		}
		.vp-card {
			margin-top: 1rem;
		}
		.vp-foot {
			margin-top: auto;
			padding-top: 1rem;
			justify-content: center;
		}
		.vp-hint {
			text-align: center;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.vp-spin {
			animation: none;
		}
		.vp-orb {
			transition: none;
		}
	}
</style>
