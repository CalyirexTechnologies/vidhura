<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import { isoDate, rangeProblem, shiftDate, today } from './report.ts';

	// A period of up to a year: quick picks first (the ones people reach for), then any two dates.
	let { start = $bindable(), end = $bindable(), id }: { start: string; end: string; id: string } = $props();

	const now = new Date();
	const presets = [
		{ key: 'd7', days: 7, start: shiftDate(today(), -6), end: today() },
		{ key: 'd30', days: 30, start: shiftDate(today(), -29), end: today() },
		{ key: 'd90', days: 90, start: shiftDate(today(), -89), end: today() },
		{ key: 'this', days: 0, start: isoDate(new Date(now.getFullYear(), now.getMonth(), 1)), end: today() },
		{
			key: 'last',
			days: 0,
			start: isoDate(new Date(now.getFullYear(), now.getMonth() - 1, 1)),
			end: isoDate(new Date(now.getFullYear(), now.getMonth(), 0))
		}
	];
	const problem = $derived(rangeProblem(start, end));
</script>

<div class="mb-5 flex flex-col gap-3">
	<div class="flex flex-wrap gap-1.5" role="group" aria-label={t('reports.range.period')}>
		{#each presets as p (p.key)}
			{@const on = start === p.start && end === p.end}
			<button
				type="button"
				aria-pressed={on}
				onclick={() => ((start = p.start), (end = p.end))}
				class="min-h-10 rounded-full px-3.5 py-1.5 text-sm font-bold ring-1 {on ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
			>{p.days ? t('reports.range.last_days', { days: p.days }) : t(`reports.range.${p.key}_month`)}</button>
		{/each}
	</div>
	<div class="flex flex-wrap items-end gap-2">
		<label class="flex flex-col gap-1 text-sm font-semibold text-ink-2" for="{id}-from">
			{t('reports.gst.from')}
			<input id="{id}-from" type="date" class="input w-auto py-2 tabular" max={today()} bind:value={start} aria-invalid={!!problem} />
		</label>
		<label class="flex flex-col gap-1 text-sm font-semibold text-ink-2" for="{id}-to">
			{t('reports.gst.to')}
			<input id="{id}-to" type="date" class="input w-auto py-2 tabular" max={today()} bind:value={end} aria-invalid={!!problem} />
		</label>
	</div>
	{#if problem}
		<Notice kind="warning">{problem === 'order' ? t('reports.gst.bad_range') : t('reports.range.too_long')}</Notice>
	{/if}
</div>
