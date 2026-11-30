<script lang="ts">
	// The ad at the bottom of a paid bill, for the thermal printer: black on white, a dashed box, no pictures, sized
	// in em so it follows the bill's own type (and fits 58 mm and 80 mm rolls).
	import { t } from '#lib/i18n/index.svelte.ts';
	import { shortUrl, type AdBrief } from './ad.ts';

	let { ad }: { ad: AdBrief } = $props();
</script>

<section class="mt-3 border border-dashed border-black px-[0.8em] py-[0.7em] text-center text-black break-inside-avoid" aria-label={t('ads.receipt_aria')}>
	{#if ad.kind === 'partner'}
		<p class="text-[0.84em] font-bold tracking-wider uppercase">{ad.advertiser ? t('ads.label.partner', { advertiser: ad.advertiser }) : t('ads.label.partner_plain')}</p>
	{/if}
	<p class="text-[1.08em] leading-tight font-extrabold text-balance {ad.kind === 'partner' ? 'mt-[0.3em]' : ''}">{ad.title}</p>
	{#if ad.body}<p class="mt-[0.25em] text-[0.92em] leading-snug text-pretty">{ad.body}</p>{/if}
	{#if ad.code}
		<p class="mx-auto mt-[0.6em] w-fit max-w-full border-2 border-black px-[0.9em] py-[0.25em] text-[1.12em] font-extrabold tracking-[0.15em] break-all">{ad.code}</p>
	{/if}
	{#if ad.cta}<p class="mt-[0.45em] text-[0.88em] font-bold">{ad.cta}</p>{/if}
	{#if ad.url}<p class="mt-[0.2em] text-[0.84em] [overflow-wrap:anywhere]">{shortUrl(ad.url)}</p>{/if}
</section>
