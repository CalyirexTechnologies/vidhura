<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { monthLabel, shiftMonth, thisMonth } from './money.ts';

	// One month at a time: previous / next, plus a quick way back to this month. Future months are not offered.
	let { month = $bindable() }: { month: string } = $props();

	const current = $derived(month === thisMonth());
	const label = $derived(monthLabel(month));
</script>

<div class="flex flex-wrap items-center gap-2" role="group" aria-label={t('money.month')}>
	<div class="flex items-center gap-1">
		<button type="button" class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface" aria-label={t('money.prev_month')} onclick={() => (month = shiftMonth(month, -1))}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.27-5.27a.75.75 0 0 1 0-1.06l5.27-5.27a.75.75 0 0 1 1.06 0Z" /></svg>
		</button>
		<p class="min-w-36 px-2 text-center font-bold" aria-live="polite">{label}</p>
		<button type="button" class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface disabled:opacity-40" aria-label={t('money.next_month')} disabled={current} onclick={() => (month = shiftMonth(month, 1))}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M7.2 15.8a.75.75 0 0 1 0-1.06L11.94 10 7.2 5.26a.75.75 0 1 1 1.06-1.06l5.27 5.27a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 0 1-1.06 0Z" /></svg>
		</button>
	</div>
	{#if !current}
		<button type="button" class="min-h-10 rounded-lg px-2 text-sm font-bold text-accent-txt hover:bg-accent-100" onclick={() => (month = thisMonth())}>{t('money.go_this_month')}</button>
	{/if}
</div>
