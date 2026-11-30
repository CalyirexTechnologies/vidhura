<script lang="ts">
	import { formatNumber, percent, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import { fetchReport, type ItemClass, type ItemRow, type ItemsReport } from './report.ts';

	let { location }: { location: string } = $props();

	let days = $state(30);
	let report = $state<ItemsReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(d: number, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<ItemsReport>('items', { days: d, location: loc });
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		load(days, location);
	});

	// Phones read the groups best-first; wider screens lay them out as the classic 2 × 2 grid
	// (top row earns more per sale, right column sells more).
	const GROUPS: { key: ItemClass; order: string; tone: string }[] = [
		{ key: 'puzzle', order: 'order-3 sm:order-1', tone: 'bg-info-100 text-info' },
		{ key: 'star', order: 'order-1 sm:order-2', tone: 'bg-success-100 text-success' },
		{ key: 'dog', order: 'order-4 sm:order-3', tone: 'bg-danger-100 text-danger' },
		{ key: 'plowhorse', order: 'order-2 sm:order-4', tone: 'bg-warning-100 text-warning' }
	];
	const tone = (c: ItemClass | undefined) => GROUPS.find((g) => g.key === c)?.tone ?? 'bg-surface text-ink-2';

	const byClass = $derived.by(() => {
		const out: Record<string, ItemRow[]> = { star: [], plowhorse: [], puzzle: [], dog: [] };
		for (const row of report?.items ?? []) if (row.class) out[row.class].push(row);
		return out;
	});
	const totals = $derived.by(() => {
		const items = report?.items ?? [];
		const revenue = items.reduce((s, r) => s + r.revenue_paise, 0);
		const cost = items.reduce((s, r) => s + r.cost_paise, 0);
		return { revenue, cost, margin: revenue - cost, pct: revenue ? ((revenue - cost) * 100) / revenue : null };
	});
	const SHOW = 6;
	/** Big totals read better in whole rupees; per-unit profit keeps its paise. */
	const whole = (paise: number) => Math.round(paise / 100) * 100;
</script>

