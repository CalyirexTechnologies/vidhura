<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { AiBill } from '#lib/ai/bill.ts';
	import { inrPaise } from '../types.ts';
	import Frame from './Frame.svelte';

	// A dictated order for the Sell screen: nothing is charged until the cashier takes payment there.
	let { bill, onsell, onclose }: { bill: AiBill; onsell: () => void; onclose?: () => void } = $props();

	const total = $derived(bill.lines.reduce((s, l) => s + (l.price_paise ?? 0) * l.qty, 0));
</script>

<Frame title={t('focus.v.order')} note={bill.table?.name ?? ''} {onclose}>
	<ul class="space-y-2">
		{#each bill.lines as line, i (i)}
			<li class="flex items-baseline gap-3 text-[0.9375rem]">
				<span class="w-7 shrink-0 text-[var(--focus-mute)] tabular-nums">{formatNumber(line.qty)}×</span>
				<span class="min-w-0 flex-1 truncate text-white">
					{line.name}
					{#if line.sold_out}<span class="ml-1 text-xs text-[var(--focus-hot)]">({t('focus.order.sold_out')})</span>{/if}
				</span>
				<span class="shrink-0 text-[var(--focus-ink-2)] tabular-nums">{inrPaise((line.price_paise ?? 0) * line.qty)}</span>
			</li>
		{/each}
	</ul>
	<div class="mt-4 flex items-baseline justify-between border-t border-dashed border-white/15 pt-3">
		<span class="text-sm text-[var(--focus-mute)]">{t('focus.bill.about')}</span>
		<span class="text-2xl font-semibold tracking-tight text-white tabular-nums">{inrPaise(total)}</span>
	</div>
	<p class="mt-2 text-xs text-[var(--focus-mute)]">{t('focus.order.note')}</p>
	<button class="focus-yes mt-3 w-full" onclick={onsell}>{t('focus.order.open_sell')}</button>
</Frame>
