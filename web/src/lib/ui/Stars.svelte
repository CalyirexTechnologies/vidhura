<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	// A star rating out of 5, filled to the exact value (4.3 fills four stars and a third of the fifth).
	let { rating, size = 'size-4' }: { rating: number | null | undefined; size?: string } = $props();

	const value = $derived(Math.max(0, Math.min(5, rating ?? 0)));
	const star = 'M10 1.6l2.47 5.2 5.7.72-4.18 3.94 1.06 5.64L10 14.35 4.95 17.1l1.06-5.64L1.83 7.52l5.7-.72L10 1.6Z';
</script>

<span class="inline-flex shrink-0 items-center" role="img" aria-label={t('stars.label', { rating: formatNumber(value, 1) })}>
	{#each [0, 1, 2, 3, 4] as i (i)}
		{@const fill = Math.max(0, Math.min(1, value - i))}
		<span class="relative {size}">
			<svg viewBox="0 0 20 20" class="absolute inset-0 {size} text-rule-2" fill="currentColor" aria-hidden="true"><path d={star} /></svg>
			{#if fill > 0}
				<span class="absolute inset-y-0 left-0 overflow-hidden" style="width: {fill * 100}%">
					<svg viewBox="0 0 20 20" class="{size} max-w-none text-warning" fill="currentColor" aria-hidden="true"><path d={star} /></svg>
				</span>
			{/if}
		</span>
	{/each}
</span>
