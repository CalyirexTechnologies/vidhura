<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import TemplateIcon from '#lib/ui/TemplateIcon.svelte';
	import MapArt from './MapArt.svelte';
	import type { PlaceDetails } from './places.ts';

	// The left rail of the sign-up card: every step (done, here, still to come) and, at the foot, a "stamp" of the
	// business as it takes shape: a drawn shopfront at first, the place on a map once Google found it.
	let {
		steps,
		at,
		place,
		template,
		name,
		kind
	}: { steps: string[]; at: number; place: PlaceDetails | null; template: string; name: string; kind: string } = $props();
</script>

<div class="flex h-full flex-col">
	<p class="eyebrow mb-4 !text-nav-heading">{t('onb.rail.title')}</p>
	<ol class="flex flex-col gap-0.5">
		{#each steps as s, i (s)}
			<li class="flex min-h-9 items-center gap-3 text-sm" aria-current={i === at ? 'step' : undefined}>
				{#if i < at}
					<span class="grid size-5 shrink-0 place-items-center rounded-full bg-success-100 text-success" aria-hidden="true">
						<svg viewBox="0 0 20 20" class="size-3" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="m5.5 10.5 3 3 6-7" /></svg>
					</span>
					<span class="text-slate">{t(`onb.steps.${s}`)}</span>
				{:else if i === at}
					<span class="grid size-5 shrink-0 place-items-center rounded-full bg-ink text-[0.6875rem] font-semibold text-paper tabular" aria-hidden="true">{i + 1}</span>
					<span class="font-semibold text-ink">{t(`onb.steps.${s}`)}</span>
				{:else}
					<span class="grid size-5 shrink-0 place-items-center" aria-hidden="true"><span class="size-1.5 rounded-full bg-rule-2"></span></span>
					<span class="text-slate/80">{t(`onb.steps.${s}`)}</span>
				{/if}
			</li>
		{/each}
	</ol>

	<!-- The stamp: a tilted card with a perforated frame. -->
	<div class="relative mt-auto pt-10 pr-4 pb-2" aria-hidden="true">
		<div class="relative w-44 -rotate-[5deg] rounded-[0.9rem] bg-paper p-2 shadow-[0_14px_30px_-12px_rgb(28_25_23/0.35)] ring-1 ring-rule transition-transform duration-500 hover:rotate-[-2deg]">
			<div class="pointer-events-none absolute inset-[5px] rounded-[0.6rem] border-[1.5px] border-dashed border-rule-2"></div>
			<div class="relative h-24 overflow-hidden rounded-lg">
				{#if place}
					<MapArt seed={place.place_id} />
				{:else}
					<div class="grid size-full place-items-center bg-linear-to-br from-accent-100 via-[color-mix(in_oklab,var(--color-nav-heading)_12%,white)] to-warning-100">
						<span class="grid size-12 place-items-center rounded-2xl bg-paper/80 text-nav-heading shadow-sm">
							<TemplateIcon template={template} class="size-7" />
						</span>
					</div>
				{/if}
			</div>
			<p class="relative mt-2 truncate px-1 text-[0.8125rem] font-semibold text-ink">{name || t('onb.stamp.placeholder')}</p>
			<p class="relative truncate px-1 pb-0.5 text-[0.6875rem] text-slate">{kind || '·'}</p>
		</div>
		{#if place?.rating}
			<span class="absolute top-7 left-32 rotate-[8deg] rounded-full bg-warning-100 px-2.5 py-1 text-xs font-semibold text-warning shadow-sm ring-1 ring-warning/15">★ {formatNumber(place.rating, 1)}</span>
		{:else if kind}
			<span class="absolute top-7 left-16 max-w-[calc(100%-4rem)] rotate-[8deg] truncate rounded-full bg-accent-100 px-2.5 py-1 text-xs font-semibold text-accent-txt shadow-sm ring-1 ring-accent/15">{kind}</span>
		{/if}
	</div>
</div>
