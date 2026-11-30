<script lang="ts">
	// A big − n + for how many people: easy to hit with a thumb while holding a tray.
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	let { value = $bindable(2), min = 1, max = 60, label, id }: { value?: number; min?: number; max?: number; label: string; id: string } = $props();

	const btn =
		'grid size-14 shrink-0 place-items-center rounded-2xl bg-paper text-2xl font-bold text-ink ring-1 ring-rule-2 transition hover:bg-wash active:scale-95 disabled:opacity-40 disabled:active:scale-100';
</script>

<div class="flex flex-col gap-2">
	<p id="{id}-label" class="text-sm font-semibold text-ink-2">{label}</p>
	<div class="flex items-center gap-3" role="group" aria-labelledby="{id}-label">
		<button type="button" class={btn} aria-label={t('floor.less')} disabled={value <= min} onclick={() => (value = Math.max(min, value - 1))}>−</button>
		<output class="min-w-16 flex-1 text-center text-4xl font-extrabold tabular" aria-live="polite">{formatNumber(value)}</output>
		<button type="button" class={btn} aria-label={t('floor.more')} disabled={value >= max} onclick={() => (value = Math.min(max, value + 1))}>+</button>
	</div>
</div>
