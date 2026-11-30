<script lang="ts">
	// One ad as the customer sees it on a screen: the customer screen (hero while idle; panel or strip beside the bill
	// being made), the bill they open from WhatsApp (card), and the small previews on the Ads page (mini). Partner brands always say
	// "Ad · <brand>", so nobody mistakes them for the business's own word.
	import { t } from '#lib/i18n/index.svelte.ts';
	import { shortUrl, type AdBrief } from './ad.ts';

	type Size = 'mini' | 'card' | 'strip' | 'panel' | 'hero';
	// still: the card is part of a picture (the bill sent on WhatsApp), so nothing on it pretends to be tappable.
	let { ad, size = 'card', business = '', still = false }: { ad: AdBrief; size?: Size; business?: string; still?: boolean } = $props();

	const partner = $derived(ad.kind === 'partner');
	const label = $derived(
		partner ? (ad.advertiser ? t('ads.label.partner', { advertiser: ad.advertiser }) : t('ads.label.partner_plain')) : business ? t('ads.label.own_from', { business }) : t('ads.label.own')
	);

	let copied = $state(false);
	async function copy() {
		try {
			await navigator.clipboard.writeText(ad.code);
			copied = true;
			setTimeout(() => (copied = false), 1800);
		} catch {
			copied = false;
		}
	}
</script>

