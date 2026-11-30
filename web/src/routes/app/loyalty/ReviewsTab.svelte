<script lang="ts">
	import { onMount } from 'svelte';
	import { askHref } from '#lib/ai/command.svelte.ts';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import Stars from '#lib/ui/Stars.svelte';
	import LoadError from './LoadError.svelte';
	import PlaceFinder from './PlaceFinder.svelte';
	import { call, problem, type Place, type Review, type Reviews } from './loyalty.ts';

	// Each location's Google rating and its latest reviews (Google shares up to five), newest first. Low ones
	// get a quick way to reply on Google, or to ask Vidhura for a draft. Locations not linked yet can be found.
	let data = $state<Reviews | null>(null);
	let loading = $state(true);
	let error = $state('');

	const canLink = $derived(app.can('business.locations.manage'));
	const canAsk = $derived(app.can('ai.chat.use'));
	const multi = $derived((app.session?.locations.length ?? 0) > 1);

	async function load() {
		loading = true;
		const res = await call(api.GET('/api/integrations/google/reviews/'));
		loading = false;
		if (res.data) {
			data = res.data as unknown as Reviews;
			error = '';
		} else error = problem(res);
	}

	onMount(load);

	const unlinked = $derived((app.session?.locations ?? []).filter((l) => !data?.places.some((p) => p.location_id === l.id)));
	const isLow = (r: Review) => (r.rating ?? 5) <= 2;

	function change(p: Place): { text: string; tone: string } | null {
		if (p.rating_change === null || p.rating_change === undefined) return null;
		const d = Math.round(p.rating_change * 10) / 10;
		if (d > 0) return { text: t('loy.rev.up', { n: formatNumber(d, 1) }), tone: 'bg-success-100 text-success' };
		if (d < 0) return { text: t('loy.rev.down', { n: formatNumber(-d, 1) }), tone: 'bg-danger-100 text-danger' };
		return { text: t('loy.rev.same'), tone: 'bg-surface text-slate' };
	}
</script>

