<script lang="ts">
	// One ad in the Ads lists: how it looks, whether it is showing, its views and (for partners) what it earns.
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import { briefOf, categoryLabel, payLabel, roundRupees, runsLabel, showing, showingLabel, SHOWING_STYLE, slotLabel, slotsOf, type Ad, type Settings } from './ads.ts';
	import Previews from './Previews.svelte';

	let {
		ad,
		settings,
		business,
		canEdit,
		busy = false,
		onedit,
		ontoggle
	}: { ad: Ad; settings: Settings | null; business: string; canEdit: boolean; busy?: boolean; onedit: () => void; ontoggle: () => void } = $props();

	const partner = $derived(ad.kind === 'partner');
	const shows = $derived(showing(ad, settings));
	const slots = $derived(slotsOf(ad));
	const dim = $derived(shows !== 'live' && shows !== 'scheduled');
</script>

<li class="flex h-full min-w-0 flex-col overflow-hidden rounded-2xl bg-paper ring-1 ring-rule">
	<Previews ad={briefOf(ad)} {slots} {business} {dim} />
	<div class="flex flex-1 flex-col gap-3 p-4">
		<div class="flex items-start justify-between gap-3">
			<div class="min-w-0">
				{#if partner}<p class="truncate text-sm font-semibold text-slate">{ad.advertiser || t('ads.label.partner_plain')}</p>{/if}
				<h3 class="line-clamp-2 text-lg leading-snug font-bold break-words">{ad.title}</h3>
			</div>
			<span class="inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-bold whitespace-nowrap ring-1 {SHOWING_STYLE[shows]}">
				{#if shows === 'live'}<span class="size-1.5 rounded-full bg-current" aria-hidden="true"></span>{/if}
				{showingLabel(shows, ad)}
			</span>
		</div>
		<ul class="flex flex-wrap gap-1.5" aria-label={t('ads.where')}>
			{#each slots as s (s)}
				<li class="rounded-full bg-surface px-2.5 py-1 text-xs font-semibold whitespace-nowrap text-ink-2">{slotLabel(s)}</li>
			{/each}
			{#if ad.category}<li class="rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap text-slate ring-1 ring-rule">{categoryLabel(ad.category)}</li>{/if}
		</ul>
		<dl class="mt-auto grid gap-2 rounded-xl bg-wash p-3 {partner ? 'grid-cols-3' : 'grid-cols-2'}">
			<div class="min-w-0">
				<dt class="text-xs font-semibold text-slate">{t('ads.stat.views')}</dt>
				<dd class="text-base font-extrabold tabular">{formatNumber(ad.views_month)}</dd>
			</div>
			{#if partner}
				<div class="min-w-0">
					<dt class="text-xs font-semibold text-slate">{t('ads.stat.earned')}</dt>
					<dd class="text-base font-extrabold text-success tabular">{roundRupees(ad.earned_month_paise)}</dd>
				</div>
				<div class="min-w-0">
					<dt class="text-xs font-semibold text-slate">{t('ads.stat.pays')}</dt>
					<dd class="text-sm leading-snug font-bold text-pretty">{payLabel(ad.pay, ad.rate_paise)}</dd>
				</div>
			{:else}
				<div class="min-w-0">
					<dt class="text-xs font-semibold text-slate">{t('ads.stat.runs')}</dt>
					<dd class="text-sm leading-snug font-bold text-pretty">{runsLabel(ad)}</dd>
				</div>
			{/if}
		</dl>
		{#if partner && (ad.starts_on || ad.ends_on)}<p class="-mt-1 text-xs text-slate">{runsLabel(ad)}</p>{/if}
	</div>
	{#if canEdit}
		<div class="flex gap-2 border-t border-rule p-3">
			<Button variant="secondary" class="min-h-11 flex-1" onclick={onedit}>{t('common.edit')}</Button>
			{#if ad.status === 'live' || ad.status === 'paused'}
				<Button variant="secondary" class="min-h-11 flex-1" loading={busy} onclick={ontoggle}>
					{ad.status === 'live' ? t('ads.pause') : t('ads.resume')}
				</Button>
			{/if}
		</div>
	{/if}
</li>
