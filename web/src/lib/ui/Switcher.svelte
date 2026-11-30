<script lang="ts">
	import { tick } from 'svelte';
	import { cubicOut } from 'svelte/easing';
	import { fade, fly } from 'svelte/transition';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { roleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import BusinessMark from './BusinessMark.svelte';

	// "Which business, which outlet?" A bottom sheet on phones; on wider screens a panel that drops from the button
	// that opened it (the top bar on tablets, the sidebar on desktop). Every business is listed with its outlets; the
	// open one lets you pick an outlet. Picking another business hands back to the shell, which switches like before.
	let {
		open = $bindable(false),
		anchor = null,
		onpick
	}: {
		open?: boolean;
		/** The button that opened the panel: the panel lines up under it, and focus returns to it on close. */
		anchor?: HTMLElement | null;
		onpick: (business: string, location?: string) => void;
	} = $props();

	let panel = $state<HTMLElement | null>(null);
	let wide = $state(false);
	let spot = $state({ top: 0, left: 0 });

	const session = $derived(app.session);
	const isPin = $derived(session?.scope === 'pin');
	const businesses = $derived(
		[...(app.me?.businesses ?? [])].sort((a, b) => Number(b.id === session?.tenant.id) - Number(a.id === session?.tenant.id))
	);

	const media = (q: string) => typeof window !== 'undefined' && window.matchMedia(q).matches;

	function place() {
		wide = media('(min-width: 640px)');
		if (!wide || !anchor) return;
		const r = anchor.getBoundingClientRect();
		spot = { top: Math.round(r.bottom + 8), left: Math.round(Math.max(12, Math.min(r.left, window.innerWidth - 400))) };
	}

	$effect(() => {
		if (!open) return;
		place();
		tick().then(() => panel?.focus());
		const back = anchor;
		return () => back?.focus({ preventScroll: true });
	});

	function close() {
		open = false;
	}

	function pickOutlet(id: string) {
		app.setLocation(id);
		close();
	}

	function pickBusiness(id: string, location?: string) {
		close();
		if (id === session?.tenant.id) {
			if (location !== undefined) app.setLocation(location);
			return;
		}
		onpick(id, location);
	}

	function onkeydown(event: KeyboardEvent) {
		if (open && event.key === 'Escape') {
			event.stopPropagation();
			close();
		}
	}

	function motion() {
		const still = media('(prefers-reduced-motion: reduce)');
		return wide
			? { y: -6, opacity: 0, duration: still ? 0 : 160, easing: cubicOut }
			: { y: 56, opacity: 0, duration: still ? 0 : 240, easing: cubicOut };
	}

	const outletLine = (names: string[]) => names.join(' · ');
</script>

<svelte:window {onkeydown} onresize={() => open && place()} />

{#snippet check(on: boolean)}
	<span
		class="grid size-5 shrink-0 place-items-center rounded-full transition {on ? 'bg-ink text-paper' : 'ring-[1.5px] ring-rule-2 ring-inset'}"
		aria-hidden="true"
	>
		{#if on}<svg viewBox="0 0 20 20" class="size-3.5" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"
				><path d="m5.5 10.5 3 3 6-7" /></svg
			>{/if}
	</span>
{/snippet}

{#if open && session}
	<div
		class="fixed inset-0 z-[60] {wide ? 'bg-ink/10' : 'bg-ink/30 backdrop-blur-[2px]'}"
		role="presentation"
		onclick={close}
		transition:fade={{ duration: media('(prefers-reduced-motion: reduce)') ? 0 : 150 }}
	></div>
	<div
		bind:this={panel}
		class="fixed z-[61] flex flex-col overflow-hidden bg-paper shadow-2xl ring-1 ring-rule outline-none {wide
			? 'w-[24rem] rounded-2xl'
			: 'inset-x-0 bottom-0 max-h-[88dvh] rounded-t-3xl'}"
		style={wide ? `top: ${spot.top}px; left: ${spot.left}px; max-height: calc(100dvh - ${spot.top + 16}px)` : ''}
		role="dialog"
		aria-modal="true"
		aria-labelledby="switcher-title"
		tabindex="-1"
		transition:fly={motion()}
	>
		{#if !wide}<div class="mx-auto mt-2.5 h-1 w-10 shrink-0 rounded-full bg-rule-2" aria-hidden="true"></div>{/if}
		<div class="flex items-start justify-between gap-3 px-5 pt-4 pb-3 sm:pt-5">
			<div class="min-w-0">
				<h2 id="switcher-title" class="text-lg font-semibold">{t('shell.switcher.title')}</h2>
				<p class="mt-0.5 text-sm text-slate">{isPin ? t('shell.switcher.counter') : t('shell.switcher.intro')}</p>
			</div>
			<button
				class="-mt-1.5 -mr-2 grid size-11 shrink-0 place-items-center rounded-full text-slate transition hover:bg-surface hover:text-ink"
				onclick={close}
				aria-label={t('common.close')}
			>
				<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"
					><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg
				>
			</button>
		</div>

		<div class="flex flex-col gap-2.5 overflow-y-auto px-3 pb-[calc(1rem+env(safe-area-inset-bottom))] sm:pb-4">
			{#each businesses as b (b.id)}
				{@const here = b.id === session.tenant.id}
				{#if here}
					<section class="rounded-2xl bg-wash p-1.5 ring-1 ring-rule" aria-label={b.name}>
						<div class="flex items-center gap-3 px-2.5 py-2">
							<BusinessMark template={b.template} />
							<div class="min-w-0 flex-1 leading-tight">
								<p class="truncate font-semibold text-ink">{b.name}</p>
								<p class="mt-0.5 truncate text-[0.8125rem] text-slate">
									{roleLabel(session.membership.role, session.tenant.template)}{#if !app.multiOutlet && app.outlet}{` · ${app.outlet.name}`}{/if}
								</p>
							</div>
							<span class="shrink-0 rounded-full bg-paper px-2.5 py-1 text-xs font-semibold text-success ring-1 ring-success/20">{t('shell.switcher.here')}</span>
						</div>

						{#if app.multiOutlet && !isPin}
							<div class="mt-1 flex flex-col gap-1 rounded-xl bg-paper p-1 ring-1 ring-rule" role="radiogroup" aria-label={t('shell.switcher.outlet')}>
								{#if app.allOutletsAllowed}
									<button
										class="flex min-h-12 items-center gap-3 rounded-lg px-3 text-left transition hover:bg-wash"
										role="radio"
										aria-checked={app.location === ''}
										onclick={() => pickOutlet('')}
									>
										{@render check(app.location === '')}
										<span class="min-w-0 flex-1 text-[0.9375rem] {app.location === '' ? 'font-semibold' : 'font-medium text-ink-2'}">{t('shell.all_outlets')}</span>
										<span class="text-xs text-slate">{t('shell.outlet_count', { count: app.outlets.length })}</span>
									</button>
								{/if}
								{#each app.outlets as o (o.id)}
									{@const on = app.location === o.id}
									<button class="flex min-h-12 items-center gap-3 rounded-lg px-3 text-left transition hover:bg-wash" role="radio" aria-checked={on} onclick={() => pickOutlet(o.id)}>
										{@render check(on)}
										<span class="min-w-0 flex-1 truncate text-[0.9375rem] {on ? 'font-semibold' : 'font-medium text-ink-2'}">{o.name}</span>
										{#if o.city && o.city !== o.name}<span class="shrink-0 text-xs text-slate">{o.city}</span>{/if}
									</button>
								{/each}
							</div>
						{/if}
					</section>
				{:else if !isPin}
					<button
						class="group flex min-h-[4.5rem] w-full items-center gap-3 rounded-2xl px-4 py-3.5 text-left ring-1 ring-rule transition hover:bg-wash hover:ring-rule-2"
						onclick={() => pickBusiness(b.id)}
					>
						<BusinessMark template={b.template} />
						<span class="min-w-0 flex-1 leading-tight">
							<span class="block truncate font-semibold text-ink">{b.name}</span>
							<span class="mt-0.5 block truncate text-[0.8125rem] text-slate">
								{[b.role, outletLine(b.locations.map((l) => l.name))].filter(Boolean).join(' · ')}
							</span>
						</span>
						<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition group-hover:translate-x-0.5" fill="currentColor" aria-hidden="true"
							><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
						>
					</button>
				{/if}
			{/each}

			<!-- Adding a business is for owners and people who run every outlet (or already have more than one business). -->
			{#if !isPin && (app.allOutletsAllowed || businesses.length > 1)}
				<a
					href="/onboarding"
					onclick={close}
					class="flex min-h-[4.5rem] items-center gap-3 rounded-2xl border border-dashed border-rule-2 px-4 py-3 text-left transition hover:bg-wash"
				>
					<span class="grid size-11 shrink-0 place-items-center rounded-xl bg-surface text-ink-2" aria-hidden="true">
						<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M10 4.5v11M4.5 10h11" /></svg>
					</span>
					<span class="min-w-0 flex-1 leading-tight">
						<span class="block font-semibold text-ink">{t('shell.add_business')}</span>
						<span class="mt-0.5 block truncate text-[0.8125rem] text-slate">{t('shell.switcher.add_hint')}</span>
					</span>
				</a>
			{/if}
		</div>
	</div>
{/if}
