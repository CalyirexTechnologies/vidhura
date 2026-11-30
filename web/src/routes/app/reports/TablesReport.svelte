<script lang="ts">
	// Each table's turnover over a period: parties, guests, average bill and time at the table, by floor; and how all
	// sales split between tables, takeaway and the counter.
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import RangePicker from './RangePicker.svelte';
	import { fetchReport, rangeProblem, type TableRow, type TablesReport } from './report.ts';

	/** Totals and averages read better in whole rupees. */
	const whole = (paise: number) => Math.round(paise / 100) * 100;

	let { start = $bindable(), end = $bindable(), location }: { start: string; end: string; location: string } = $props();

	let report = $state<TablesReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(s: string, e: string, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<TablesReport>('tables', { start: s, end: e, location: loc });
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		if (start && end && !rangeProblem(start, end)) load(start, end, location);
	});

	const modes = ['dine_in', 'takeaway', 'counter', 'other'] as const;
	const allSales = $derived(report ? modes.reduce((sum, m) => sum + report!.by_mode[m].sales_paise, 0) : 0);
	const pct = (paise: number, of: number) => (of ? Math.round((paise / of) * 100) : 0);
	const floors = $derived.by(() => {
		const out: { name: string; tables: TableRow[] }[] = [];
		for (const row of report?.tables ?? []) {
			const name = row.floor || t('reports.tables.no_floor');
			const group = out.find((f) => f.name === name);
			if (group) group.tables.push(row);
			else out.push({ name, tables: [row] });
		}
		return out;
	});
	const anyBills = $derived((report?.tables ?? []).some((r) => r.bills > 0));
</script>

<RangePicker bind:start bind:end id="tables" />

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
			<h2 class="text-lg font-extrabold">{t('reports.tables.mix')}</h2>
			<ul class="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
				{#each modes.filter((m) => m !== 'other' || report!.by_mode.other.bills) as m (m)}
					{@const row = report.by_mode[m]}
					<li class="rounded-xl bg-wash px-3.5 py-3">
						<p class="text-sm font-semibold text-slate">{t(`reports.tables.mode.${m}`)}</p>
						<p class="mt-0.5 text-xl font-extrabold tabular">{rupees(whole(row.sales_paise))}</p>
						<p class="text-xs text-slate tabular">
							{t('reports.tables.bills_share', { bills: formatNumber(row.bills), pct: formatNumber(pct(row.sales_paise, allSales)) })}
						</p>
					</li>
				{/each}
			</ul>
		</section>

		{#if !anyBills}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('reports.tables.empty')}</p>
		{:else}
			<section class="rounded-2xl bg-paper ring-1 ring-rule">
				<div class="p-5 pb-3">
					<h2 class="text-lg font-extrabold">{t('reports.tables.title')}</h2>
					<p class="mt-1 text-sm text-slate">{t('reports.tables.how')}</p>
				</div>
				{#each floors as floor (floor.name)}
					{#if floors.length > 1}
						<h3 class="eyebrow border-t border-rule px-5 pt-4 pb-1">{floor.name}</h3>
					{/if}
					<ol class="divide-y divide-rule border-t border-rule">
						{#each floor.tables as row (row.id)}
							{@const share = pct(row.sales_paise, report.table_sales_paise)}
							<li class="px-5 py-4">
								<div class="flex items-baseline justify-between gap-3">
									<p class="min-w-0">
										<span class="font-bold">{row.name}</span>
										<span class="text-sm text-slate"> · {t('reports.tables.seats', { n: formatNumber(row.capacity) })}</span>
									</p>
									<p class="shrink-0 text-right">
										<span class="font-extrabold">{rupees(whole(row.sales_paise))}</span>
										<span class="text-sm text-slate tabular"> · {formatNumber(share)}%</span>
									</p>
								</div>
								<div class="mt-2 h-1.5 rounded-full bg-surface" aria-hidden="true">
									<div class="h-1.5 rounded-full bg-ink-2" style="width: {Math.max(share, row.sales_paise > 0 ? 1 : 0)}%"></div>
								</div>
								<dl class="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm">
									<div class="flex gap-1"><dt class="text-slate">{t('reports.tables.parties')}</dt><dd class="font-semibold tabular">{formatNumber(row.bills)}</dd></div>
									<div class="flex gap-1"><dt class="text-slate">{t('reports.tables.per_day')}</dt><dd class="font-semibold tabular">{formatNumber(row.parties_per_day, 1)}</dd></div>
									<div class="flex gap-1"><dt class="text-slate">{t('reports.tables.guests')}</dt><dd class="font-semibold tabular">{formatNumber(row.guests)}</dd></div>
									<div class="flex gap-1"><dt class="text-slate">{t('reports.day.average_bill')}</dt><dd class="font-semibold tabular">{rupees(whole(row.average_bill_paise))}</dd></div>
									{#if row.average_minutes !== null}
										<div class="flex gap-1">
											<dt class="text-slate">{t('reports.tables.time')}</dt>
											<dd class="font-semibold tabular">{t('reports.tables.minutes', { n: formatNumber(row.average_minutes) })}</dd>
										</div>
									{/if}
								</dl>
							</li>
						{/each}
					</ol>
				{/each}
			</section>
		{/if}
	</div>
{/if}
