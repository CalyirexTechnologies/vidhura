<script lang="ts">
	// "Which business today?" Shown after signing in when someone belongs to 2 or more businesses and this device
	// doesn't remember one; and "Where are you working today?" for someone who works at 2 or more outlets (but not
	// all of them). The choice is remembered on this device; the shell's switcher changes it any time.
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { fly } from 'svelte/transition';
	import { cubicOut } from 'svelte/easing';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { businessKindLabel } from '#lib/labels.ts';
	import { app, type Business } from '#lib/state.svelte.ts';
	import BusinessMark from '#lib/ui/BusinessMark.svelte';
	import LanguageSwitcher from '#lib/ui/LanguageSwitcher.svelte';
	import Mark from '#lib/ui/Mark.svelte';
	import Notice from '#lib/ui/Notice.svelte';

	let stage = $state<'business' | 'outlet'>(untrack(() => (app.session && app.session.tenant.id === app.tenantId && app.needsOutletChoice() ? 'outlet' : 'business')));
	let busy = $state<string | null>(null);
	let error = $state('');

	const businesses = $derived(app.me?.businesses ?? []);
	const firstName = $derived((app.me?.user.name ?? '').split(' ')[0]);
	/** Back to the screen that was asked for (a deep link), else Home. */
	const next = $derived.by(() => {
		const to = page.url.searchParams.get('next') ?? '';
		return to.startsWith('/app') && !to.startsWith('/app/choose') && !to.includes('//') ? to : '/app';
	});
	const still = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

	// Nothing to choose (one business, one outlet or every outlet): straight in.
	$effect(() => {
		const me = app.me;
		if (!me || busy) return;
		untrack(() => {
			if (!me.businesses.length) goto('/onboarding', { replace: true });
			else if (stage === 'business' && me.businesses.length === 1) pick(me.businesses[0]);
		});
	});

	async function pick(b: Business) {
		if (busy) return;
		busy = b.id;
		error = '';
		const ok = await app.selectTenant(b.id);
		if (!ok) {
			busy = null;
			error = t('choose.failed', { business: b.name });
			return;
		}
		if (app.needsOutletChoice()) {
			busy = null;
			stage = 'outlet';
			window.scrollTo({ top: 0 });
			return;
		}
		await goto(next, { replace: true });
	}

	async function pickOutlet(id: string) {
		app.setLocation(id);
		await goto(next, { replace: true });
	}

	async function signOut() {
		await goto('/login', { replace: true });
		await app.signOut();
	}

	const enter = () => ({ y: 10, opacity: 0, duration: still() ? 0 : 260, easing: cubicOut });
</script>

