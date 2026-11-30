<script lang="ts">
	import { onMount } from 'svelte';
	import { cubicOut } from 'svelte/easing';
	import { fly } from 'svelte/transition';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import type { PlaceDetails } from './places.ts';

	// The last screen of sign-up. What Vidhura really set up, counted from the new business and ticked off one line
	// at a time; then the first three things to do, from the same list Home's "Getting started" shows.
	let {
		template,
		place,
		gstin,
		ready = $bindable(false)
	}: { template: string; place: PlaceDetails | null; gstin: string; ready?: boolean } = $props();

	type NextStep = { key: string; title: string; href: string };
	/** Used when Home's list can't be read: the same ground, in the same words. */
	const FALLBACK_NEXT: NextStep[] = [
		{ key: 'menu', title: 'Check your items and prices', href: '/app/catalog' },
		{ key: 'upi', title: 'Add your UPI ID for QR payments', href: '/app/settings/billing' },
		{ key: 'first_bill', title: 'Make your first bill', href: '/app/sell' }
	];

	let lines = $state<string[]>([]);
	let shown = $state(0);
	let nextSteps = $state<NextStep[]>([]);
	const still = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

	onMount(() => {
		let timer: ReturnType<typeof setInterval> | undefined;
		load().then(() => {
			if (still()) {
				shown = lines.length;
				ready = true;
				return;
			}
			timer = setInterval(() => {
				shown += 1;
				if (shown >= lines.length) {
					clearInterval(timer);
					setTimeout(() => (ready = true), 350);
				}
			}, 480);
		});
		return () => clearInterval(timer);
	});

	async function load() {
		const google = place ? (place.rating ? t('onb.done.google', { rating: formatNumber(place.rating, 1) }) : t('onb.done.google_plain')) : '';
		try {
			const [items, categories, roles, resources, checklists, home] = await Promise.all([
				api.GET('/api/catalog/items/'),
				api.GET('/api/catalog/categories/'),
				api.GET('/api/roles/'),
				api.GET('/api/resources/'),
				api.GET('/api/checklists/'),
				api.GET('/api/home/dashboard/').catch(() => null)
			]);
			const start = (home?.data as unknown as { getting_started?: (NextStep & { done: boolean })[] } | undefined)?.getting_started ?? [];
			const open = start.filter((s) => !s.done).slice(0, 3);
			nextSteps = open.length ? open : FALLBACK_NEXT;
			if (!items.data) throw new Error('no items');
			const roleCount = (roles.data ?? []).filter((r) => r.assignable !== false && r.key !== 'ai_manager').length;
			const count = (n: number) => formatNumber(n);
			lines = [
				items.data.length
					? tFirst([`onb.done.line.items.${template}`, 'onb.done.line.items'], '')
							.replace('{items}', count(items.data.length))
							.replace('{categories}', count(categories.data?.length ?? 0))
					: '',
				gstin.trim() ? t('onb.done.line.gst') : t('onb.done.line.gst_later'),
				roleCount ? t('onb.done.line.roles', { count: count(roleCount) }) : '',
				resources.data?.length ? tFirst([`onb.done.line.resources.${template}`, 'onb.done.line.resources'], '').replace('{count}', count(resources.data.length)) : '',
				checklists.data?.length ? t('onb.done.line.checklists', { count: count(checklists.data.length) }) : '',
				google,
				t('onb.done.ai')
			].filter(Boolean);
		} catch {
			nextSteps = nextSteps.length ? nextSteps : FALLBACK_NEXT;
			lines = [tFirst([`onb.done.menu.${template}`, 'onb.done.menu'], ''), t('onb.done.checklists'), google, t('onb.done.billing'), t('onb.done.ai')].filter(Boolean);
		}
	}

	const enter = () => ({ y: 8, opacity: 0, duration: still() ? 0 : 260, easing: cubicOut });
</script>

<div class="flex flex-col gap-8">
	<ul class="flex flex-col gap-1" aria-live="polite" aria-busy={!ready}>
		{#if !lines.length}
			{#each [0, 1, 2, 3] as i (i)}
				<li class="flex min-h-11 items-center gap-3" aria-hidden="true">
					<span class="size-6 shrink-0 animate-pulse rounded-full bg-surface"></span>
					<span class="h-3.5 w-48 animate-pulse rounded-full bg-surface"></span>
				</li>
			{/each}
		{:else}
			{#each lines as line, i (i)}
				{#if i <= shown}
					<li class="flex min-h-11 items-center gap-3" in:fly={enter()}>
						{#if i < shown}
							<span class="grid size-6 shrink-0 place-items-center rounded-full bg-success text-paper" aria-hidden="true">
								<svg viewBox="0 0 20 20" class="size-3.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="m5.5 10.5 3 3 6-7" /></svg>
							</span>
							<span class="text-[0.9375rem] text-ink">{line}</span>
						{:else}
							<span class="grid size-6 shrink-0 place-items-center" aria-hidden="true">
								<span class="size-5 animate-spin rounded-full border-2 border-ink border-r-transparent"></span>
							</span>
							<span class="text-[0.9375rem] text-slate">{line}</span>
						{/if}
					</li>
				{/if}
			{/each}
		{/if}
	</ul>

	{#if ready && nextSteps.length}
		<section aria-labelledby="onb-start" in:fly={enter()}>
			<h2 id="onb-start" class="eyebrow mb-3 !text-nav-heading">{t('onb.done.start_title')}</h2>
			<ol class="overflow-hidden rounded-2xl bg-paper ring-1 ring-rule">
				{#each nextSteps as s, i (s.key)}
					<li class="border-b border-rule last:border-b-0">
						<a href={s.href} class="group flex min-h-16 items-center gap-4 px-4 py-3 transition hover:bg-wash sm:px-5">
							<span class="grid size-8 shrink-0 place-items-center rounded-full bg-wash text-sm font-semibold text-ink-2 ring-1 ring-rule tabular" aria-hidden="true">{i + 1}</span>
							<span class="min-w-0 flex-1 font-medium text-ink">{tFirst([`home.start.${s.key}`], s.title)}</span>
							<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition group-hover:translate-x-0.5" fill="currentColor" aria-hidden="true"
								><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
							>
						</a>
					</li>
				{/each}
			</ol>
		</section>
	{/if}
</div>
