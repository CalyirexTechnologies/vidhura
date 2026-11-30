<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import MapArt from './MapArt.svelte';
	import { hoursToday, phoneText, splitHours, type PlaceDetails } from './places.ts';

	// "We found your business on Google": the hero moment of sign-up. The business as Google knows it, before
	// anything is created.
	let { place, onedit, onsearch }: { place: PlaceDetails; onedit: () => void; onsearch: () => void } = $props();

	const today = $derived(hoursToday(place.hours));
	const stars = $derived(place.rating ? Math.max(0, Math.min(5, place.rating)) : 0);
	const reviews = $derived(
		!place.rating_count ? t('onb.found.no_reviews') : place.rating_count === 1 ? t('onb.found.reviews_one') : t('onb.found.reviews', { count: formatNumber(place.rating_count) })
	);
	const cityLine = $derived([place.city, place.pincode].filter(Boolean).join(' '));
	/** Google's own label for the place ("cafe", "beauty_salon"), as words. */
	const kind = $derived(place.primary_type ? place.primary_type.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()) : '');
</script>

<article class="overflow-hidden rounded-3xl bg-paper shadow-xl ring-1 ring-rule" aria-labelledby="place-name">
	<div class="relative h-36 overflow-hidden sm:h-44">
		<MapArt seed={place.place_id} />
		<p class="absolute top-3 left-3 inline-flex items-center gap-1.5 rounded-full bg-paper/95 py-1.5 pr-3 pl-2 text-xs font-semibold text-success shadow-sm ring-1 ring-rule backdrop-blur">
			<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="currentColor" aria-hidden="true"
				><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
			>
			{t('onb.found.eyebrow')}
		</p>
		{#if place.maps_url}
			<a
				href={place.maps_url}
				target="_blank"
				rel="noopener noreferrer"
				class="absolute right-3 bottom-3 inline-flex min-h-9 items-center gap-1.5 rounded-full bg-paper/95 px-3 text-xs font-semibold text-ink-2 shadow-sm ring-1 ring-rule backdrop-blur transition hover:text-ink"
			>
				{t('onb.found.maps')}
				<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true"
					><path d="M11 3.5a.75.75 0 0 1 .75-.75h5a.75.75 0 0 1 .75.75v5a.75.75 0 0 1-1.5 0V5.31l-6.22 6.22a.75.75 0 1 1-1.06-1.06l6.22-6.22h-3.19A.75.75 0 0 1 11 3.5ZM4.75 6a.25.25 0 0 0-.25.25v9c0 .14.11.25.25.25h9a.25.25 0 0 0 .25-.25v-4.5a.75.75 0 0 1 1.5 0v4.5A1.75 1.75 0 0 1 13.75 17h-9A1.75 1.75 0 0 1 3 15.25v-9C3 5.28 3.78 4.5 4.75 4.5h4.5a.75.75 0 0 1 0 1.5h-4.5Z" /></svg
				>
			</a>
		{/if}
	</div>

	<div class="flex flex-col gap-5 p-5 sm:p-7">
		<div>
			{#if kind}<p class="eyebrow mb-1.5">{kind}</p>{/if}
			<h2 id="place-name" class="font-display text-[2rem] leading-[1.08] font-normal tracking-normal break-words [font-size-adjust:0.57]">{place.name}</h2>
			{#if place.rating}
				<p class="mt-2.5 flex flex-wrap items-center gap-x-2.5 gap-y-1">
					<span class="relative inline-block text-xl leading-none tracking-[0.06em]" aria-hidden="true">
						<span class="text-rule-2">★★★★★</span>
						<span class="absolute inset-y-0 left-0 overflow-hidden whitespace-nowrap text-warning" style="width: {(stars / 5) * 100}%">★★★★★</span>
					</span>
					<span class="text-lg font-semibold tabular">{formatNumber(place.rating, 1)}</span>
					<span class="text-sm text-slate">{reviews}</span>
					<span class="sr-only">{t('onb.found.rating_sr', { rating: formatNumber(place.rating, 1) })}</span>
				</p>
			{:else}
				<p class="mt-1.5 text-sm text-slate">{t('onb.found.no_reviews')}</p>
			{/if}
		</div>

		<dl class="flex flex-col divide-y divide-rule rounded-2xl bg-wash px-4 text-sm ring-1 ring-rule">
			<div class="flex gap-3 py-3">
				<dt class="sr-only">{t('onb.loc.address1')}</dt>
				<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
					><path fill-rule="evenodd" d="M10 1.75a6.25 6.25 0 0 0-6.25 6.25c0 4.5 5.2 9.36 5.73 9.85a.75.75 0 0 0 1.04 0c.53-.49 5.73-5.35 5.73-9.85A6.25 6.25 0 0 0 10 1.75Zm0 8.5a2.25 2.25 0 1 0 0-4.5 2.25 2.25 0 0 0 0 4.5Z" clip-rule="evenodd" /></svg
				>
				<dd class="min-w-0 text-ink-2 break-words">
					{[place.address_line1, place.address_line2, cityLine].filter(Boolean).join(', ')}
				</dd>
			</div>
			{#if place.phone}
				<div class="flex gap-3 py-3">
					<dt class="sr-only">{t('onb.loc.phone')}</dt>
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
						><path d="M3.6 2.5h2.6c.4 0 .7.3.8.6l.8 3.2c.1.3 0 .6-.2.8L6.2 8.6a11 11 0 0 0 5.2 5.2l1.5-1.4c.2-.2.5-.3.8-.2l3.2.8c.3.1.6.4.6.8v2.6c0 .5-.4.9-.9.9A14.5 14.5 0 0 1 2.7 3.4c0-.5.4-.9.9-.9Z" /></svg
					>
					<dd class="text-ink-2 tabular">{phoneText(place.phone)}</dd>
				</div>
			{/if}
			{#if place.hours.length}
				<div class="flex gap-3 py-3">
					<dt class="sr-only">{t('onb.found.hours')}</dt>
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
						><path fill-rule="evenodd" d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm.75 4a.75.75 0 0 0-1.5 0v4c0 .2.08.39.22.53l2.5 2.5a.75.75 0 1 0 1.06-1.06l-2.28-2.28V6Z" clip-rule="evenodd" /></svg
					>
					<dd class="min-w-0 flex-1">
						<details class="group">
							<summary class="flex cursor-pointer list-none items-center justify-between gap-2 text-ink-2">
								<span>{today ? t('onb.found.today', { hours: today.times }) : t('onb.found.hours')}</span>
								<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition group-open:rotate-180" fill="currentColor" aria-hidden="true"
									><path d="M5.2 7.2a.75.75 0 0 1 1.06 0L10 10.94l3.74-3.74a.75.75 0 1 1 1.06 1.06l-4.27 4.27a.75.75 0 0 1-1.06 0L5.2 8.26a.75.75 0 0 1 0-1.06Z" /></svg
								>
								<span class="sr-only">{t('onb.found.hours')}</span>
							</summary>
							<ul class="mt-2.5 flex flex-col gap-1">
								{#each place.hours as line, i (i)}
									{@const h = splitHours(line)}
									<li class="flex flex-wrap justify-between gap-x-4 {today && h.day === today.day ? 'font-semibold text-ink' : 'text-ink-2'}">
										<span>{h.day}</span><span class="tabular">{h.times}</span>
									</li>
								{/each}
							</ul>
						</details>
					</dd>
				</div>
			{/if}
		</dl>

		<p class="flex items-start gap-2.5 text-sm text-ink-2">
			<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-warning" fill="currentColor" aria-hidden="true"
				><path d="M10 1.75l2.47 5.01 5.53.8-4 3.9.94 5.5L10 14.36l-4.94 2.6.94-5.5-4-3.9 5.53-.8L10 1.75Z" /></svg
			>
			{t('onb.found.follows')}
		</p>

		<div class="flex flex-wrap gap-x-1 gap-y-1 border-t border-rule pt-3">
			<button type="button" class="inline-flex min-h-11 items-center gap-1.5 rounded-lg px-2.5 text-sm font-semibold text-ink-2 transition hover:bg-surface hover:text-ink" onclick={onedit}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
					><path d="M13.6 2.9a1.75 1.75 0 0 1 2.47 0l1.03 1.03a1.75 1.75 0 0 1 0 2.47l-9.4 9.4a1 1 0 0 1-.46.26l-3.5.9a.75.75 0 0 1-.91-.91l.9-3.5a1 1 0 0 1 .26-.46l9.6-9.2Z" /></svg
				>
				{t('onb.found.edit')}
			</button>
			<button type="button" class="inline-flex min-h-11 items-center rounded-lg px-2.5 text-sm font-semibold text-ink-2 transition hover:bg-surface hover:text-ink" onclick={onsearch}
				>{t('onb.found.not_mine')}</button
			>
		</div>
	</div>
</article>
