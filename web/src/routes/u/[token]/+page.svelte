<script lang="ts">
	// The one-tap stop for offer emails: the "Unsubscribe" link in every offer email opens this. Public: no sign-in,
	// no app shell. The signed token in the link is the key (backend marketing/views.py PublicUnsubscribeView).
	// Plain fetch, so nothing of a signed-in session is sent. Bills a person asks for keep coming.
	import { page } from '$app/state';
	import { onMount, tick } from 'svelte';
	import { readError } from '#lib/api/errors.ts';
	import { i18n, LANGS, t } from '#lib/i18n/index.svelte.ts';

	type Status = { business: string; email: string; unsubscribed: boolean };

	const token = $derived(page.params.token ?? '');
	const base = $derived(`/api/public/unsubscribe/${encodeURIComponent(token)}/`);

	let status = $state<Status | null>(null);
	let view = $state<'loading' | 'ask' | 'done' | 'bad' | 'offline'>('loading');
	let problem = $state('');
	let sending = $state(false);
	let failed = $state('');

	onMount(() => {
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
			status = (await r.json()) as Status;
			view = status.unsubscribed ? 'done' : 'ask';
		} catch {
			problem = t('guest.offline');
			view = 'offline';
		}
	}

	async function stop() {
		if (sending) return;
		sending = true;
		failed = '';
		try {
			const r = await fetch(base, {
				method: 'POST',
				credentials: 'omit',
				headers: { Accept: 'application/json', 'X-App-CSRF': '1' }
			});
			const body = await r.json().catch(() => null);
			if (!r.ok) {
				failed = r.status === 429 ? t('guest.busy') : readError(body).message || t('guest.unsub.failed');
				return;
			}
			view = 'done';
			await tick();
			document.getElementById('unsub-done')?.focus();
		} catch {
			failed = t('guest.offline');
		} finally {
			sending = false;
		}
	}

	const initial = $derived((status?.business ?? '').trim().charAt(0).toUpperCase() || '@');
</script>

<svelte:head>
	<title>{status?.business ? `${t('guest.unsub.page_title')} · ${status.business}` : t('guest.unsub.page_title')}</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<div class="min-h-dvh bg-[radial-gradient(120%_50%_at_50%_0%,var(--color-accent-100),var(--color-wash)_70%)] px-4 pt-5 pb-10">
	<div class="mx-auto flex w-full max-w-md flex-col gap-5">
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
						><rect x="3" y="5" width="18" height="14" rx="2.5" /><path d="m4 7 8 6 8-6" /></svg
					>
				</span>
				<h1 class="text-3xl">{t('guest.unsub.bad_title')}</h1>
				<p class="text-ink-2">{t('guest.unsub.bad_body')}</p>
			</section>
		{:else if view === 'offline'}
			<section class="flex flex-col items-center gap-4 rounded-3xl bg-paper px-6 py-10 text-center ring-1 ring-rule">
				<p class="text-ink-2">{problem}</p>
				<button type="button" class="min-h-11 rounded-lg bg-ink px-5 font-bold text-paper" onclick={load}>{t('common.retry')}</button>
			</section>
		{:else if status}
			<header class="flex items-center gap-3 px-1">
				<span class="grid size-12 shrink-0 place-items-center rounded-2xl bg-accent text-xl font-extrabold text-paper shadow-md" aria-hidden="true">{initial}</span>
				<p class="min-w-0 font-extrabold [overflow-wrap:anywhere]">{status.business}</p>
			</header>

			{#if view === 'ask'}
				<section class="flex flex-col gap-5 rounded-3xl bg-paper p-6 shadow-lg ring-1 ring-rule">
					<div>
						<h1 class="text-[2rem] leading-tight">{t('guest.unsub.title', { business: status.business })}</h1>
						<p class="mt-3 inline-flex max-w-full items-center gap-2 rounded-full bg-wash px-3 py-1.5 text-sm font-semibold text-ink-2 ring-1 ring-rule">
							<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
								><rect x="2.5" y="4.5" width="15" height="11" rx="2" /><path d="m3.5 6 6.5 5 6.5-5" /></svg
							>
							<span class="min-w-0 [overflow-wrap:anywhere]">{t('guest.unsub.to', { email: status.email })}</span>
						</p>
						<p class="mt-3 text-ink-2">{t('guest.unsub.body')}</p>
					</div>
					{#if failed}<p class="rounded-xl bg-danger-100 px-4 py-3 text-sm font-semibold text-danger" role="alert">{failed}</p>{/if}
					<button
						type="button"
						disabled={sending}
						onclick={stop}
						class="inline-flex min-h-13 items-center justify-center gap-2 rounded-xl bg-ink px-6 text-lg font-bold text-paper shadow-md transition hover:bg-ink-2 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-70"
					>
						{#if sending}<span class="size-5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
						{t('guest.unsub.button')}
					</button>
				</section>
			{:else}
				<section id="unsub-done" tabindex="-1" class="flex flex-col items-center gap-3 rounded-3xl bg-paper px-6 py-9 text-center shadow-lg ring-1 ring-rule outline-none" aria-live="polite">
					<span class="grid size-14 place-items-center rounded-full bg-success-100 text-success" aria-hidden="true">
						<svg viewBox="0 0 20 20" class="size-7" fill="currentColor"><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg>
					</span>
					<h1 class="text-[2rem] leading-tight">{t('guest.unsub.done_title')}</h1>
					<p class="text-lg text-ink-2">{t('guest.unsub.done_body')}</p>
					<p class="text-sm text-slate [overflow-wrap:anywhere]">{status.email}</p>
				</section>
			{/if}
			<p class="text-center text-xs text-slate">{t('guest.footer', { business: status.business })}</p>
		{/if}
	</div>
</div>
