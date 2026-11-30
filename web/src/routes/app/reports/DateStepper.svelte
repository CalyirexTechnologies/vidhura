<script lang="ts">
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { parseIso, shiftDate, today } from './report.ts';

	// One day at a time: previous / pick / next, plus a quick way back to today.
	let { date = $bindable(), id }: { date: string; id: string } = $props();

	const isToday = $derived(date === today());
	// A cleared date input gives '' (the reports wait for a real date).
	const label = $derived(
		date ? new Intl.DateTimeFormat(i18n.locale, { weekday: 'long', day: 'numeric', month: 'long' }).format(parseIso(date)) : ''
	);
</script>

<div class="flex flex-wrap items-center gap-2">
	<div class="flex items-center gap-1">
		<button type="button" class="grid size-10 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface" aria-label={t('reports.prev_day')} onclick={() => (date = shiftDate(date || today(), -1))}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.27-5.27a.75.75 0 0 1 0-1.06l5.27-5.27a.75.75 0 0 1 1.06 0Z" /></svg>
		</button>
		<label class="sr-only" for={id}>{t('reports.date')}</label>
		<input {id} type="date" class="input w-auto py-2 tabular" max={today()} bind:value={date} />
		<button type="button" class="grid size-10 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface disabled:opacity-40" aria-label={t('reports.next_day')} disabled={isToday} onclick={() => (date = shiftDate(date || today(), 1))}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M7.2 15.8a.75.75 0 0 1 0-1.06L11.94 10 7.2 5.26a.75.75 0 1 1 1.06-1.06l5.27 5.27a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 0 1-1.06 0Z" /></svg>
		</button>
	</div>
	<span class="text-sm font-semibold text-ink-2">{isToday ? t('reports.today_label', { date: label }) : label}</span>
	{#if !isToday}
		<button type="button" class="rounded-lg px-2 py-1 text-sm font-bold text-accent-txt hover:bg-accent-100" onclick={() => (date = today())}>{t('reports.go_today')}</button>
	{/if}
</div>
