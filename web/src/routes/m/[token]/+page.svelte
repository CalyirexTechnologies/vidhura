<script lang="ts">
	// The menu a guest opens by scanning the code on their table. Public: no sign-in, no app shell. The signed token in
	// the link is the key (backend marketing/views.py PublicMenuView). Plain fetch, so nothing of a signed-in session
	// is sent. A friendly gate asks for an email first; this phone remembers it, so the next scan opens the menu.
	import { page } from '$app/state';
	import { onMount, tick } from 'svelte';
	import { readError } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, LANGS, t } from '#lib/i18n/index.svelte.ts';
	import { defaultImage } from '#lib/ui/defaultImage.ts';

	type MenuItem = {
		name: string;
		description: string;
		price_paise: number;
		kind: string;
		duration_min: number | null;
		sold_out: boolean;
		photo_url: string;
	};
	type Category = { name: string; items: MenuItem[] };
	type Menu = { business: string; template: string; location: string; table: string; categories: Category[] };
	type Joined = { email: string; name: string };

	const JOINED_KEY = 'eq.menu.joined';
	const token = $derived(page.params.token ?? '');
	const base = $derived(`/api/public/menu/${encodeURIComponent(token)}/`);

	let menu = $state<Menu | null>(null);
	let view = $state<'loading' | 'gate' | 'menu' | 'bad' | 'offline'>('loading');
	let problem = $state('');
	let joined = $state<Joined | null>(null);

	let email = $state('');
	let name = $state('');
	let optIn = $state(true);
	let emailError = $state('');
	let sending = $state(false);
	let formError = $state('');
	let chosen = $state(''); // '' = everything

	onMount(() => {
		// First visit on this phone: follow the phone's language when we have it.
		let stored: string | null = null;
		try {
			stored = localStorage.getItem('eq.lang');
		} catch {
			// storage blocked
		}
		if (!stored) {
			const wanted = (navigator.languages ?? [navigator.language]).map((l) => l.slice(0, 2)).find((l) => LANGS.some((x) => x.code === l));
			if (wanted) i18n.set(wanted);
		}
		load();
	});

	/** Who joined from this phone, per business: a later scan at any of its tables goes straight to the menu. */
	function readJoined(business: string): Joined | null {
		try {
			const all = JSON.parse(localStorage.getItem(JOINED_KEY) ?? '{}') as Record<string, Joined>;
			const mine = all[business];
			return mine && typeof mine.email === 'string' && mine.email ? mine : null;
		} catch {
			return null;
		}
	}

	function writeJoined(business: string, value: Joined | null) {
		try {
			const all = JSON.parse(localStorage.getItem(JOINED_KEY) ?? '{}') as Record<string, Joined>;
			if (value) all[business] = value;
			else delete all[business];
			localStorage.setItem(JOINED_KEY, JSON.stringify(all));
		} catch {
			// a convenience only: without storage the gate simply shows again next time
		}
	}

	async function load() {
		view = 'loading';
		try {
			const r = await fetch(base, { credentials: 'omit', headers: { Accept: 'application/json' } });
			if (r.status === 429) {
				problem = t('guest.busy');
				view = 'offline';
				return;
			}
			if (!r.ok) {
				view = 'bad';
				return;
			}
			const data = (await r.json()) as Menu;
			menu = { ...data, categories: (data.categories ?? []).filter((c) => c.items?.length) };
			joined = readJoined(data.business);
			view = joined ? 'menu' : 'gate';
		} catch {
			problem = t('guest.offline');
			view = 'offline';
		}
	}

	/** A light check before sending; the server has the last word. */
	const looksLikeEmail = (text: string) => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(text);

	async function join(event: SubmitEvent) {
		event.preventDefault();
		if (sending || !menu) return;
		formError = '';
		emailError = '';
		const address = email.trim();
		if (!looksLikeEmail(address)) {
			emailError = t('guest.email_bad');
			document.getElementById('guest-email')?.focus();
			return;
		}
		sending = true;
		try {
			const r = await fetch(base, {
				method: 'POST',
				credentials: 'omit',
				headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-App-CSRF': '1' },
				body: JSON.stringify({ email: address, name: name.trim(), opted_in: optIn })
			});
			const body = await r.json().catch(() => null);
			if (!r.ok) {
				if (r.status === 429) {
					formError = t('guest.busy');
					return;
				}
				const parsed = readError(body);
				if (parsed.fields.email) {
					emailError = parsed.fields.email;
					document.getElementById('guest-email')?.focus();
					return;
				}
				formError = parsed.message || Object.values(parsed.fields)[0] || t('guest.failed');
				return;
			}
			const saved = body as { email?: string } | null;
			joined = { email: saved?.email || address, name: name.trim() };
			writeJoined(menu.business, joined);
			chosen = '';
			view = 'menu';
			await tick();
			window.scrollTo({ top: 0 });
			document.getElementById('menu-title')?.focus();
		} catch {
			formError = t('guest.offline');
		} finally {
			sending = false;
		}
	}

	async function changeEmail() {
		if (!menu) return;
		email = joined?.email ?? '';
		name = joined?.name ?? '';
		writeJoined(menu.business, null);
		joined = null;
		view = 'gate';
		await tick();
		window.scrollTo({ top: 0 });
		document.getElementById('guest-email')?.focus();
	}

	// Salons, spas, clinics and gyms list services; so does any menu that is only services.
	const services = $derived.by(() => {
		if (!menu) return false;
		if (['salon', 'spa', 'clinic', 'services', 'gym'].includes(menu.template)) return true;
		const all = menu.categories.flatMap((c) => c.items);
		return all.length > 0 && all.every((i) => i.kind === 'service');
	});
	const shown = $derived(menu ? (chosen ? menu.categories.filter((c) => c.name === chosen) : menu.categories) : []);
	const initial = $derived((menu?.business ?? '').trim().charAt(0).toUpperCase() || '★');
	const heading = $derived(services ? t('guest.services') : t('guest.menu'));
	const sectionId = (i: number) => `menu-section-${i}`;
