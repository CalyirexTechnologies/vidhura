<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { unitLabel } from '#lib/labels.ts';
	import { inr, list, num, str, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// "Which items are running low?": what has run out, what is about to, what to use first, and the orders to place.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const out = $derived(list(data.out_of_stock));
	const low = $derived(list(data.running_low));
	const expiring = $derived(list(data.expiring_soon));
	const orders = $derived(list(data.orders_to_place));
	const value = $derived(num(data.stock_value_rupees));
	const qty = (v: unknown, unit: unknown) => `${formatNumber(num(v) ?? 0, 2)} ${unitLabel(str(unit))}`.trim();
	const daysLeft = (d: number | null) => (d === null ? '' : d < 1 ? t('focus.stock.today') : t(d === 1 ? 'focus.stock.days_left_one' : 'focus.stock.days_left', { days: formatNumber(d, 1) }));
</script>

{#snippet section(label: string, tone: string, rows: Data[], detail: (row: Data) => string, name: (row: Data) => string)}
	<section class="mt-4 first:mt-0">
		<h3 class="flex items-center gap-2 focus-sub">
			<span class="size-2 rounded-full" style="background: {tone}" aria-hidden="true"></span>
			{label}
			<span class="font-normal text-[var(--focus-mute)] normal-case">· {formatNumber(rows.length)}</span>
		</h3>
		<ul class="mt-2 divide-y divide-white/[0.06]">
			{#each rows.slice(0, 4) as row, i (i)}
				<li class="flex items-baseline justify-between gap-3 py-2 text-sm">
					<span class="min-w-0 truncate text-white">{name(row)}</span>
					<span class="shrink-0 text-right text-[0.8125rem] text-[var(--focus-ink-2)] tabular-nums">{detail(row)}</span>
				</li>
			{/each}
		</ul>
		{#if rows.length > 4}<p class="text-xs text-[var(--focus-mute)]">{t('focus.att.more', { count: rows.length - 4 })}</p>{/if}
	</section>
{/snippet}

<Frame title={t('focus.v.stock_status')} {onclose} urgent={out.length > 0}>
	{#if !out.length && !low.length && !expiring.length}
		<p class="text-sm text-[var(--focus-ink-2)]">{t('focus.stock.all_good')}</p>
	{/if}
	{#if out.length}
		{@render section(t('focus.stock.out'), 'var(--focus-hot)', out, (r) => t('focus.stock.reorder', { qty: qty(r.reorder_qty, r.unit) }), (r) => str(r.name))}
	{/if}
	{#if low.length}
		{@render section(
			t('focus.stock.low'),
			'var(--focus-gold)',
			low,
			(r) => [qty(r.on_hand, r.unit), daysLeft(num(r.days_left))].filter(Boolean).join(' · '),
			(r) => str(r.name)
		)}
	{/if}
	{#if expiring.length}
		{@render section(
			t('focus.stock.expiring'),
			'var(--focus-amber)',
			expiring,
			(r) => [qty(r.qty, r.unit), daysLeft(num(r.days_left))].filter(Boolean).join(' · '),
			(r) => str(r.stock_item) || str(r.name)
		)}
	{/if}
	{#if orders.length || value !== null}
		<div class="mt-4 flex flex-wrap gap-2">
			{#each orders.slice(0, 3) as o, i (i)}
				<span class="focus-chip">{str(o.supplier)} · {inr(num(o.approx_cost_rupees))}</span>
			{/each}
			{#if value !== null}<span class="focus-chip focus-chip-quiet">{t('focus.stock.value', { amount: inr(value) })}</span>{/if}
		</div>
		{#if orders.length}<p class="mt-2 text-xs text-[var(--focus-mute)]">{t('focus.stock.order_hint')}</p>{/if}
	{/if}
</Frame>