<div class="mb-5 flex flex-wrap items-center gap-2" role="group" aria-label={t('reports.profit.period')}>
	{#each [7, 30, 90] as d (d)}
		<button
			type="button"
			aria-pressed={days === d}
			onclick={() => (days = d)}
			class="rounded-full px-3.5 py-1.5 text-sm font-bold ring-1 {days === d ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
		>{t('reports.profit.last_days', { days: d })}</button>
	{/each}
</div>

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		{#if !report.items.length && !report.without_cost.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('reports.profit.empty')}</p>
		{:else}
			{#if report.items.length}
				<ul class="grid grid-cols-2 gap-3 lg:grid-cols-4">
					<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
						<p class="text-sm text-slate">{t('reports.profit.sales')}</p>
						<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere]">{rupees(whole(totals.revenue))}</p>
					</li>
					<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
						<p class="text-sm text-slate">{t('reports.profit.cost')}</p>
						<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere]">{rupees(whole(totals.cost))}</p>
					</li>
					<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
						<p class="text-sm text-slate">{t('reports.profit.profit')}</p>
						<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere] {totals.margin < 0 ? 'text-danger' : ''}">{rupees(whole(totals.margin))}</p>
					</li>
					<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
						<p class="text-sm text-slate">{t('reports.profit.margin')}</p>
						<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere]">{percent(totals.pct)}</p>
					</li>
				</ul>
				<p class="-mt-1 text-sm text-slate">{t('reports.profit.totals_note')}</p>

				<section>
					<h2 class="mb-1 text-lg font-extrabold">{t('reports.profit.groups')}</h2>
					<p class="mb-3 text-sm text-slate">{t('reports.profit.groups_intro')} <span class="hidden sm:inline">{t('reports.profit.grid_hint')}</span></p>
					<div class="grid gap-3 sm:grid-cols-2">
						{#each GROUPS as g (g.key)}
							{@const rows = byClass[g.key]}
							<div class="{g.order} flex flex-col rounded-2xl bg-paper p-4 ring-1 ring-rule">
								<div class="mb-1 flex items-center justify-between gap-2">
									<h3 class="font-extrabold"><span class="rounded px-2 py-0.5 text-sm {g.tone}">{t(`reports.class.${g.key}`)}</span></h3>
									<span class="text-sm text-slate tabular">{t('reports.profit.count', { count: rows.length })}</span>
								</div>
								<p class="text-sm font-semibold text-ink-2">{t(`reports.class.${g.key}.what`)}</p>
								<p class="mb-3 text-sm text-slate">{t(`reports.class.${g.key}.do`)}</p>
								{#if rows.length}
									<ul class="mt-auto divide-y divide-rule border-t border-rule text-sm">
										{#each rows.slice(0, SHOW) as row, i (`${i}-${row.item_id ?? row.name}`)}
											<li class="flex justify-between gap-3 py-1.5">
												<span class="min-w-0 truncate">{row.name}</span>
												<span class="shrink-0 tabular {row.margin_paise < 0 ? 'text-danger' : 'text-ink-2'}">{rupees(whole(row.margin_paise))}</span>
											</li>
										{/each}
									</ul>
									{#if rows.length > SHOW}<p class="mt-1 text-sm text-slate">{t('reports.profit.and_more', { count: rows.length - SHOW })}</p>{/if}
								{:else}
									<p class="mt-auto text-sm text-slate">{t('reports.profit.none_here')}</p>
								{/if}
							</div>
						{/each}
					</div>
				</section>

				<section class="rounded-2xl bg-paper ring-1 ring-rule">
					<h2 class="px-5 pt-5 text-lg font-extrabold">{t('reports.profit.table')}</h2>
					<p class="px-5 pb-3 text-sm text-slate">{t('reports.profit.table_intro')}</p>

					<!-- wide screens: a table -->
					<div class="hidden md:block">
						<table class="w-full text-sm">
							<thead class="border-y border-rule text-left text-slate">
								<tr>
									<th scope="col" class="px-5 py-2 font-semibold">{t('reports.profit.item')}</th>
									<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.profit.sold')}</th>
									<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.profit.sales')}</th>
									<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.profit.cost')}</th>
									<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.profit.profit')}</th>
									<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.profit.margin')}</th>
									<th scope="col" class="px-5 py-2 text-right font-semibold">{t('reports.profit.per_unit')}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-rule">
								{#each report.items as row, i (`${i}-${row.item_id ?? row.name}`)}
									<tr>
										<td class="px-5 py-2.5">
											<span class="font-semibold">{row.name}</span>
											{#if row.class}<span class="ml-2 rounded px-1.5 py-0.5 text-xs font-bold {tone(row.class)}">{t(`reports.class.${row.class}`)}</span>{/if}
										</td>
										<td class="px-3 py-2.5 text-right tabular">{formatNumber(row.qty, 2)}</td>
										<td class="px-3 py-2.5 text-right tabular">{rupees(whole(row.revenue_paise))}</td>
										<td class="px-3 py-2.5 text-right tabular">{rupees(whole(row.cost_paise))}</td>
										<td class="px-3 py-2.5 text-right font-bold tabular {row.margin_paise < 0 ? 'text-danger' : ''}">{rupees(whole(row.margin_paise))}</td>
										<td class="px-3 py-2.5 text-right tabular">{percent(row.margin_pct)}</td>
										<td class="px-5 py-2.5 text-right tabular">{rupees(row.margin_per_unit_paise)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>

					<!-- phones: stacked cards -->
					<ul class="divide-y divide-rule border-t border-rule md:hidden">
						{#each report.items as row, i (`${i}-${row.item_id ?? row.name}`)}
							<li class="px-5 py-3">
								<div class="flex items-start justify-between gap-3">
									<span class="min-w-0 font-semibold">{row.name}</span>
									<span class="shrink-0 font-extrabold tabular {row.margin_paise < 0 ? 'text-danger' : ''}">{rupees(whole(row.margin_paise))}</span>
								</div>
								<div class="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate">
									{#if row.class}<span class="rounded px-1.5 py-0.5 text-xs font-bold {tone(row.class)}">{t(`reports.class.${row.class}`)}</span>{/if}
									<span class="tabular">{t('reports.profit.sold_n', { qty: formatNumber(row.qty, 2) })}</span>
									<span class="tabular">{t('reports.profit.margin_n', { pct: percent(row.margin_pct) })}</span>
									<span class="tabular">{t('reports.profit.per_unit_n', { amount: rupees(row.margin_per_unit_paise) })}</span>
								</div>
							</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if report.without_cost.length}
				<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
					<h2 class="text-lg font-extrabold">{t('reports.profit.no_cost')}</h2>
					<p class="mb-3 text-sm text-slate">{t('reports.profit.no_cost_intro')}</p>
					<ul class="divide-y divide-rule text-sm">
						{#each report.without_cost as row, i (`${i}-${row.name}`)}
							<li class="flex items-baseline justify-between gap-3 py-2">
								<span class="min-w-0"><span class="font-semibold">{row.name}</span> <span class="text-slate">× {formatNumber(row.qty, 2)}</span></span>
								<span class="shrink-0 tabular">{rupees(whole(row.revenue_paise))}</span>
							</li>
						{/each}
					</ul>
				</section>
			{/if}
		{/if}
	</div>
{/if}