{#if loading && !data}
	<div class="flex flex-col gap-4" aria-busy="true" aria-label={t('common.loading')}>
		<div class="h-40 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
		<div class="h-64 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
	</div>
{:else if error && !data}
	<LoadError message={error} onretry={load} />
{:else if data}
	<div class="flex flex-col gap-6">
		{#if !data.available && !data.places.length}
			<Notice kind="info">{t('loy.rev.not_connected')}</Notice>
		{/if}

		{#each data.places as place (place.location_id)}
			{@const ch = change(place)}
			<section class="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]" aria-labelledby="loy-rev-{place.location_id}">
				<div class="h-fit rounded-2xl bg-paper p-5 ring-1 ring-rule">
					<p class="eyebrow mb-1">{multi ? place.location : t('loy.rev.on_google')}</p>
					<h2 id="loy-rev-{place.location_id}" class="text-lg font-extrabold">{place.name}</h2>
					{#if place.rating !== null}
						<div class="mt-3 flex flex-wrap items-end gap-x-3 gap-y-1">
							<p class="text-5xl leading-none font-extrabold tabular">{formatNumber(place.rating, 1)}</p>
							<div class="pb-1">
								<Stars rating={place.rating} size="size-5" />
								<p class="text-sm text-slate">{place.rating_count === 1 ? t('loy.rev.count_one') : t('loy.rev.count', { n: formatNumber(place.rating_count) })}</p>
							</div>
						</div>
						<div class="mt-3 flex flex-wrap gap-2">
							{#if ch}<span class="rounded-full px-2.5 py-1 text-xs font-bold {ch.tone}">{ch.text}</span>{/if}
							{#if place.new_ratings}
								<span class="rounded-full bg-info-100 px-2.5 py-1 text-xs font-bold text-info">{place.new_ratings === 1 ? t('loy.rev.new_one') : t('loy.rev.new', { n: formatNumber(place.new_ratings) })}</span>
							{/if}
						</div>
					{:else}
						<p class="mt-2 text-sm text-slate">{t('loy.rev.no_rating')}</p>
					{/if}
					{#if place.maps_url}
						<a href={place.maps_url} target="_blank" rel="noopener noreferrer" class="mt-4 inline-flex min-h-10 items-center gap-1.5 text-sm font-bold text-accent-txt underline-offset-2 hover:underline">
							{t('loy.rev.open_google')}
							<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M11 3a.75.75 0 0 0 0 1.5h3.44l-6.22 6.22a.75.75 0 1 0 1.06 1.06l6.22-6.22V9a.75.75 0 0 0 1.5 0V3.75A.75.75 0 0 0 16.25 3H11ZM4.5 6.25c0-.41.34-.75.75-.75H8a.75.75 0 0 0 0-1.5H5.25A2.25 2.25 0 0 0 3 6.25v8.5A2.25 2.25 0 0 0 5.25 17h8.5A2.25 2.25 0 0 0 16 14.75V12a.75.75 0 0 0-1.5 0v2.75c0 .41-.34.75-.75.75h-8.5a.75.75 0 0 1-.75-.75v-8.5Z" /></svg>
						</a>
					{/if}
				</div>

				<div class="min-w-0">
					<h3 class="mb-2 text-sm font-bold text-ink-2">{t('loy.rev.latest')}</h3>
					{#if !place.reviews.length}
						<p class="rounded-2xl bg-paper p-5 text-sm text-slate ring-1 ring-rule">{t('loy.rev.none')}</p>
					{:else}
						<ul class="flex flex-col gap-2">
							{#each place.reviews as review, i (i)}
								<li class="rounded-2xl bg-paper p-4 ring-1 {isLow(review) ? 'ring-danger/40' : 'ring-rule'}">
									<div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
										<Stars rating={review.rating} />
										<span class="text-xs text-slate">{[review.author, review.when].filter(Boolean).join(' · ')}</span>
									</div>
									{#if review.text}<p class="mt-2 text-sm leading-relaxed whitespace-pre-line">{review.text}</p>{/if}
									{#if isLow(review)}
										<div class="mt-3 flex flex-wrap gap-2">
											{#if place.maps_url}
												<a href={place.maps_url} target="_blank" rel="noopener noreferrer" class="inline-flex min-h-10 items-center rounded-lg bg-paper px-3 text-sm font-bold text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2)] hover:bg-accent-100">{t('loy.rev.reply_google')}</a>
											{/if}
											{#if canAsk}
												<a href={askHref('/app/loyalty')} class="inline-flex min-h-10 items-center gap-1.5 rounded-lg px-3 text-sm font-bold text-accent-txt hover:bg-accent-100">
													<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M10 1.5a.75.75 0 0 1 .72.54l1.1 3.84a3 3 0 0 0 2.05 2.05l3.84 1.1a.75.75 0 0 1 0 1.44l-3.84 1.1a3 3 0 0 0-2.05 2.05l-1.1 3.84a.75.75 0 0 1-1.44 0l-1.1-3.84a3 3 0 0 0-2.05-2.05l-3.84-1.1a.75.75 0 0 1 0-1.44l3.84-1.1a3 3 0 0 0 2.05-2.05l1.1-3.84A.75.75 0 0 1 10 1.5Z" /></svg>
													{t('loy.rev.draft')}
												</a>
											{/if}
										</div>
									{/if}
								</li>
							{/each}
						</ul>
						<p class="mt-2 text-xs text-slate">{t('loy.rev.five')}</p>
					{/if}
				</div>
			</section>
		{/each}

		{#if unlinked.length && (data.available || data.places.length)}
			<section aria-labelledby="loy-find-title">
				<h2 id="loy-find-title" class="mb-1 text-lg font-extrabold">{t('loy.find.title')}</h2>
				<p class="mb-3 text-sm text-slate">{t('loy.find.intro')}</p>
				{#if canLink}
					<div class="flex flex-col gap-3">
						{#each unlinked as location (location.id)}<PlaceFinder {location} onlinked={load} />{/each}
					</div>
				{:else}
					<Notice kind="info">{t('loy.find.ask_owner', { names: unlinked.map((l) => l.name).join(', ') })}</Notice>
				{/if}
			</section>
		{/if}
	</div>
{/if}
