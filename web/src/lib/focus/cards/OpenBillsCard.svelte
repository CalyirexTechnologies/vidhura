<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { inrPaise, list, num, str, tn, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// Pending bills ("show my pending invoices"): held bills not paid yet, oldest first, with who, what and how much.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const bills = $derived(list(data.bills));
	const count = $derived(num(data.count) ?? bills.length);
	const total = $derived(bills.reduce((sum, b) => sum + (num(b.total_paise) ?? 0), 0));
	const age = (minutes: number | null) =>
		minutes === null ? '' : minutes < 60 ? t('focus.bills.min', { n: minutes }) : t('focus.bills.hours', { h: Math.floor(minutes / 60), m: minutes % 60 });
</script>

<Frame title={t('focus.v.open_bills')} note={count ? tn('focus.bills.count', count, { amount: inrPaise(total) }) : ''} {onclose}>
	{#if !bills.length}
		<p class="text-[0.9375rem] text-[var(--focus-ink-2)]">{t('focus.bills.none')}</p>
	{:else}
		<ul class="divide-y divide-white/[0.06]">
			{#each bills as b (str(b.id))}
				<li class="flex items-start justify-between gap-4 py-2.5">
					<div class="min-w-0">
						<p class="truncate text-[0.9375rem] font-medium text-white">{str(b.name)}</p>
						<p class="truncate text-xs text-[var(--focus-mute)]">
							{str(b.items)}{#if age(num(b.age_minutes))}{` · ${age(num(b.age_minutes))}`}{/if}
						</p>
					</div>
					<div class="shrink-0 text-right">
						<p class="text-[0.9375rem] font-semibold text-white tabular-nums">{inrPaise(num(b.total_paise))}</p>
						{#if str(b.upi)}<p class="text-xs text-[var(--focus-amber)]">{t(str(b.upi) === 'paid' ? 'focus.bills.upi_paid' : 'focus.bills.upi_waiting')}</p>{/if}
					</div>
				</li>
			{/each}
		</ul>
		{#if count > bills.length}<p class="mt-2 text-xs text-[var(--focus-mute)]">{t('focus.bills.more', { n: count - bills.length })}</p>{/if}
	{/if}
</Frame>
