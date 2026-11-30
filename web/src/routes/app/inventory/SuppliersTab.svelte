<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import { dateLabel, nextDelivery, nextDeliveryText, roundRupees, run, sayProblem, type Balance } from './inventory.ts';
	import LoadFailed from './LoadFailed.svelte';
	import type { StockData } from './stock.svelte.ts';
	import SupplierSheet from './SupplierSheet.svelte';

	// Who you buy from and what you owe them, late ones first.
	let { data }: { data: StockData } = $props();

	const canManage = $derived(app.can('inventory.stock.manage'));

	let balances = $state<Balance[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let sheetOpen = $state(false);
	let sheetId = $state<string | null>(null);

	async function loadBalances() {
		const res = await run(api.GET('/api/inventory/suppliers/balances/'));
		if (res.data) {
			balances = res.data as unknown as Balance[];
			status = 'ready';
		} else {
			problem = sayProblem(res.problem);
			status = 'error';
		}
	}

	async function load() {
		await Promise.all([data.loadSuppliers(true), loadBalances()]);
		if (data.suppliersState === 'error') {
			problem = data.suppliersError;
			status = 'error';
		}
	}

	onMount(load);

	const byId = $derived(new Map(balances.map((b) => [b.id, b])));
	const rows = $derived(
		data.suppliers
			.map((s) => ({ supplier: s, balance: byId.get(s.id) ?? null }))
			.sort(
				(a, b) =>
					(b.balance?.overdue_days ?? 0) - (a.balance?.overdue_days ?? 0) ||
					(b.balance?.balance_paise ?? 0) - (a.balance?.balance_paise ?? 0) ||
					a.supplier.name.localeCompare(b.supplier.name)
			)
	);
	const active = $derived(rows.filter((r) => r.supplier.is_active !== false));
	const off = $derived(rows.filter((r) => r.supplier.is_active === false));
	const owed = $derived(balances.reduce((sum, b) => sum + Math.max(0, b.balance_paise), 0));
	const late = $derived(balances.filter((b) => b.overdue_days > 0 && b.balance_paise > 0).length);
	const selected = $derived(sheetId ? (byId.get(sheetId) ?? null) : null);

	function open(id: string | null) {
		sheetId = id;
		sheetOpen = true;
	}
</script>

{#snippet row(r: (typeof rows)[number])}
	{@const b = r.balance}
	<li>
		<button
			type="button"
			class="flex w-full items-center justify-between gap-3 rounded-2xl bg-paper p-4 text-left ring-1 transition hover:ring-rule-2 {b && b.overdue_days > 0 && b.balance_paise > 0 ? 'ring-danger/40' : 'ring-rule'}"
			onclick={() => open(r.supplier.id)}
		>
			<span class="min-w-0">
				<span class="block truncate font-bold">{r.supplier.name}</span>
				<span class="block truncate text-sm text-slate">
					{r.supplier.phone || t('inv.sup.no_phone')}{r.supplier.credit_days ? ` · ${(r.supplier.credit_days === 1 ? t('inv.sup.credit_short_one') : t('inv.sup.credit_short', { n: formatNumber(r.supplier.credit_days) }))}` : ''}
				</span>
				{#if r.supplier.is_active !== false}
					{@const next = nextDeliveryText(nextDelivery(r.supplier))}
					{#if next}<span class="mt-0.5 block text-sm font-semibold text-info">{next}</span>{/if}
				{/if}
			</span>
			<span class="flex shrink-0 flex-col items-end gap-1">
				{#if b && b.balance_paise > 0}
					<span class="font-extrabold tabular">{rupees(b.balance_paise)}</span>
					{#if b.overdue_days > 0}
						<span class="rounded-full bg-danger-100 px-2.5 py-0.5 text-xs font-bold text-danger">
							{b.overdue_days === 1 ? t('inv.sup.late_one') : t('inv.sup.late', { n: formatNumber(b.overdue_days) })}
						</span>
					{:else if b.due_on}
						<span class="text-xs font-semibold text-slate">{t('inv.sup.due', { date: dateLabel(b.due_on) })}</span>
					{/if}
				{:else if r.supplier.is_active === false}
					<span class="rounded-full bg-surface px-2.5 py-0.5 text-xs font-bold text-slate">{t('inv.sup.off')}</span>
				{:else}
					<span class="text-sm font-semibold text-success">{t('inv.sup.nothing_owed')}</span>
				{/if}
			</span>
		</button>
	</li>
{/snippet}

{#if status === 'loading' && !data.suppliers.length}
	<ul class="flex flex-col gap-2" aria-hidden="true">
		{#each [0, 1, 2] as i (i)}<li class="h-20 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></li>{/each}
	</ul>
	<p class="sr-only" role="status">{t('common.loading')}</p>
{:else if status === 'error' && !data.suppliers.length}
	<LoadFailed message={problem} onretry={() => ((status = 'loading'), load())} />
{:else}
	<div class="mb-5 flex flex-wrap items-end justify-between gap-3">
		<div>
			<p class="text-sm font-semibold text-slate">{t('inv.sup.total_owed')}</p>
			<p class="text-2xl font-extrabold tabular">{roundRupees(owed)}</p>
			{#if late}<p class="text-sm font-semibold text-danger">{late === 1 ? t('inv.sup.late_count_one') : t('inv.sup.late_count', { n: formatNumber(late) })}</p>{/if}
		</div>
		{#if canManage}<Button onclick={() => open(null)}>{t('inv.sup.add')}</Button>{/if}
	</div>

	{#if !data.suppliers.length}
		<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
			<p class="text-slate">{t('inv.sup.empty')}</p>
			{#if canManage}<Button onclick={() => open(null)}>{t('inv.sup.add_first')}</Button>{/if}
		</div>
	{:else}
		<ul class="grid grid-cols-1 gap-2 lg:grid-cols-2">
			{#each active as r (r.supplier.id)}{@render row(r)}{/each}
		</ul>
		{#if off.length}
			<h2 class="eyebrow mt-6 mb-2">{t('inv.sup.off_title')}</h2>
			<ul class="grid grid-cols-1 gap-2 lg:grid-cols-2">
				{#each off as r (r.supplier.id)}{@render row(r)}{/each}
			</ul>
		{/if}
	{/if}
{/if}

<SupplierSheet bind:open={sheetOpen} supplierId={sheetId} balance={selected} {data} onsaved={loadBalances} onpaid={loadBalances} />
