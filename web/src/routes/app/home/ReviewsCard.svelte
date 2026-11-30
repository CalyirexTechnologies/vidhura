<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Stars from '#lib/ui/Stars.svelte';

	// The Google rating at a glance: the rating, how it moved, and the newest review. Shown only when a location is
	// linked to Google, and only to people who see sales or customers.
	let { location = '' }: { location?: string } = $props();

	type Review = { rating: number | null; when: string; published_at?: string; author: string; text: string };
	type Place = { location: string; location_id: string; name: string; rating: number | null; rating_count: number; rating_change: number | null; reviews: Review[] };

	const allowed = $derived(app.can('reports.sales.view') || app.can('customers.records.view'));
	let places = $state<Place[]>([]);
	let seq = 0;

	async function load(loc: string) {
		const mine = ++seq;
		try {
			const { data } = await api.GET('/api/integrations/google/reviews/', { params: { query: loc ? { location: loc } : {} } });
			if (mine !== seq) return;
			places = ((data as unknown as { places?: Place[] } | undefined)?.places ?? []).filter((p) => p.rating !== null);
		} catch {
			if (mine === seq) places = [];
		}
	}

	$effect(() => {
		const loc = location;
		if (allowed) untrack(() => load(loc));
	});

	const newest = $derived(
		places
			.flatMap((p) => p.reviews.map((r) => ({ ...r, place: p.location })))
			.filter((r) => r.text)
			.sort((a, b) => (b.published_at ?? '').localeCompare(a.published_at ?? ''))[0] ?? null
	);

	function change(p: Place): { text: string; tone: string } | null {
		if (p.rating_change === null || p.rating_change === undefined) return null;
		const d = Math.round(p.rating_change * 10) / 10;
		if (d > 0) return { text: t('home.reviews.up', { n: formatNumber(d, 1) }), tone: 'text-success' };
		if (d < 0) return { text: t('home.reviews.down', { n: formatNumber(-d, 1) }), tone: 'text-danger' };
		return null;
	}
</script>

{#if allowed && places.length}
	<a
		href="/app/loyalty?tab=reviews"
		class="mb-6 flex flex-col gap-4 rounded-2xl bg-paper p-5 ring-1 ring-rule transition hover:ring-rule-2 sm:flex-row sm:items-center"
	>
		<div class="flex shrink-0 flex-col gap-2">
			<span class="eyebrow">{t('home.reviews.title')}</span>
			{#each places as p (p.location_id)}
				{@const ch = change(p)}
				<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
					<span class="text-3xl leading-none font-extrabold tabular">{formatNumber(p.rating ?? 0, 1)}</span>
					<span class="flex flex-col">
						<Stars rating={p.rating} />
						<span class="text-xs text-slate">
							{places.length > 1 ? `${p.location} · ` : ''}{p.rating_count === 1 ? t('home.reviews.count_one') : t('home.reviews.count', { n: formatNumber(p.rating_count) })}{#if ch}{' · '}<span class="font-bold {ch.tone}">{ch.text}</span>{/if}
						</span>
					</span>
				</div>
			{/each}
		</div>
		{#if newest}
			<div class="min-w-0 flex-1 border-rule sm:border-l sm:pl-5">
				<p class="mb-1 flex items-center gap-2 text-xs font-semibold text-slate">
					{t('home.reviews.newest')}
					<Stars rating={newest.rating} size="size-3.5" />
				</p>
				<p class="line-clamp-2 text-sm text-ink-2">“{newest.text}”</p>
				<p class="mt-1 text-xs text-slate">{[newest.author, newest.when].filter(Boolean).join(' · ')}</p>
			</div>
		{/if}
		<span class="inline-flex shrink-0 items-center gap-1 text-sm font-bold text-accent-txt">
			{t('home.reviews.see')}
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg>
		</span>
	</a>
{/if}
