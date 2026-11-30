<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount, untrack, type Snippet } from 'svelte';
	import { cubicOut } from 'svelte/easing';
	import { fade, fly } from 'svelte/transition';
	import AskButton from '#lib/ai/AskButton.svelte';
	import FocusButton from '#lib/focus/FocusButton.svelte';
	import { ASK_PATH, command, isOn } from '#lib/ai/command.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { navGroupLabel, navLabel, roleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import { IDLE_LOCK_MS, isCounter } from '#lib/counter.ts';
	import BusinessMark from '#lib/ui/BusinessMark.svelte';
	import LanguageSwitcher from '#lib/ui/LanguageSwitcher.svelte';
	import Mark from '#lib/ui/Mark.svelte';
	import NavIcon from '#lib/ui/NavIcon.svelte';
	import Switcher from '#lib/ui/Switcher.svelte';

	let { children }: { children: Snippet } = $props();
	let navOpen = $state(false);
	/** First load: who is signed in and which business to open. */
	let booting = $state(true);
	/** The business being opened from the switcher (its name, for "Opening …"). */
	let switching = $state<string | null>(null);
	let failed = $state(false);
	let switcherOpen = $state(false);
	let switcherAnchor = $state<HTMLElement | null>(null);
	let barButton = $state<HTMLElement | null>(null);

	const CHOOSE_PATH = '/app/choose';
	/** "Which business?" is a full screen of its own, without the menu. */
	const choosing = $derived(page.url.pathname === CHOOSE_PATH);
	const ready = $derived(!booting && switching === null && !!app.session && app.session.tenant.id === app.tenantId);

	function chooseAfter() {
		const here = `${page.url.pathname}${page.url.search}`;
		return goto(here === '/app' ? CHOOSE_PATH : `${CHOOSE_PATH}?next=${encodeURIComponent(here)}`, { replace: true });
	}

	let opening = false;
	/** Open a business: the one already open, the one this device remembers, or ask when there is a real choice. */
	async function open() {
		const me = app.me;
		if (!me || opening) return;
		opening = true;
		failed = false;
		try {
			const counter = isCounter() || app.session?.scope === 'pin';
			// Several businesses and none remembered on this device: ask which one.
			if (!app.tenantId && !counter && me.businesses.length > 1 && !app.rememberedTenant()) return void (await chooseAfter());
			const id = app.tenantId ?? app.initialTenant();
			let ok = !!id && (app.session?.tenant.id === id || (await app.selectTenant(id!)));
			if (!ok && me.businesses[0] && me.businesses[0].id !== id) ok = await app.selectTenant(me.businesses[0].id);
			// Someone who works at two outlets (but not all) says which one this device is at, once.
			if (ok && app.needsOutletChoice()) return void (await chooseAfter());
			failed = !ok;
		} finally {
			booting = false;
			opening = false;
		}
	}

	onMount(async () => {
		const me = app.me ?? (await app.loadMe());
		if (!me) return goto(`/login?next=${encodeURIComponent(page.url.pathname + page.url.search)}`, { replace: true });
		if (!me.businesses.length) return goto('/onboarding', { replace: true });
		if (choosing) booting = false;
		else await open();
	});

	// Leaving "Which business?" without picking (the back button): open the remembered business, or ask again.
	$effect(() => {
		if (!choosing && !booting && switching === null && !failed && !app.session) untrack(open);
	});

	async function switchBusiness(id: string, location?: string) {
		navOpen = false;
		switcherOpen = false;
		if (location !== undefined) app.rememberLocation(id, location);
		switching = app.me?.businesses.find((b) => b.id === id)?.name ?? '';
		failed = !(await app.selectTenant(id));
		await goto('/app');
		switching = null;
	}

	function openSwitcher(event: MouseEvent, fromDrawer = false) {
		// From the phone menu the menu closes first, and the sheet belongs to the top bar's button.
		switcherAnchor = fromDrawer ? barButton : (event.currentTarget as HTMLElement);
		navOpen = false;
		switcherOpen = true;
	}

	async function signOut() {
		// Leave the app first, then clear the session, so no page renders without one.
		await goto('/login', { replace: true });
		await app.signOut();
	}

	// Counter session: "switch person" goes back to the name tiles; the device stays linked.
	async function lock() {
		await goto('/counter', { replace: true });
		await app.signOut();
	}

	const isPin = $derived(app.session?.scope === 'pin');

	// A shared counter locks itself after 2 minutes without a touch.
	$effect(() => {
		// The customer screen faces the customer all day: it never locks itself.
		if (!isPin || page.url.pathname.startsWith('/app/display')) return;
		let timer = setTimeout(lock, IDLE_LOCK_MS);
		const reset = () => {
			clearTimeout(timer);
			timer = setTimeout(lock, IDLE_LOCK_MS);
		};
		const events = ['pointerdown', 'keydown', 'scroll'] as const;
		events.forEach((e) => window.addEventListener(e, reset, { passive: true }));
		return () => {
			clearTimeout(timer);
			events.forEach((e) => window.removeEventListener(e, reset));
		};
	});

	const trialDays = $derived(app.session?.tenant.trial_days_left ?? null);
	// "Ask Vidhura" (its own page) opens from every screen for people who may chat with the AI: the header button,
	// Ctrl/Cmd+K, and a round button on phones (not on the Ask page itself).
	const canAsk = $derived(ready && app.can('ai.chat.use'));
	const showAskFloating = $derived(canAsk && !isOn(page.url.pathname, ASK_PATH));
	// On phones the round button sits above Sell's bill bar, and above the catalogue's bulk bar while it shows.
	const askLift = $derived(
		isOn(page.url.pathname, '/app/sell') ? '6rem' : command.footBar ? `calc(${command.footBar}px + 0.75rem)` : '1rem'
	);

	// On phones the round Ask button steps aside while you scroll down (so it never sits on what you are reading) and comes
	// back when you scroll up, are near the top, or reach the end of the page (whose foot is padded to clear it).
	let askTucked = $state(false);
	$effect(() => {
		if (!showAskFloating) return;
		let last = window.scrollY;
		const onScroll = () => {
			const y = window.scrollY;
			const atEnd = window.innerHeight + y >= document.documentElement.scrollHeight - 24;
			if (atEnd || y < 80) askTucked = false;
			else if (y > last + 6) askTucked = true;
			else if (y < last - 6) askTucked = false;
			last = y;
		};
		window.addEventListener('scroll', onScroll, { passive: true });
		return () => {
			window.removeEventListener('scroll', onScroll);
			askTucked = false;
		};
	});

	function onAskKey(event: KeyboardEvent) {
		if (!canAsk || event.isComposing) return;
		if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && String(event.key).toLowerCase() === 'k') {
			event.preventDefault();
			command.show();
		}
		// Ctrl/Cmd+Shift+F: Focus mode (full-screen voice), remembering this screen for the way back.
		if ((event.ctrlKey || event.metaKey) && event.shiftKey && !event.altKey && String(event.key).toLowerCase() === 'f') {
			event.preventDefault();
			goto(`/focus?from=${encodeURIComponent(`${page.url.pathname}${page.url.search}`).replace(/%2F/gi, '/')}`);
		}
	}

	// Escape closes the phone menu; Ctrl/Cmd+K opens Ask.
	function onWindowKey(event: KeyboardEvent) {
		if (choosing) return;
		if (event.key === 'Escape' && navOpen) navOpen = false;
		onAskKey(event);
	}

	// The Ask conversation is kept while the app is open, for one person in one business.
	$effect(() => command.belongTo(`${app.me?.user.id ?? ''}:${app.session?.tenant.id ?? ''}`));

	const isActive = (href: string) =>
		href === '/app' ? page.url.pathname === '/app' : page.url.pathname === href || page.url.pathname.startsWith(`${href}/`);

	// View helpers only: initials for avatars, and the menu item for the screen that is open (shown in the header).
	const initials = (name: string) =>
		name
			.split(/\s+/)
			.filter((w) => /\p{L}/u.test(w))
			.slice(0, 2)
			.map((w) => [...w][0]?.toUpperCase() ?? '')
			.join('') || '·';
	const userName = $derived(app.me ? app.me.user.name || app.me.user.phone || '' : '');
	const roleName = $derived(app.session ? roleLabel(app.session.membership.role, app.template) : '');
	/** Where you are working: the outlet picked (or the only one), "All outlets", or nothing for a business without outlets. */
	const outletName = $derived(app.outlet?.name ?? (app.multiOutlet ? t('shell.all_outlets') : ''));
	const current = $derived(
		app.session?.nav
			.flatMap((g) => g.items)
			.filter((item) => isActive(item.href))
			.sort((a, b) => b.href.length - a.href.length)[0] ?? null
	);
	const still = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