{#snippet arrow(on: boolean)}
	<span
		class="grid size-10 shrink-0 place-items-center rounded-full transition {on
			? 'bg-ink text-paper'
			: 'bg-wash text-ink-2 ring-1 ring-rule group-hover:bg-ink group-hover:text-paper group-hover:ring-ink'}"
		aria-hidden="true"
	>
		{#if on}
			<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent"></span>
		{:else}
			<svg viewBox="0 0 20 20" class="size-4 transition group-hover:translate-x-0.5" fill="currentColor"
				><path d="M3.75 10a.75.75 0 0 1 .75-.75h9.19l-3.22-3.22a.75.75 0 1 1 1.06-1.06l4.5 4.5a.75.75 0 0 1 0 1.06l-4.5 4.5a.75.75 0 1 1-1.06-1.06l3.22-3.22H4.5a.75.75 0 0 1-.75-.75Z" /></svg
			>
		{/if}
	</span>
{/snippet}

{#snippet pin(extra: string)}
	<svg viewBox="0 0 20 20" class={extra} fill="currentColor" aria-hidden="true"
		><path fill-rule="evenodd" d="M10 1.75a6.25 6.25 0 0 0-6.25 6.25c0 4.5 5.2 9.36 5.73 9.85a.75.75 0 0 0 1.04 0c.53-.49 5.73-5.35 5.73-9.85A6.25 6.25 0 0 0 10 1.75Zm0 8.5a2.25 2.25 0 1 0 0-4.5 2.25 2.25 0 0 0 0 4.5Z" clip-rule="evenodd" /></svg
	>
{/snippet}

<div class="relative isolate min-h-dvh overflow-hidden bg-wash">
	<!-- A quiet warm glow behind the heading. -->
	<div class="pointer-events-none absolute inset-x-0 top-0 -z-10 h-80 overflow-hidden" aria-hidden="true">
		<div class="absolute -top-40 left-1/2 h-80 w-[44rem] -translate-x-1/2 rounded-full bg-accent-200/50 blur-[90px]"></div>
	</div>

	<header class="mx-auto flex max-w-xl items-center justify-between gap-3 px-4 pt-[calc(1rem+env(safe-area-inset-top))] sm:px-6 sm:pt-6">
		<div class="flex items-center gap-2.5"><Mark size={30} /><span class="font-bold tracking-[-0.01em]">{t('app.name')}</span></div>
		<LanguageSwitcher />
	</header>

	<main class="mx-auto max-w-xl px-4 pt-10 pb-[calc(3rem+env(safe-area-inset-bottom))] sm:px-6 sm:pt-16">
		{#if !app.me}
			<div class="flex items-center gap-3 py-10 text-sm text-slate" role="status">
				<span class="size-4 animate-spin rounded-full border-2 border-rule-2 border-r-transparent" aria-hidden="true"></span>
				{t('common.loading')}
			</div>
		{:else if stage === 'business'}
			<section in:fly={enter()} aria-labelledby="choose-title">
				<p class="eyebrow mb-3">{firstName ? t('choose.greeting', { name: firstName }) : t('choose.greeting_anon')}</p>
				<h1 id="choose-title" class="text-[2.5rem] leading-[1.05] sm:text-5xl">{t('choose.title')}</h1>
				<p class="mt-3 text-ink-2">{t('choose.intro')}</p>

				{#if error}<div class="mt-6"><Notice kind="danger">{error}</Notice></div>{/if}

				<!-- One row height for every card (the tallest), so a long name never makes the list uneven. -->
				<ul class="mt-8 grid auto-rows-fr gap-3">
					{#each businesses as b, i (b.id)}
						<li in:fly={{ ...enter(), delay: still() ? 0 : 60 + i * 50 }}>
							<button
								class="card group flex h-full min-h-24 w-full items-center gap-4 p-4 text-left transition hover:shadow-lg active:scale-[0.99] disabled:opacity-60 sm:p-5"
								disabled={!!busy && busy !== b.id}
								aria-busy={busy === b.id}
								onclick={() => pick(b)}
							>
								<BusinessMark template={b.template} size="lg" />
								<span class="min-w-0 flex-1">
									<span class="line-clamp-2 block text-lg leading-snug font-semibold break-words" title={b.name}>{b.name}</span>
									<span class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate">
										<span class="rounded-full bg-surface px-2 py-0.5 text-xs font-semibold text-ink-2">{b.role}</span>
										<span>{businessKindLabel(b.template, b.business_kind)}</span>
									</span>
									{#if b.locations.length}
										<span class="mt-1.5 flex items-start gap-1.5 text-sm text-ink-2">
											{@render pin('mt-0.5 size-4 shrink-0 text-slate')}
											<span class="min-w-0 truncate" title={b.locations.map((l) => l.name).join(' · ')}>{b.locations.map((l) => l.name).join(' · ')}</span>
										</span>
									{/if}
								</span>
								{@render arrow(busy === b.id)}
							</button>
						</li>
					{/each}
				</ul>

				<a
					href="/onboarding"
					class="mt-3 flex min-h-16 items-center gap-4 rounded-2xl border border-dashed border-rule-2 px-4 py-3 text-ink-2 transition hover:bg-paper sm:px-5"
				>
					<span class="grid size-14 shrink-0 place-items-center rounded-2xl bg-surface" aria-hidden="true">
						<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M10 4.5v11M4.5 10h11" /></svg>
					</span>
					<span class="min-w-0 leading-tight">
						<span class="block font-semibold text-ink">{t('shell.add_business')}</span>
						<span class="mt-0.5 block text-sm text-slate">{t('shell.switcher.add_hint')}</span>
					</span>
				</a>

				<button class="mt-8 min-h-11 text-sm font-medium text-slate underline-offset-4 hover:text-ink hover:underline" onclick={signOut}>{t('choose.not_you')}</button>
			</section>
		{:else if app.session}
			{@const session = app.session}
			<section in:fly={enter()} aria-labelledby="choose-title">
				<p class="eyebrow mb-3 flex items-center gap-2">
					<BusinessMark template={session.tenant.template} size="sm" />
					<span class="min-w-0 truncate">{session.tenant.name}</span>
				</p>
				<h1 id="choose-title" class="text-[2.5rem] leading-[1.05] sm:text-5xl">{t('choose.outlet_title')}</h1>
				<p class="mt-3 text-ink-2">{t('choose.outlet_intro', { business: session.tenant.name })}</p>

				<ul class="mt-8 grid auto-rows-fr gap-3" aria-label={t('choose.outlets_label', { business: session.tenant.name })}>
					{#each app.outlets as o, i (o.id)}
						<li in:fly={{ ...enter(), delay: still() ? 0 : 60 + i * 50 }}>
							<button class="card group flex h-full min-h-24 w-full items-center gap-4 p-4 text-left transition hover:shadow-lg active:scale-[0.99] sm:p-5" onclick={() => pickOutlet(o.id)}>
								<span class="grid size-14 shrink-0 place-items-center rounded-2xl bg-accent-100 text-accent-txt ring-1 ring-current/10 ring-inset" aria-hidden="true">
									{@render pin('size-7')}
								</span>
								<span class="min-w-0 flex-1 leading-tight">
									<span class="block truncate text-lg font-semibold" title={o.name}>{o.name}</span>
									{#if o.city && o.city !== o.name}<span class="mt-0.5 block truncate text-sm text-slate">{o.city}</span>{/if}
								</span>
								{@render arrow(false)}
							</button>
						</li>
					{/each}
				</ul>

				{#if businesses.length > 1}
					<button
						class="mt-8 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-slate hover:text-ink"
						onclick={() => ((stage = 'business'), (error = ''))}
					>
						<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
							><path d="M16.25 10a.75.75 0 0 1-.75.75H6.31l3.22 3.22a.75.75 0 1 1-1.06 1.06l-4.5-4.5a.75.75 0 0 1 0-1.06l4.5-4.5a.75.75 0 0 1 1.06 1.06L6.31 9.25h9.19a.75.75 0 0 1 .75.75Z" /></svg
						>
						{t('choose.title')}
					</button>
				{:else}
					<button class="mt-8 min-h-11 text-sm font-medium text-slate underline-offset-4 hover:text-ink hover:underline" onclick={signOut}>{t('choose.not_you')}</button>
				{/if}
			</section>
		{/if}
	</main>
</div>