{#snippet tag(extra: string)}
	<p class="font-bold tracking-wide uppercase {partner ? 'text-slate' : 'text-accent-txt'} {extra}">{label}</p>
{/snippet}

{#if size === 'hero'}
	<!-- Idle customer screen: one ad, large and calm. -->
	<article class="grid w-full items-center gap-8 {ad.image_url ? 'md:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] md:gap-12' : ''}">
		{#if ad.image_url}
			<img src={ad.image_url} alt="" class="aspect-[4/3] max-h-[44vh] w-full rounded-3xl object-cover shadow-xl ring-1 ring-rule md:aspect-square md:max-h-[58vh]" />
		{/if}
		<div class="flex min-w-0 flex-col gap-4 {ad.image_url ? '' : 'mx-auto max-w-3xl items-center text-center'}">
			{@render tag('text-sm sm:text-base')}
			<h2 class="font-display text-5xl leading-[1.02] text-balance break-words text-ink sm:text-6xl lg:text-7xl">{ad.title}</h2>
			{#if ad.body}<p class="max-w-2xl text-xl leading-snug text-pretty text-ink-2 sm:text-2xl">{ad.body}</p>{/if}
			{#if ad.code || ad.cta}
				<div class="mt-2 flex flex-wrap items-center gap-x-6 gap-y-3 {ad.image_url ? '' : 'justify-center'}">
					{#if ad.code}
						<p class="rounded-2xl border-2 border-dashed border-accent bg-paper px-6 py-3 text-center">
							<span class="block text-xs font-bold tracking-widest text-slate uppercase">{t('ads.code')}</span>
							<span class="block font-mono text-3xl font-extrabold tracking-[0.12em] text-ink sm:text-4xl">{ad.code}</span>
						</p>
					{/if}
					{#if ad.cta}<p class="text-xl font-bold text-accent-txt sm:text-2xl">{ad.cta}</p>{/if}
				</div>
			{/if}
			{#if ad.url}<p class="text-base font-semibold text-slate [overflow-wrap:anywhere]">{shortUrl(ad.url)}</p>{/if}
		</div>
	</article>
{:else if size === 'panel'}
	<!-- Customer screen while a bill is being made, beside it on a wide screen. -->
	<article class="flex h-full min-h-0 w-full flex-col justify-center gap-3 overflow-hidden rounded-3xl bg-paper p-6 shadow-md ring-1 ring-rule">
		{#if ad.image_url}<img src={ad.image_url} alt="" class="max-h-[30vh] min-h-0 w-full shrink rounded-2xl object-cover" />{/if}
		{@render tag('text-sm')}
		<h2 class="font-display text-4xl leading-[1.05] text-balance break-words lg:text-5xl">{ad.title}</h2>
		{#if ad.body}<p class="line-clamp-4 text-lg leading-snug text-pretty text-ink-2 lg:text-xl">{ad.body}</p>{/if}
		{#if ad.code || ad.cta}
			<div class="mt-1 flex flex-wrap items-center gap-x-4 gap-y-2">
				{#if ad.code}<p class="rounded-xl border-2 border-dashed border-accent px-4 py-1.5 font-mono text-2xl font-extrabold tracking-[0.12em]">{ad.code}</p>{/if}
				{#if ad.cta}<p class="text-lg font-bold text-accent-txt">{ad.cta}</p>{/if}
			</div>
		{/if}
	</article>
{:else if size === 'strip'}
	<!-- Customer screen while a bill is being made: the ad stays in view, smaller. -->
	<article class="flex w-full items-center gap-4 rounded-3xl bg-paper p-4 shadow-md ring-1 ring-rule sm:p-5">
		{#if ad.image_url}<img src={ad.image_url} alt="" class="size-20 shrink-0 rounded-2xl object-cover sm:size-24" />{/if}
		<div class="flex min-w-0 flex-1 flex-col gap-1">
			{@render tag('text-xs')}
			<h2 class="font-display text-2xl leading-tight text-balance break-words sm:text-3xl">{ad.title}</h2>
			{#if ad.body}<p class="line-clamp-2 text-base leading-snug text-ink-2">{ad.body}</p>{/if}
			{#if ad.code || ad.cta}
				<p class="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1.5">
					{#if ad.code}<span class="rounded-lg border-2 border-dashed border-accent px-2.5 py-0.5 font-mono text-lg font-extrabold tracking-widest">{ad.code}</span>{/if}
					{#if ad.cta}<span class="text-base font-bold text-accent-txt">{ad.cta}</span>{/if}
				</p>
			{/if}
		</div>
	</article>
{:else if size === 'mini'}
	<!-- Ads page preview: the customer screen in miniature. -->
	<article class="flex h-full w-full flex-col justify-center gap-1 {ad.image_url ? '' : 'items-center text-center'}">
		{#if ad.image_url}<img src={ad.image_url} alt="" class="mb-0.5 h-9 w-full shrink-0 rounded-md object-cover" />{/if}
		{@render tag('text-[0.5625rem] leading-tight')}
		<p class="line-clamp-2 font-display text-[1.0625rem] leading-[1.05] break-words text-ink">{ad.title}</p>
		{#if ad.body && !ad.image_url}<p class="line-clamp-2 text-[0.625rem] leading-snug text-ink-2">{ad.body}</p>{/if}
		{#if ad.code}<p class="mt-0.5 rounded border border-dashed border-accent px-1.5 font-mono text-[0.625rem] font-extrabold tracking-wider">{ad.code}</p>{/if}
	</article>
{:else}
	<!-- The customer's digital bill. -->
	<article class="flex flex-col gap-3 overflow-hidden rounded-3xl bg-paper p-5 ring-1 ring-rule">
		{#if ad.image_url}<img src={ad.image_url} alt="" class="aspect-[16/9] w-full rounded-2xl object-cover" />{/if}
		{@render tag('text-xs')}
		<h2 class="-mt-1 font-display text-3xl leading-tight text-balance break-words">{ad.title}</h2>
		{#if ad.body}<p class="leading-relaxed text-pretty text-ink-2">{ad.body}</p>{/if}
		{#if ad.code}
			<div class="flex items-center justify-between gap-3 rounded-2xl border-2 border-dashed border-accent-400 bg-accent-100/60 py-2 pr-2 pl-4">
				<p class="min-w-0">
					<span class="block text-xs font-bold tracking-widest text-slate uppercase">{t('ads.code')}</span>
					<span class="block font-mono text-2xl font-extrabold tracking-[0.12em] break-all">{ad.code}</span>
				</p>
				{#if !still}
					<button type="button" class="min-h-11 shrink-0 rounded-lg bg-paper px-3.5 text-sm font-bold text-ink ring-1 ring-rule-2 transition hover:bg-wash" onclick={copy}>
						{copied ? t('common.copied') : t('ads.copy_code')}
					</button>
				{/if}
			</div>
		{/if}
		{#if ad.url && !still}
			<a
				href={ad.url}
				target="_blank"
				rel="noopener noreferrer sponsored"
				class="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-ink px-5 text-base font-bold text-paper transition hover:bg-ink-2"
			>
				{ad.cta || t('ads.open_link')}
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
					><path d="M11 3.75a.75.75 0 0 1 .75-.75h4.5a.75.75 0 0 1 .75.75v4.5a.75.75 0 0 1-1.5 0V5.56l-6.47 6.47a.75.75 0 0 1-1.06-1.06l6.47-6.47h-2.69a.75.75 0 0 1-.75-.75ZM4.5 6.25c0-.41.34-.75.75-.75H8a.75.75 0 0 0 0-1.5H5.25A2.25 2.25 0 0 0 3 6.25v8.5A2.25 2.25 0 0 0 5.25 17h8.5A2.25 2.25 0 0 0 16 14.75V12a.75.75 0 0 0-1.5 0v2.75c0 .41-.34.75-.75.75h-8.5a.75.75 0 0 1-.75-.75v-8.5Z" /></svg
				>
			</a>
		{:else if ad.cta}
			<p class="font-bold text-accent-txt">{ad.cta}</p>
		{/if}
	</article>
{/if}
