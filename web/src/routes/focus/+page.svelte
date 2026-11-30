<script lang="ts">
	import '#lib/focus/focus.css';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onDestroy, onMount, tick } from 'svelte';
	import { cubicOut } from 'svelte/easing';
	import { fade, fly } from 'svelte/transition';
	import { handBill, SELL_HREF } from '#lib/ai/bill.ts';
	import { flushMessages } from '#lib/ai/history.ts';
	import { costText } from '#lib/ai/shared.ts';
	import { isAppPath, navItemFor } from '#lib/ai/command.svelte.ts';
	import Camera from '#lib/focus/Camera.svelte';
	import CardView from '#lib/focus/CardView.svelte';
	import WorkflowCard from '#lib/focus/cards/WorkflowCard.svelte';
	import Orb from '#lib/focus/Orb.svelte';
	import { FocusSession } from '#lib/focus/session.svelte.ts';
	import { cardTitle } from '#lib/focus/titles.ts';
	import type { FocusCard } from '#lib/focus/types.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Mark from '#lib/ui/Mark.svelte';

	// Focus mode: Vidhura without the dashboard. A full-screen dark stage with the orb in the middle; the person talks,
	// Vidhura answers aloud, and what it found (sales, a bill, stock, what needs them) appears beside the orb and goes
	// again. No menu: just the conversation, and an exit back to the screen they came from.

	type Boot = 'loading' | 'ready' | 'failed' | 'no_access';
	let boot = $state<Boot>('loading');
	const session = new FocusSession();

	/** Where ✕ goes: the screen Focus was opened from (?from=/app/sell), else Home. */
	const back = $derived.by(() => {
		const from = page.url.searchParams.get('from');
		return isAppPath(from) && !from.includes('//') ? from : '/app';
	});

	let still = $state(false);
	let coarse = $state(false);
	let typed = $state('');
	let inputEl = $state<HTMLInputElement>();
	let now = $state(Date.now());

	async function start() {
		boot = 'loading';
		const me = app.me ?? (await app.loadMe());
		if (!me) return goto('/login?next=/focus', { replace: true });
		if (!me.businesses.length) return goto('/onboarding', { replace: true });
		const id = app.tenantId ?? app.initialTenant();
		let ok = !!id && (app.session?.tenant.id === id || (await app.selectTenant(id!)));
		if (!ok && me.businesses[0] && me.businesses[0].id !== id) ok = await app.selectTenant(me.businesses[0].id);
		if (!ok) return void (boot = 'failed');
		if (!app.can('ai.chat.use')) return void (boot = 'no_access');
		boot = 'ready';
		// Opened by a tap in the app: voice can start at once. Opened directly: wait for a tap on the orb.
		const activation = (navigator as Navigator & { userActivation?: { hasBeenActive: boolean } }).userActivation;
		await session.open({
			name: (me.user.name ?? '').trim().split(/\s+/)[0] ?? '',
			location: app.location,
			canSound: activation ? activation.hasBeenActive : true,
			// A reload carries on the same visit for this business and person (cards back, no second greeting).
			owner: `${app.session?.tenant.id ?? id}:${me.user.id}`
		});
	}

	onMount(() => {
		still = matchMedia('(prefers-reduced-motion: reduce)').matches;
		coarse = matchMedia('(pointer: coarse)').matches;
		void start();
		const timer = setInterval(() => {
			now = Date.now();
			session.tick(now);
		}, 5000);
		return () => clearInterval(timer);
	});

	onDestroy(() => session.destroy());

	/** Exit: the visit is over (the next one opens with a greeting). */
	/** History: what was said here and on Ask Vidhura. Focus stops (saved, the call ended) and the list opens. */
	async function openHistory() {
		session.stopForScreen();
		await flushMessages();
		goto('/app/ai?history=1');
	}

	function exit() {
		session.leave();
		goto(back);
	}

	/** Leave Focus for a screen of the app (an "Open" link on a card). */
	function openScreen(href: string) {
		if (!isAppPath(href)) return;
		session.destroy();
		goto(href);
	}

	function openSell(card: FocusCard) {
		if (card.kind !== 'order') return;
		handBill(card.bill);
		openScreen(SELL_HREF);
	}

	async function showTyping() {
		session.openTyping();
		await tick();
		inputEl?.focus();
	}

	function submit(event: SubmitEvent) {
		event.preventDefault();
		const text = typed.trim();
		if (!text) return;
		typed = '';
		session.submit(text);
	}

	function onKey(event: KeyboardEvent) {
		if (boot !== 'ready' || event.isComposing) return;
		const target = event.target as HTMLElement | null;
		const inField = !!target?.closest('input, textarea, [contenteditable="true"]');
		if (event.key === 'Escape') {
			if (inField && session.typing) {
				session.closeTyping();
				(target as HTMLElement).blur();
			} else exit();
			return;
		}
		if (event.code === 'Space' && !inField && !target?.closest('button, a')) {
			event.preventDefault();
			if (!event.repeat) session.tap();
		}
	}

	// ---- What the screen says ----

	const focus = $derived(session.focus);
	const earlier = $derived(session.earlier);
	const hasCard = $derived(!!focus);
	const words = $derived(session.line ? session.line.split(/\s+/).filter(Boolean) : []);
	const lit = $derived(Math.ceil(words.length * session.spoken));
	const showHeard = $derived(!!session.heard && (session.phase === 'thinking' || session.phase === 'transcribing' || session.phase === 'speaking'));

	const hint = $derived.by(() => {
		if (session.needsTap) return t('focus.hint.begin');
		if (session.connecting) return t('focus.hint.connecting');
		if (session.rest === 'ended') return t('focus.hint.ended');
		if (session.rest === 'quiet') return t('focus.hint.rest');
		if (session.paused) return session.engine === 'live' ? t('focus.hint.muted') : t('focus.hint.paused');
		// A bill's QR is up: the customer pays; the screen closes the bill by itself.
		if (session.upiWaiting && (session.phase === 'listening' || session.phase === 'idle')) {
			return session.upiWaiting.upi?.sandbox ? t('focus.hint.upi_test') : t('focus.hint.upi');
		}
		switch (session.phase) {
			case 'listening':
				if (session.draftsNeedCheck) return t('focus.hint.check_drafts');
				return session.awaitingAnswer ? t('focus.hint.confirm') : session.engine === 'live' ? t('focus.hint.live') : t('focus.hint.listening');
			case 'transcribing':
				return t('focus.hint.understanding');
			case 'thinking':
				return session.slow ? t('focus.hint.looking') : t('focus.hint.thinking');
			case 'speaking':
				return t('focus.hint.speaking');
			default:
				return coarse ? t('focus.hint.idle_touch') : t('focus.hint.idle');
		}
	});

	const orbLabel = $derived.by(() => {
		if (session.needsTap) return t('focus.orb.begin');
		if (session.engine === 'live') {
			if (session.rest === 'ended' || session.rest === 'quiet') return t('focus.orb.reconnect');
			if (session.muted) return t('focus.orb.unmute');
			return session.phase === 'speaking' ? t('focus.orb.interrupt') : t('focus.orb.live');
		}
		if (session.phase === 'speaking') return t('focus.orb.interrupt');
		if (session.phase === 'listening') return t('focus.orb.stop');
		if (session.phase === 'thinking' || session.phase === 'transcribing') return t('focus.orb.wait');
		return t('focus.orb.start');
	});

	const PROBLEM_KEYS: Record<string, string> = {
		unavailable: 'focus.err.unavailable',
		no_credits: 'focus.err.no_credits',
		network: 'focus.err.network',
		other: 'focus.err.other',
		mic_blocked: 'focus.err.mic_blocked',
		no_mic: 'focus.err.no_mic',
		voice: 'focus.err.voice',
		voice_down: 'focus.err.voice_down',
		voice_credits: 'focus.err.voice_credits'
	};
	const problemText = $derived(session.problem ? t(PROBLEM_KEYS[session.problem.kind] ?? 'focus.err.other') : '');
	const canTopUp = $derived(app.can('business.credits.view'));

	const navItems = $derived(app.session?.nav.flatMap((g) => g.items) ?? []);
	function screenName(href: string): string {
		const item = navItemFor(navItems, href.split(/[?#]/)[0]);
		return item ? t('focus.open_screen', { screen: navLabel(item, app.template) }) : t('focus.open_screen_plain');
	}

	/** Earlier cards fade as they age (4 minutes), and go. */
	const ageOpacity = (at: number) => Math.max(0.45, 1 - (now - at) / 240_000);

	const flyIn = $derived(still ? { duration: 0 } : { y: 36, duration: 560, easing: cubicOut, opacity: 0 });
	const flyOut = $derived(still ? { duration: 0 } : { y: -14, duration: 240, opacity: 0 });
</script>

<svelte:head>
	<title>{t('focus.title')} · {t('app.name')}</title>
	<meta name="theme-color" content="#141210" />
</svelte:head>

<svelte:window onkeydown={onKey} />

<div class="focus-root">
	<!-- Top: the Vidhura mark and the business; leave at the right. Nothing else. -->
	<header
		class="absolute inset-x-0 top-0 z-20 flex items-center justify-between gap-3 pt-[calc(0.75rem+env(safe-area-inset-top))] pr-[calc(0.75rem+env(safe-area-inset-right))] pl-[calc(1rem+env(safe-area-inset-left))] sm:pr-5 sm:pl-6"
	>
		<div class="flex min-w-0 items-center gap-2.5">
			<Mark size={22} />
			<p class="min-w-0 truncate text-[0.9375rem] leading-tight">
				<span class="font-semibold text-white">{t('app.name')}</span>
				{#if app.session}<span class="text-[var(--focus-mute)]"> · {app.session.tenant.name}</span>{/if}
			</p>
		</div>
		<div class="flex shrink-0 items-center gap-1">
			<!-- Past conversations (Focus visits and Ask Vidhura), on the Ask Vidhura page. -->
			<button class="focus-ctrl h-10 px-3 text-sm" onclick={openHistory} aria-label={t('focus.history')} title={t('focus.history_hint')}>
				<svg viewBox="0 0 24 24" class="size-[1.15rem]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
					><circle cx="12" cy="12" r="8.25" /><path d="M12 7.5V12l3 2" /></svg
				>
				<span class="hidden sm:inline">{t('focus.history')}</span>
			</button>
			<button class="focus-icon-btn shrink-0" onclick={exit} aria-label={t('focus.exit')} title={`${t('focus.exit')} (Esc)`}>
				<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
					><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg
				>
			</button>
		</div>
	</header>

	{#if boot === 'ready'}
		<main class="focus-stage {hasCard ? 'has-card' : ''}">
			<!-- The orb, what Vidhura is saying, and what the person said. -->
			<section class="focus-orb-col {words.length > 45 ? 'is-xlong' : words.length > 24 ? 'is-long' : ''}" aria-label={t('focus.title')}>
				<button class="focus-orb" onclick={() => session.tap()} aria-label={orbLabel} title={orbLabel} data-orb={session.orb}>
					<Orb mode={session.orb} level={session.level} {still} />
				</button>

				<div class="flex w-full flex-col items-center px-1">
					<p class="min-h-[1.5rem] max-w-[36rem] text-[0.9375rem] leading-snug text-[var(--focus-mute)] transition-opacity duration-300 {showHeard ? 'opacity-100' : 'opacity-0'}">
						{#if session.heard}“{session.heard}”{/if}
					</p>
					<p class="focus-caption mt-2 text-white" aria-hidden="true">
						{#each words as word, i (i)}<span class="focus-word" style:opacity={i < lit ? 1 : 0.3}>{word}</span>{' '}{/each}
					</p>
					<!-- Screen readers get the whole line at once. -->
					<p class="sr-only" aria-live="polite">{session.spoken >= 1 ? session.line : ''}</p>
					<!-- What this reply used, quietly, once it has been said. -->
					<p class="mt-2 min-h-4 text-xs leading-4 text-[var(--focus-mute)] tabular opacity-80">
						{#if session.lineCost && session.line && session.spoken >= 1}<span transition:fade={{ duration: 200 }}>{costText(session.lineCost)}</span>{/if}
					</p>

					{#if session.navigate}
						{@const href = session.navigate}
						<button class="focus-ctrl mt-4 px-4" onclick={() => openScreen(href)} transition:fade={{ duration: 200 }}>
							{screenName(href)}
							<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
								><path d="M7 13l6-6M8 7h5v5" /></svg
							>
						</button>
					{/if}

					{#if problemText}
						<div class="mt-4 flex max-w-[34rem] flex-wrap items-center justify-center gap-x-3 gap-y-1" role="status" transition:fade={{ duration: 200 }}>
							<p class="text-sm text-[var(--focus-ink-2)]">{problemText}</p>
							{#if session.problem?.kind === 'no_credits' && canTopUp}
								<button class="focus-link" onclick={() => openScreen('/app/settings/credits')}>{t('focus.top_up')}</button>
							{:else if session.problem?.retry}
								<button class="focus-link" onclick={() => session.retry()}>{t('focus.try_again')}</button>
							{/if}
						</div>
					{/if}

					{#if !focus && earlier.length}
						<div class="mt-5 flex max-w-full flex-wrap justify-center gap-2" transition:fade={{ duration: 200 }}>
							{#each earlier as card (card.id)}
								<button class="focus-pill" style:opacity={ageOpacity(card.at)} onclick={() => session.bring(card.id)} aria-label={t('focus.card.show', { title: cardTitle(card) })}>
									<span class="size-1.5 shrink-0 rounded-full bg-[var(--focus-amber)]" aria-hidden="true"></span>
									<span class="truncate">{cardTitle(card)}</span>
								</button>
							{/each}
						</div>
					{/if}
				</div>
			</section>

			<!-- What Vidhura found or offered: one card in front, earlier ones in a row above it. -->
			<section class="focus-card-col" aria-label={t('focus.cards')}>
				{#if focus}
					<div class="focus-card-scroll">
						<div class="focus-card-inner">
							{#if earlier.length}
								<div class="focus-pills mb-3" aria-label={t('focus.card.earlier')}>
									{#each earlier as card (card.id)}
										<button
											class="focus-pill shrink-0"
											style:opacity={ageOpacity(card.at) * 0.85}
											onclick={() => session.bring(card.id)}
											aria-label={t('focus.card.show', { title: cardTitle(card) })}
										>
											<span class="size-1.5 shrink-0 rounded-full bg-[var(--focus-amber)]" aria-hidden="true"></span>
											<span class="truncate">{cardTitle(card)}</span>
										</button>
									{/each}
								</div>
							{/if}
							<!-- The job under way: its steps, and the reminder for when it ends. -->
							{#if session.job}
								<div transition:fade={{ duration: 200 }}><WorkflowCard data={session.job} compact /></div>
							{/if}
							<div class="focus-stack">
								{#key focus.id}
									{@const card = focus}
									<div in:fly={flyIn} out:fly={flyOut}>
										<CardView
											{card}
											cardState={session.stateOf(card.id)}
											ondecide={(answer) => session.decide(answer, [card.id])}
											onopen={openScreen}
											onsell={() => openSell(card)}
											onupi={(what) => session.upiAction(card.id, what)}
											onsay={(text) => session.submit(text)}
											onclose={() => session.putAway(card.id)}
										/>
									</div>
								{/key}
							</div>
						</div>
					</div>
				{/if}
			</section>
		</main>

		<!-- The camera, while a bill or receipt photo is taken ("scan this bill"). -->
		<Camera {session} />

		<!-- Foot: pause (mute), end the live call, what is happening, and typing instead. -->
		<footer
			class="absolute inset-x-0 bottom-0 z-20 pt-3 pr-[calc(1rem+env(safe-area-inset-right))] pb-[calc(1rem+env(safe-area-inset-bottom))] pl-[calc(1rem+env(safe-area-inset-left))] sm:px-6"
		>
			<div class="mx-auto grid max-w-3xl grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2 sm:gap-3">
				<div class="flex items-center gap-2">
					{#if session.engine && !session.needsTap}
						<button
							class="focus-ctrl"
							aria-pressed={session.paused}
							onclick={() => session.togglePause()}
							aria-label={session.paused ? t('focus.resume') : t('focus.pause')}
							title={session.paused ? t('focus.resume') : t('focus.pause')}
							disabled={session.engine === 'live' && !session.live}
						>
							{#if session.paused}
								<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
									><rect x="9" y="3.5" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M4 4l16 16" /></svg
								>
							{:else}
								<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
									><rect x="9" y="3.5" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" /></svg
								>
							{/if}
						</button>
					{/if}
					{#if session.live && !(session.typing && coarse)}
						<button class="focus-ctrl px-3.5" onclick={() => session.end()} title={t('focus.end_hint')}>
							<span class="size-2 rounded-[2px] bg-[var(--focus-hot)]" aria-hidden="true"></span>
							<span class="hidden sm:inline">{t('focus.end')}</span><span class="sr-only sm:hidden">{t('focus.end')}</span>
						</button>
					{/if}
				</div>

				<div class="min-w-0">
					{#if session.typing}
						<form class="relative" onsubmit={submit} transition:fade={{ duration: 150 }}>
							<label for="focus-type" class="sr-only">{t('focus.placeholder')}</label>
							<input
								id="focus-type"
								bind:this={inputEl}
								bind:value={typed}
								class="focus-input"
								placeholder={t('focus.placeholder')}
								autocomplete="off"
								enterkeyhint="send"
							/>
							<button
								type="submit"
								class="absolute top-0 right-0 grid size-11 place-items-center rounded-full text-[var(--focus-amber)] disabled:text-[var(--focus-faint)]"
								disabled={!typed.trim()}
								aria-label={t('focus.send')}
							>
								<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
									><path d="M5 12h13M13 6l6 6-6 6" /></svg
								>
							</button>
						</form>
					{:else}
						<p class="line-clamp-2 text-center text-[0.8125rem] leading-snug text-balance text-[var(--focus-mute)] sm:text-sm" role="status">{hint}</p>
					{/if}
				</div>

				<div class="flex justify-end">
					{#if session.typing && !session.micBlocked && session.problem?.kind !== 'no_mic'}
						<button class="focus-ctrl" onclick={() => session.closeTyping()} aria-label={t('focus.type_close')} title={t('focus.type_close')}>
							<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
								><rect x="9" y="3.5" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" /></svg
							>
						</button>
					{:else if !session.typing}
						<button class="focus-ctrl" onclick={showTyping} aria-label={t('focus.type')} title={t('focus.type')}>
							<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
								><rect x="2.75" y="6" width="18.5" height="12" rx="2.5" /><path d="M6.5 9.5h.01M10 9.5h.01M13.5 9.5h.01M17 9.5h.01M7 14.5h10" /></svg
							>
						</button>
					{/if}
				</div>
			</div>
		</footer>
	{:else if boot === 'loading'}
		<div class="absolute inset-0 grid place-items-center" role="status">
			<div class="flex flex-col items-center gap-5">
				<div class="size-40 opacity-80"><Orb mode="thinking" {still} /></div>
				<p class="text-sm text-[var(--focus-mute)]">{t('focus.loading')}</p>
			</div>
		</div>
	{:else}
		<div class="absolute inset-0 grid place-items-center px-6 text-center" role="alert">
			<div class="max-w-sm">
				<p class="text-lg leading-snug text-white">{boot === 'no_access' ? t('focus.no_access') : t('focus.failed')}</p>
				<div class="mt-5 flex justify-center gap-3">
					{#if boot === 'failed'}<button class="focus-yes px-5" onclick={start}>{t('focus.retry')}</button>{/if}
					<button class="focus-no px-5" onclick={exit}>{t('focus.back')}</button>
				</div>
			</div>
		</div>
	{/if}
</div>