</script>

{#snippet chevronDown(extra: string)}
	<svg viewBox="0 0 20 20" class={extra} fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
		><path d="m6 8 4 4 4-4" /></svg
	>
{/snippet}

<!-- The top bar on phones and tablets: "Morning Mist Café ▾ / Indiranagar". A counter's business and outlet are fixed. -->
{#snippet barTrigger()}
	{#if app.session}
		{#if isPin}
			<div class="flex min-w-0 items-center gap-2.5">
				<span class="hidden min-[400px]:contents"><BusinessMark template={app.template} size="sm" /></span>
				<p class="min-w-0 leading-tight">
					<span class="block truncate text-[0.9375rem] font-semibold">{app.session.tenant.name}</span>
					<span class="block truncate text-xs text-slate">{[outletName, t('shell.counter_session')].filter(Boolean).join(' · ')}</span>
				</p>
			</div>
		{:else}
			<button
				bind:this={barButton}
				class="flex min-h-11 max-w-full min-w-0 items-center gap-2.5 rounded-xl py-1 pr-2 pl-1 text-left transition hover:bg-surface active:bg-surface"
				aria-haspopup="dialog"
				aria-expanded={switcherOpen}
				onclick={(e) => openSwitcher(e)}
			>
				<!-- The kind-of-business tile shows from 400px up; on the narrowest phones the name gets the room. -->
				<span class="hidden min-[400px]:contents"><BusinessMark template={app.template} size="sm" /></span>
				<span class="min-w-0 leading-tight">
					<span class="flex min-w-0 items-center gap-1">
						<span class="truncate text-[0.9375rem] font-semibold">{app.session.tenant.name}</span>
						{@render chevronDown('size-4 shrink-0 text-slate')}
					</span>
					<span class="block truncate text-xs text-slate">{outletName || roleName}</span>
				</span>
				<span class="sr-only">{t('shell.switcher.open')}</span>
			</button>
		{/if}
	{/if}
{/snippet}

{#snippet sidebar(drawer: boolean)}
	<div class="flex items-center gap-3 px-5 pt-[calc(1.25rem+env(safe-area-inset-top))] pb-5">
		<Mark size={32} />
		<div class="min-w-0 flex-1">
			<p class="truncate text-[0.95rem] leading-tight font-bold tracking-[-0.01em]">{t('app.name')}</p>
			<p class="truncate text-xs text-slate">{t('app.by')}</p>
		</div>
		{#if drawer}
			<button
				class="-mr-2.5 grid size-11 place-items-center rounded-full text-slate transition hover:bg-surface hover:text-ink"
				onclick={() => (navOpen = false)}
				aria-label={t('common.close')}
			>
				<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"
					><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg
				>
			</button>
		{/if}
	</div>

	{#if app.me && app.session}
		<div class="px-3 pb-1">
			<p class="eyebrow mb-1.5 px-2 !text-nav-heading">{t('shell.business')}</p>
			<!-- The business card: tap it to switch business or outlet. A counter's card is fixed. -->
			{#if isPin}
				<div class="flex items-center gap-2.5 rounded-xl bg-paper p-2 pr-2.5 ring-1 ring-rule">
					<BusinessMark template={app.template} size="sm" />
					<span class="min-w-0 flex-1 leading-tight">
						<span class="block truncate text-sm font-semibold text-ink">{app.session.tenant.name}</span>
						<span class="block truncate text-xs text-slate">{[outletName, roleName].filter(Boolean).join(' · ')}</span>
					</span>
				</div>
			{:else}
				<button
					class="flex min-h-14 w-full items-center gap-2.5 rounded-xl bg-paper p-2 pr-2.5 text-left ring-1 ring-rule transition hover:bg-wash hover:ring-rule-2"
					aria-haspopup="dialog"
					aria-expanded={switcherOpen}
					onclick={(e) => openSwitcher(e, drawer)}
				>
					<BusinessMark template={app.template} size="sm" />
					<span class="min-w-0 flex-1 leading-tight">
						<span class="block truncate text-sm font-semibold text-ink">{app.session.tenant.name}</span>
						<span class="block truncate text-xs text-slate">{[roleName, outletName].filter(Boolean).join(' · ')}</span>
					</span>
					<svg
						viewBox="0 0 20 20"
						class="size-4 shrink-0 text-slate"
						fill="none"
						stroke="currentColor"
						stroke-width="1.5"
						stroke-linecap="round"
						stroke-linejoin="round"
						aria-hidden="true"><path d="m6.5 8 3.5-3.5L13.5 8M6.5 12l3.5 3.5 3.5-3.5" /></svg
					>
					<span class="sr-only">{t('shell.switcher.open')}</span>
				</button>
			{/if}
		</div>

		<nav class="flex-1 overflow-y-auto px-3 pb-6 [scrollbar-width:thin]" aria-label={t('shell.menu')}>
			{#each app.session.nav as group (group.key)}
				<p class="eyebrow mt-6 mb-1.5 px-2.5 !text-nav-heading">{navGroupLabel(group)}</p>
				<ul class="flex flex-col gap-0.5">
					{#each group.items as item (item.key)}
						{@const active = isActive(item.href)}
						<li>
							<a
								href={item.href}
								onclick={() => (navOpen = false)}
								class="group flex items-center gap-2.5 rounded-lg px-2.5 leading-snug transition
									{drawer ? 'min-h-11 py-2 text-[0.9375rem]' : 'min-h-9 py-1.5 text-sm'}
									{active
									? 'bg-surface font-semibold text-ink'
									: item.available
										? 'font-medium text-ink-2 hover:bg-wash hover:text-ink'
										: 'font-medium text-slate hover:bg-wash hover:text-ink-2'}"
								aria-current={active ? 'page' : undefined}
							>
								<NavIcon
									name={item.key}
									class="size-[1.125rem] shrink-0 transition {item.key === 'ai'
										? 'text-accent'
										: active
											? 'text-ink'
											: 'text-slate group-hover:text-ink-2'}"
								/>
								<span class="min-w-0 flex-1">{navLabel(item, app.template)}</span>
								{#if !item.available}<span
										class="rounded-md bg-wash px-1.5 py-0.5 text-[0.625rem] font-semibold tracking-wide text-slate uppercase ring-1 ring-rule"
										>{t('common.soon')}</span
									>{/if}
							</a>
						</li>
					{/each}
				</ul>
			{/each}
		</nav>

		{#if drawer}
			<!-- Phones keep the language here, so the top bar has room for the business and outlet. -->
			<div class="flex items-center justify-between gap-3 border-t border-rule px-4 pt-2 pb-[calc(0.5rem+env(safe-area-inset-bottom))]">
				<span class="text-sm text-slate">{t('common.language')}</span>
				<LanguageSwitcher />
			</div>
		{/if}
	{/if}
{/snippet}

<svelte:window onkeydown={onWindowKey} />

<!-- The tab title: the screen that is open (pages here don't set their own). -->
<svelte:head
	><title>{choosing ? `${t('choose.page_title')} · ${t('app.name')}` : current ? `${navLabel(current, app.template)} · ${t('app.name')}` : t('app.name')}</title></svelte:head
>

{#if choosing}
	{@render children()}
{:else}
	<div class="min-h-dvh lg:grid lg:grid-cols-[16.5rem_1fr]">
		<aside class="sticky top-0 hidden h-dvh flex-col border-r border-rule bg-paper lg:flex">{@render sidebar(false)}</aside>

		{#if navOpen}
			<div
				class="fixed inset-0 z-40 bg-ink/30 backdrop-blur-[2px] lg:hidden"
				role="presentation"
				onclick={() => (navOpen = false)}
				transition:fade={{ duration: still() ? 0 : 160 }}
			></div>
			<aside
				class="fixed inset-y-0 left-0 z-50 flex w-[85vw] max-w-xs flex-col rounded-r-3xl bg-paper pl-[env(safe-area-inset-left)] shadow-2xl lg:hidden"
				transition:fly={{ x: -32, duration: still() ? 0 : 220, easing: cubicOut, opacity: 0 }}
			>
				{@render sidebar(true)}
			</aside>
		{/if}

		<div class="min-w-0">
			<header class="sticky top-0 z-30 border-b border-rule/70 bg-wash/85 pt-[env(safe-area-inset-top)] backdrop-blur-md backdrop-saturate-150">
				<div class="flex h-16 items-center justify-between gap-2 pr-[calc(1rem+env(safe-area-inset-right))] pl-[calc(0.75rem+env(safe-area-inset-left))] sm:gap-3 sm:px-8">
					<div class="flex min-w-0 flex-1 items-center gap-1">
						<button
							class="grid size-11 shrink-0 place-items-center rounded-full text-ink-2 transition hover:bg-surface hover:text-ink lg:hidden"
							onclick={() => (navOpen = true)}
							aria-label={t('shell.menu')}
							aria-expanded={navOpen}
						>
							<svg viewBox="0 0 24 24" class="size-[1.35rem]" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"
								><path d="M4 7h16M4 12h16M4 17h10" /></svg
							>
						</button>
						{#if app.session}
							<div class="flex min-w-0 flex-1 lg:hidden">{@render barTrigger()}</div>
							<!-- Where you are, on wider screens: business · outlet / screen. -->
							<p class="hidden min-w-0 items-center gap-2 text-sm lg:flex">
								<span class="truncate text-slate">{[app.session.tenant.name, app.multiOutlet ? outletName : ''].filter(Boolean).join(' · ')}</span>
								{#if current}
									<svg viewBox="0 0 20 20" class="size-3.5 shrink-0 text-rule-2" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"
										><path d="m8 5 5 5-5 5" /></svg
									>
									<span class="truncate font-semibold text-ink">{navLabel(current, app.template)}</span>
								{/if}
							</p>
							{#if isPin}
								<span
									class="ml-2 hidden shrink-0 rounded-full bg-warning-100 px-2.5 py-1 text-xs font-semibold text-warning ring-1 ring-warning/15 ring-inset lg:inline-flex"
									>{t('shell.counter_session')}</span
								>
							{/if}
						{/if}
					</div>
					<div class="flex shrink-0 items-center gap-1.5 sm:gap-2.5">
						{#if canAsk}<FocusButton />{/if}
						{#if canAsk}<AskButton />{/if}
						{#if canAsk}<span class="mx-1 hidden h-6 w-px bg-rule sm:block" aria-hidden="true"></span>{/if}
						<div class="hidden sm:block"><LanguageSwitcher /></div>
						{#if isPin}
							{#if app.me && app.session}
								<div class="hidden items-center gap-2.5 md:flex">
									<span class="grid size-8 place-items-center rounded-full bg-surface text-xs font-semibold text-ink-2 ring-1 ring-rule" aria-hidden="true"
										>{initials(userName)}</span
									>
									<span class="text-left text-xs leading-tight">
										<span class="block font-semibold text-ink">{userName}</span>
										<span class="block text-slate">{roleName}</span>
									</span>
								</div>
							{/if}
							<button
								class="min-h-11 rounded-full bg-ink px-4 text-sm font-semibold whitespace-nowrap text-paper shadow-sm transition hover:bg-ink-2 active:scale-[0.98] sm:min-h-10"
								onclick={lock}>{t('shell.lock')}</button
							>
						{:else if app.me && app.session}
							<button
								class="flex min-h-11 min-w-11 items-center justify-center gap-2.5 rounded-full p-1 transition hover:bg-surface sm:min-h-10 sm:justify-start sm:pr-2.5"
								popovertarget="user-menu"
								aria-label={t('shell.account')}
							>
								<span class="grid size-8 place-items-center rounded-full bg-paper text-xs font-semibold text-ink-2 shadow-xs ring-1 ring-rule" aria-hidden="true"
									>{initials(userName)}</span
								>
								<span class="hidden text-left text-xs leading-tight sm:block" aria-hidden="true">
									<span class="block font-semibold text-ink">{userName}</span>
									<span class="block text-slate">{roleName}</span>
								</span>
								{@render chevronDown('hidden size-4 text-slate sm:block')}
							</button>
							<div
								id="user-menu"
								popover="auto"
								class="pop-menu inset-auto top-[calc(3.75rem+env(safe-area-inset-top))] right-3 m-0 w-[min(18rem,calc(100vw-1.5rem))] rounded-2xl border-0 bg-paper p-1.5 text-ink shadow-xl ring-1 ring-rule sm:right-8"
							>
								<div class="flex items-center gap-3 px-2.5 pt-2 pb-3">
									<span class="grid size-10 shrink-0 place-items-center rounded-full bg-surface text-sm font-semibold text-ink-2" aria-hidden="true"
										>{initials(userName)}</span
									>
									<div class="min-w-0 leading-tight">
										<p class="truncate text-sm font-semibold">{userName}</p>
										<p class="mt-0.5 truncate text-xs text-slate">{roleName} · {app.session.tenant.name}</p>
										{#if app.me.user.name}<p class="mt-0.5 truncate text-xs text-slate">{app.me.user.phone}</p>{/if}
									</div>
								</div>
								<div class="mx-1 h-px bg-rule"></div>
								<div class="mt-1 flex min-h-11 items-center justify-between gap-3 px-2.5 sm:hidden">
									<span class="text-sm text-slate">{t('common.language')}</span>
									<LanguageSwitcher />
								</div>
								<button
									class="mt-1 flex min-h-11 w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm font-medium text-ink-2 transition hover:bg-wash hover:text-ink sm:min-h-10"
									onclick={signOut}
								>
									<svg
										viewBox="0 0 24 24"
										class="size-[1.125rem] text-slate"
										fill="none"
										stroke="currentColor"
										stroke-width="1.5"
										stroke-linecap="round"
										stroke-linejoin="round"
										aria-hidden="true"><path d="M14 4.75H6.75a2 2 0 0 0-2 2v10.5a2 2 0 0 0 2 2H14M10 12h10m-3.25-3.25L20 12l-3.25 3.25" /></svg
									>
									{t('shell.sign_out')}
								</button>
							</div>
						{/if}
					</div>
				</div>
			</header>

			{#if trialDays !== null && !isPin && app.can('business.subscription.manage')}
				<div
					class="border-b px-4 py-2 text-center text-[0.8125rem] font-medium sm:px-8 {trialDays > 3
						? 'border-info/10 bg-info-100 text-info'
						: 'border-warning/10 bg-warning-100 text-warning'}"
				>
					{trialDays > 0 ? t('shell.trial', { days: trialDays }) : t('shell.trial_ended')}
				</div>
			{/if}
			<!-- On phones the foot of every page clears the round Ask button, so it never covers the last buttons. -->
			<main
				class="w-full px-4 pt-6 sm:px-8 sm:pt-9 sm:pb-9 xl:px-10 {showAskFloating
					? 'pb-[calc(6.5rem+env(safe-area-inset-bottom))]'
					: 'pb-[calc(1.5rem+env(safe-area-inset-bottom))]'}"
			>
				{#if ready && app.session}
					{@render children()}
				{:else if failed && switching === null}
					<div class="flex flex-col items-start gap-3 py-10" role="alert">
						<p class="font-semibold text-ink-2">{t('common.error')}</p>
						<button
							class="min-h-11 rounded-lg bg-ink px-4 text-sm font-semibold text-paper transition hover:bg-ink-2"
							onclick={() => (app.me && app.me.businesses.length > 1 ? goto(CHOOSE_PATH) : open())}>{t('common.retry')}</button
						>
					</div>
				{:else}
					<div class="flex items-center gap-3 py-10 text-sm text-slate" role="status">
						<span class="size-4 animate-spin rounded-full border-2 border-rule-2 border-r-transparent" aria-hidden="true"></span>
						{switching ? t('shell.opening', { business: switching }) : t('common.loading')}
					</div>
				{/if}
			</main>
		</div>
	</div>

	<Switcher bind:open={switcherOpen} anchor={switcherAnchor} onpick={switchBusiness} />

	<!-- Opacity only: a moved (transformed) wrapper would become the button's containing block and shift it. -->
	{#if showAskFloating}
		<div class="transition-opacity duration-150 {askTucked ? 'pointer-events-none opacity-0' : ''}" inert={askTucked}><AskButton floating lift={askLift} /></div>
	{/if}

	<!-- "Opening Reports…" after the AI opens a screen; it stays over the new screen. Always in the page so screen readers hear it. -->
	<div class="pointer-events-none fixed inset-x-0 top-[4.75rem] z-[70] flex justify-center px-4" role="status" aria-live="polite">
		{#if command.notice}<p class="rounded-full bg-ink px-4 py-2 text-sm font-semibold text-paper shadow-lg ring-1 ring-white/10">{command.notice}</p>{/if}
	</div>
{/if}
