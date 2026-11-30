<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { inr, inrShort, list, num, obj, str, tn, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// "How did this week go?": the total, how it compares with the same number of days before, and a bar a day.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const days = $derived(list(data.days).map((d) => ({ date: str(d.date), sales: num(d.sales_rupees) ?? 0, bills: num(d.bills) ?? 0 })));
	const total = $derived(num(data.sales_rupees) ?? 0);
	const change = $derived(num(data.change_pct));
	const count = $derived(num(data.days_count) ?? days.length);
	const best = $derived(obj(data.best_day));
	const top = $derived(Math.max(1, ...days.map((d) => d.sales)));
	let hover = $state<number | null>(null);

	const dayName = (iso: string, long = false) =>
		iso ? new Date(`${iso}T12:00:00`).toLocaleDateString(i18n.lang === 'en' ? 'en-IN' : `${i18n.lang}-IN`, long ? { weekday: 'short', day: 'numeric', month: 'short' } : { day: 'numeric' }) : '';
	/** Label every day for a week, fewer for a month. */
	const every = $derived(days.length <= 10 ? 1 : days.length <= 31 ? 5 : 10);
	const tip = $derived(hover !== null ? days[hover] : null);
</script>

<Frame title={t('focus.v.sales_trend')} {onclose}>
	<p class="focus-hero">{inr(total)}</p>
	<p class="mt-1.5 text-sm text-[var(--focus-ink-2)]">
		{[tn('focus.trend.bills', num(data.bills) ?? 0), num(data.average_day_rupees) ? t('focus.trend.avg_day', { amount: inr(num(data.average_day_rupees)) }) : '']
			.filter(Boolean)
			.join(' · ')}
	</p>
	{#if change !== null}
		<p class="mt-1 text-[0.8125rem] font-medium {change >= 0 ? 'text-[var(--focus-amber)]' : 'text-[var(--focus-hot)]'}">
			{change === 0
				? t('focus.trend.vs_same', { days: formatNumber(count) })
				: t('focus.trend.vs', { change: `${change > 0 ? '▲' : '▼'} ${formatNumber(Math.abs(change))}%`, days: formatNumber(count) })}
		</p>
	{/if}

	{#if days.length}
		<div class="mt-5">
			<p class="h-4 text-right text-xs text-[var(--focus-mute)] tabular-nums" aria-live="polite">
				{#if tip}{dayName(tip.date, true)} · {inr(tip.sales)}{:else if str(best.date)}{t('focus.trend.best', { day: dayName(str(best.date), true), amount: inrShort(num(best.sales_rupees) ?? 0) })}{/if}
			</p>
			<div class="mt-2 flex h-28 items-end gap-[3px]" role="img" aria-label={t('focus.v.sales_trend')}>
				{#each days as d, i (d.date)}
					<div
						class="flex h-full min-w-0 flex-1 flex-col justify-end"
						role="presentation"
						onpointerenter={() => (hover = i)}
						onpointerleave={() => (hover = null)}
						title={`${dayName(d.date, true)}: ${inr(d.sales)}`}
					>
						{#if d.sales > 0}
							<div
								class="w-full rounded-t-[4px] bg-gradient-to-b from-[#ffb066] to-[#ff6a3d] transition-opacity {hover === null || hover === i ? 'opacity-100' : 'opacity-45'}"
								style:height="{Math.max(4, (d.sales / top) * 100)}%"
							></div>
						{:else}
							<div class="h-[2px] w-full rounded-full bg-white/15"></div>
						{/if}
					</div>
				{/each}
			</div>
			<div class="mt-1.5 flex gap-[3px]" aria-hidden="true">
				{#each days as d, i (d.date)}
					<span class="min-w-0 flex-1 truncate text-center text-[10px] text-[var(--focus-mute)] tabular-nums">{i % every === 0 ? dayName(d.date) : ''}</span>
				{/each}
			</div>
		</div>
	{/if}
</Frame>