</script>

<svelte:head>
	<title>{menu?.business ? `${heading} · ${menu.business}` : t('guest.page_title')}</title>
	<meta name="robots" content="noindex" />
	<meta name="theme-color" content="#f7f5f1" />
</svelte:head>

<div class="min-h-dvh bg-[radial-gradient(120%_42%_at_50%_0%,var(--color-accent-100),var(--color-wash)_72%)] px-4 pt-5 pb-12">
	<div class="mx-auto flex w-full flex-col gap-5 {view === 'menu' ? 'max-w-3xl' : 'max-w-md'}">
		<nav class="flex justify-end" aria-label={t('common.language')}>
			<ul class="flex gap-1 rounded-full bg-paper/80 p-1 ring-1 ring-rule backdrop-blur">
				{#each LANGS as l (l.code)}
					<li>
						<button
							type="button"
							lang={l.code}
							aria-pressed={i18n.lang === l.code}
							onclick={() => i18n.set(l.code)}
							class="min-h-9 rounded-full px-3 text-sm font-bold transition {i18n.lang === l.code ? 'bg-ink text-paper' : 'text-ink-2 hover:bg-surface'}"
						>{l.label}</button>
					</li>
				{/each}
			</ul>
		</nav>

		{#if view === 'loading'}
			<div class="flex flex-col items-center gap-3 rounded-3xl bg-paper p-10 text-slate ring-1 ring-rule" role="status">
				<span class="size-6 animate-spin rounded-full border-2 border-slate border-r-transparent" aria-hidden="true"></span>
				{t('common.loading')}
			</div>
		{:else if view === 'bad'}
			<section class="flex flex-col items-center gap-3 rounded-3xl bg-paper px-6 py-10 text-center ring-1 ring-rule">
				<span class="grid size-14 place-items-center rounded-full bg-surface text-slate" aria-hidden="true">
					<svg viewBox="0 0 24 24" class="size-7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
						><path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 18h2v2h-2z" /></svg
					>
				</span>
				<h1 class="text-3xl">{t('guest.bad_title')}</h1>
				<p class="text-ink-2">{t('guest.bad_body')}</p>
			</section>
		{:else if view === 'offline'}
			<section class="flex flex-col items-center gap-4 rounded-3xl bg-paper px-6 py-10 text-center ring-1 ring-rule">
				<p class="text-ink-2">{problem}</p>
				<button type="button" class="min-h-11 rounded-lg bg-ink px-5 font-bold text-paper" onclick={load}>{t('common.retry')}</button>
			</section>
		{:else if menu}
			<header class="flex items-center gap-3 px-1">
				<span class="grid size-14 shrink-0 place-items-center rounded-2xl bg-accent text-2xl font-extrabold text-paper shadow-md" aria-hidden="true">{initial}</span>
				<div class="min-w-0 flex-1">
					<p class="font-display text-[1.75rem] leading-tight text-balance text-ink">{menu.business}</p>
					<p class="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate">
						{#if menu.table}
							<span class="rounded-full bg-paper px-2.5 py-0.5 font-bold text-accent-txt ring-1 ring-accent-200">{menu.table}</span>
						{/if}
						{#if menu.location}<span class="min-w-0">{menu.location}</span>{/if}
					</p>
				</div>
			</header>

			{#if view === 'gate'}
				<form class="flex flex-col gap-5 rounded-3xl bg-paper p-6 shadow-lg ring-1 ring-rule" onsubmit={join} novalidate>
					<div>
						<p class="mb-1 font-semibold text-accent-txt">{t('guest.welcome', { business: menu.business })}</p>
						<h1 class="text-[2rem] leading-tight">{services ? t('guest.gate_title_services') : t('guest.gate_title')}</h1>
						<p class="mt-2 text-sm text-slate">{t('guest.gate_body')}</p>
					</div>

					<div class="flex flex-col gap-1.5">
						<label for="guest-email" class="text-sm font-semibold text-ink-2">{t('guest.email')}</label>
						<input
							id="guest-email"
							class="input min-h-12 text-base"
							type="email"
							inputmode="email"
							autocomplete="email"
							autocapitalize="off"
							spellcheck="false"
							enterkeyhint="go"
							maxlength="254"
							required
							placeholder={t('guest.email_placeholder')}
							bind:value={email}
							oninput={() => (emailError = '')}
							aria-invalid={emailError ? 'true' : undefined}
							aria-describedby={emailError ? 'guest-email-error' : undefined}
						/>
						{#if emailError}<p id="guest-email-error" class="text-sm text-danger" role="alert">{emailError}</p>{/if}
					</div>

					<div class="flex flex-col gap-1.5">
						<label for="guest-name" class="text-sm font-semibold text-ink-2">
							{t('guest.name')} <span class="font-normal text-slate">({t('common.optional')})</span>
						</label>
						<input id="guest-name" class="input min-h-12 text-base" autocomplete="name" maxlength="120" bind:value={name} />
					</div>

					<label class="flex cursor-pointer items-start gap-3 rounded-2xl bg-wash p-4 ring-1 ring-rule">
						<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-accent" bind:checked={optIn} />
						<span>
							<span class="block font-semibold text-ink">{t('guest.opt_in')}</span>
							<span class="block text-sm text-slate">{t('guest.opt_in_note')}</span>
						</span>
					</label>

					{#if formError}<p class="rounded-xl bg-danger-100 px-4 py-3 text-sm font-semibold text-danger" role="alert">{formError}</p>{/if}

					<button
						type="submit"
						disabled={sending}
						class="inline-flex min-h-13 items-center justify-center gap-2 rounded-xl bg-accent px-6 text-lg font-bold text-paper shadow-md transition hover:bg-accent-600 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-70"
					>
						{#if sending}<span class="size-5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
						{services ? t('guest.show_services') : t('guest.show')}
					</button>
					<p class="-mt-1 text-center text-xs text-slate">{t('guest.privacy', { business: menu.business })}</p>
				</form>
			{:else}
				<section class="flex flex-col gap-4" aria-labelledby="menu-title">
					<h1 id="menu-title" tabindex="-1" class="px-1 text-[2.25rem] leading-none outline-none">{heading}</h1>

					{#if !menu.categories.length}
						<p class="rounded-3xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('guest.empty')}</p>
					{:else}
						{#if menu.categories.length > 1}
							<!-- Sections as chips; the row scrolls sideways on its own, never the page. -->
							<div class="sticky top-0 z-10 -mx-4 bg-wash/90 px-4 py-2 backdrop-blur">
								<ul class="flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none]" aria-label={t('guest.categories')}>
									{#each ['', ...menu.categories.map((c) => c.name)] as c (c)}
										<li class="shrink-0">
											<button
												type="button"
												aria-pressed={chosen === c}
												onclick={() => (chosen = c)}
												class="min-h-11 rounded-full px-4 text-sm font-bold whitespace-nowrap ring-1 transition {chosen === c
													? 'bg-ink text-paper ring-ink'
													: 'bg-paper text-ink-2 ring-rule-2 hover:bg-surface'}"
											>{c || t('guest.all')}</button>
										</li>
									{/each}
								</ul>
							</div>
						{/if}

						{#each shown as cat, i (cat.name)}
							<section class="flex flex-col gap-3" aria-labelledby={sectionId(i)}>
								<h2 id={sectionId(i)} class="flex items-baseline gap-2 px-1 pt-2 text-xl font-extrabold">
									{cat.name}
									<span class="text-sm font-semibold text-slate tabular">{formatNumber(cat.items.length)}</span>
								</h2>
								<!-- One photo heads each section (the business type's picture for it), not a stand-in on every dish. -->
								<img src={defaultImage(menu.template, cat.name)} alt="" loading="lazy" decoding="async" class="mb-3 h-28 w-full rounded-2xl bg-surface object-cover sm:h-36" />
								<ul class="grid gap-3 sm:grid-cols-2">
									{#each cat.items as item, j (`${item.name}-${j}`)}
										{@const minutes = item.kind === 'service' && item.duration_min ? item.duration_min : 0}
										<li class="flex gap-3 rounded-2xl p-4 ring-1 ring-rule {item.sold_out ? 'bg-paper/60' : 'bg-paper shadow-sm'}">
											<div class="flex min-w-0 flex-1 flex-col gap-1">
												<div class="flex items-baseline justify-between gap-3">
													<p class="min-w-0 font-bold text-pretty {item.sold_out ? 'text-ink-2' : 'text-ink'}">{item.name}</p>
													<span class="shrink-0 text-base font-extrabold tabular {item.sold_out ? 'text-slate' : 'text-ink'}">{rupees(item.price_paise)}</span>
												</div>
												{#if item.description}<p class="line-clamp-3 text-sm text-slate text-pretty">{item.description}</p>{/if}
												{#if minutes || item.sold_out}
													<div class="mt-auto flex flex-wrap items-center gap-x-2.5 gap-y-1.5 pt-1">
														{#if minutes}
															<span class="inline-flex items-center gap-1 text-sm font-semibold text-slate">
																<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
																	><circle cx="10" cy="10" r="7" /><path d="M10 6.5V10l2.5 1.5" /></svg
																>
																{t('guest.minutes', { n: formatNumber(minutes) })}
															</span>
														{/if}
														{#if item.sold_out}
															<span class="rounded-full bg-surface px-2.5 py-0.5 text-xs font-bold text-ink-2">{t('guest.sold_out')}</span>
														{/if}
													</div>
												{/if}
											</div>
											{#if item.photo_url}<img
												src={item.photo_url}
												alt=""
												loading="lazy"
												decoding="async"
												class="size-24 shrink-0 rounded-xl bg-surface object-cover {item.sold_out ? 'opacity-60 grayscale' : ''}"
											/>{/if}
										</li>
									{/each}
								</ul>
							</section>
						{/each}
					{/if}

					<p class="mt-2 flex items-center justify-center gap-2 rounded-2xl bg-accent-100 px-4 py-3 text-center text-sm font-semibold text-accent-txt">
						{services ? t('guest.order_hint_services') : t('guest.order_hint')}
					</p>
					{#if joined}
						<p class="flex flex-wrap items-center justify-center gap-x-2 text-center text-sm text-slate">
							<span class="min-w-0 [overflow-wrap:anywhere]">{t('guest.using', { email: joined.email })}</span>
							<button type="button" class="min-h-11 font-semibold text-ink-2 underline underline-offset-4 hover:text-ink" onclick={changeEmail}>{t('guest.change')}</button>
						</p>
					{/if}
				</section>
			{/if}
			<p class="text-center text-xs text-slate">{t('guest.footer', { business: menu.business })}</p>
		{/if}
	</div>
</div>
