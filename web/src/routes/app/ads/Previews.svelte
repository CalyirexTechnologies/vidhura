<script lang="ts">
	// How an ad looks to the customer: on the customer screen (a small tablet) and at the bottom of the bill (a strip
	// of thermal paper). A place the ad does not use says so, so every card has the same two panes.
	import type { AdBrief } from '#lib/display/ad.ts';
	import AdCard from '#lib/display/AdCard.svelte';
	import ReceiptAd from '#lib/display/ReceiptAd.svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { Slot } from './ads.ts';

	let { ad, slots, business = '', dim = false }: { ad: AdBrief; slots: Slot[]; business?: string; dim?: boolean } = $props();

	const onScreen = $derived(slots.includes('customer_screen'));
	const onBill = $derived(slots.includes('receipt') || slots.includes('ebill'));
</script>

{#snippet notHere(text: string)}
	<p class="grid h-full place-items-center px-2 text-center text-xs font-semibold text-slate">{text}</p>
{/snippet}

<div class="grid h-48 grid-cols-2 grid-rows-[minmax(0,1fr)] gap-3 border-b border-rule bg-wash p-3 {dim ? 'opacity-60 saturate-50' : ''}" aria-hidden="true">
	<figure class="flex min-w-0 flex-col gap-1.5">
		<figcaption class="truncate text-[0.6875rem] font-bold tracking-wide text-slate uppercase">{t('ads.preview.screen')}</figcaption>
		<div class="relative min-h-0 flex-1 overflow-hidden rounded-xl bg-paper px-2.5 pt-5 pb-2.5 shadow-sm ring-[3px] ring-ink/85">
			{#if onScreen}
				<p class="absolute inset-x-2.5 top-1.5 truncate text-[0.5rem] font-bold text-slate">{business}</p>
				<AdCard {ad} size="mini" />
			{:else}
				{@render notHere(t('ads.preview.not_screen'))}
			{/if}
		</div>
	</figure>
	<figure class="flex min-w-0 flex-col gap-1.5">
		<figcaption class="truncate text-[0.6875rem] font-bold tracking-wide text-slate uppercase">{t('ads.preview.bill')}</figcaption>
		<div class="relative flex min-h-0 flex-1 flex-col justify-end overflow-hidden bg-white px-2 pb-2 font-mono text-[0.5625rem] leading-snug text-black shadow-sm ring-1 ring-rule">
			{#if onBill}
				<!-- The bill above the ad, cut off at the top like a strip from the roll. -->
				<div class="flex justify-between gap-1"><span>{t('ads.preview.line')}</span><span>₹180.00</span></div>
				<hr class="my-1 border-dashed border-black" />
				<div class="flex justify-between gap-1 font-extrabold"><span>{t('ads.preview.total')}</span><span>₹189.00</span></div>
				<div class="[&>section]:mt-1.5"><ReceiptAd {ad} /></div>
			{:else}
				{@render notHere(t('ads.preview.not_bill'))}
			{/if}
		</div>
	</figure>
</div>
