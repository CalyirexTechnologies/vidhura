<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import LoadFailed from './LoadFailed.svelte';
	import { dateLabel, offerLive, offerRules, run, sayProblem, today, type Offer } from './marketing.ts';
	import OfferSheet from './OfferSheet.svelte';

	// Offer codes customers show at the counter: what each gives, how often it was used, on or off.
	let { data }: { data: MarketingData } = $props();

	let sheetOpen = $state(false);
	let sheetId = $state<string | null>(null);
	let busy = $state<string | null>(null);
	let problem = $state('');

	onMount(() => data.loadOffers(true));

	const on = $derived(data.offers.filter((o) => o.is_active !== false));
	const off = $derived(data.offers.filter((o) => o.is_active === false));

	function open(id: string | null) {
		sheetId = id;
		sheetOpen = true;
	}

	async function toggle(o: Offer) {
		busy = o.id;
		problem = '';
		const res = await run(api.PATCH('/api/marketing/offers/{id}/', { params: { path: { id: o.id } }, body: { is_active: o.is_active === false } }));
		busy = null;
		if (res.data) data.putOffer(res.data);
		else problem = sayProblem(res.problem);
	}

	/** "Till 30 Nov", "Ended 1 Nov", "From 1 Dec", or nothing. */
	function validity(o: Offer): string {
		const day = today();
		if (o.valid_from && day < o.valid_from) return t('mkt.offer.starts', { date: dateLabel(o.valid_from) });
		if (o.valid_until && day > o.valid_until) return t('mkt.offer.ended', { date: dateLabel(o.valid_until) });
		if (o.valid_until) return t('mkt.offer.till', { date: dateLabel(o.valid_until) });
		return '';
	}

	function usesLabel(o: Offer): string {
		if (o.max_uses) return t('mkt.offer.uses_of', { n: formatNumber(o.uses), max: formatNumber(o.max_uses) });
		if (!o.uses) return t('mkt.offer.uses_none');
		return o.uses === 1 ? t('mkt.offer.uses_one') : t('mkt.offer.uses', { n: formatNumber(o.uses) });
	}
</script>

{#snippet row(o: Offer)}
	{@const live = offerLive(o)}
	<li class="flex items-stretch gap-2 rounded-2xl bg-paper ring-1 ring-rule transition hover:ring-rule-2">
		<button type="button" class="flex min-w-0 flex-1 flex-col gap-1 p-4 text-left" onclick={() => open(o.id)}>
			<span class="flex flex-wrap items-center gap-2">
				<span class="rounded-lg bg-wash px-2 py-0.5 font-extrabold tracking-wider [overflow-wrap:anywhere]">{o.code}</span>
				{#if o.source === 'influencer'}<span class="rounded-full bg-info-100 px-2 py-0.5 text-xs font-bold text-info">{t('mkt.offer.src.influencer')}</span>{/if}
				{#if o.source === 'ai_proposal'}<span class="rounded-full bg-accent-100 px-2 py-0.5 text-xs font-bold text-accent-txt">{t('mkt.offer.src.ai')}</span>{/if}
				{#if o.is_active !== false && !live}<span class="rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold text-warning">{t('mkt.offer.not_live')}</span>{/if}
			</span>
			<span class="block truncate font-bold">{o.name}</span>
			<span class="block text-sm text-slate">{offerRules(o)}</span>
			<span class="block text-sm text-slate tabular">{[usesLabel(o), validity(o)].filter(Boolean).join(' · ')}</span>
		</button>
		<div class="flex shrink-0 items-center pr-4">
			<button
				type="button"
				role="switch"
				aria-checked={o.is_active !== false}
				aria-label={t('mkt.offer.switch', { code: o.code })}
				disabled={busy === o.id}
				onclick={() => toggle(o)}
				class="relative h-7 w-12 rounded-full transition disabled:opacity-50 {o.is_active !== false ? 'bg-success' : 'bg-rule-2'}"
			>
				<span class="absolute top-1 left-1 size-5 rounded-full bg-paper shadow transition {o.is_active !== false ? 'translate-x-5' : ''}"></span>
			</button>
		</div>
	</li>
{/snippet}

{#if data.offersState !== 'ready' && !data.offers.length && data.offersState !== 'error'}
	<ul class="flex flex-col gap-2" aria-hidden="true">
		{#each [0, 1, 2] as i (i)}<li class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></li>{/each}
	</ul>
	<p class="sr-only" role="status">{t('common.loading')}</p>
{:else if data.offersState === 'error' && !data.offers.length}
	<LoadFailed message={data.offersError} onretry={() => data.loadOffers(true)} />
{:else}
	<div class="mb-5 flex flex-wrap items-end justify-between gap-3">
		<p class="max-w-xl text-sm text-slate">{t('mkt.offer.intro')}</p>
		<Button onclick={() => open(null)}>{t('mkt.offer.new')}</Button>
	</div>
	{#if problem}<div class="mb-4"><Notice kind="danger">{problem}</Notice></div>{/if}

	{#if !data.offers.length}
		<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
			<p class="text-slate">{t('mkt.offer.empty')}</p>
			<Button onclick={() => open(null)}>{t('mkt.offer.add_first')}</Button>
		</div>
	{:else}
		<ul class="grid grid-cols-1 gap-2 lg:grid-cols-2">
			{#each on as o (o.id)}{@render row(o)}{/each}
		</ul>
		{#if off.length}
			<h2 class="eyebrow mt-6 mb-2">{t('mkt.offer.off_title')}</h2>
			<ul class="grid grid-cols-1 gap-2 lg:grid-cols-2">
				{#each off as o (o.id)}{@render row(o)}{/each}
			</ul>
		{/if}
	{/if}
{/if}

<OfferSheet bind:open={sheetOpen} offerId={sheetId} {data} />
