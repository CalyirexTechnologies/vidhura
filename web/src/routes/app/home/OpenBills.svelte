<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import type { OpenOrder } from './types.ts';

	// Bills still open (held or running tabs). Each opens in Sell when this person can sell.
	let { orders }: { orders: OpenOrder[] } = $props();

	const canSell = $derived(app.can('sales.checkout.use'));
	const canOrders = $derived(app.can('sales.orders.view'));
	const time = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit' }).format(new Date(iso));
	const total = $derived(orders.reduce((s, o) => s + o.total_paise, 0));
</script>

{#snippet row(o: OpenOrder)}
	<span class="min-w-0 flex-1">
		<span class="block truncate font-bold">{o.resource || o.customer_name || t('home.open.walk_in')}</span>
		<span class="block truncate text-sm text-slate">
			{t('home.open.since', { time: time(o.created_at) })}{#if o.resource && o.customer_name}&nbsp;· {o.customer_name}{/if}
		</span>
	</span>
	<span class="shrink-0 font-bold tabular">{rupees(o.total_paise)}</span>
{/snippet}

<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="home-open">
	<div class="mb-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
		<h2 id="home-open" class="text-lg font-extrabold">
			{t('home.open.title')}<span class="sr-only">: </span><span class="ml-2 rounded-full bg-surface px-2 py-0.5 align-middle text-sm tabular"
				>{formatNumber(orders.length)}</span
			>
		</h2>
		<p class="text-sm text-slate">
			{t('home.open.total', { amount: rupees(total) })}{#if canOrders}&nbsp;· <a href="/app/orders" class="font-bold text-accent-txt hover:underline"
					>{t('home.open.all')}</a
				>{/if}
		</p>
	</div>
	<ul class="grid gap-2 sm:grid-cols-2">
		{#each orders as o (o.id)}
			<li>
				{#if canSell}
					<a href="/app/sell?order={o.id}" class="flex items-center gap-3 rounded-xl bg-wash px-4 py-3 transition hover:bg-surface">
						{@render row(o)}
						<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
							><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
						>
					</a>
				{:else}
					<div class="flex items-center gap-3 rounded-xl bg-wash px-4 py-3">{@render row(o)}</div>
				{/if}
			</li>
		{/each}
	</ul>
</section>
