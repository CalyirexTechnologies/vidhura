<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { fetchReport, isoDate, today, type GstReport } from './report.ts';

	let { location }: { location: string } = $props();

	const now = new Date();
	const thisMonth = { start: isoDate(new Date(now.getFullYear(), now.getMonth(), 1)), end: today() };
	const lastMonth = {
		start: isoDate(new Date(now.getFullYear(), now.getMonth() - 1, 1)),
		end: isoDate(new Date(now.getFullYear(), now.getMonth(), 0))
	};

	let start = $state(thisMonth.start);
	let end = $state(thisMonth.end);
	let report = $state<GstReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	const badRange = $derived(!!start && !!end && start > end);

	async function load(s: string, e: string, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<GstReport>('gst', { start: s, end: e, location: loc });
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		if (start && end && start <= end) load(start, end, location);
	});

	const taxable = $derived(report?.by_rate.reduce((s, r) => s + r.taxable_paise, 0) ?? 0);
	const totalTax = $derived(report ? report.cgst_paise + report.sgst_paise + report.igst_paise : 0);
	const tiles = $derived(
		report
			? [
					{ key: 'bills', label: t('reports.gst.bills'), value: formatNumber(report.bills) },
					{ key: 'taxable', label: t('reports.gst.taxable'), value: rupees(taxable) },
					{ key: 'cgst', label: t('reports.gst.cgst'), value: rupees(report.cgst_paise) },
					{ key: 'sgst', label: t('reports.gst.sgst'), value: rupees(report.sgst_paise) },
					{ key: 'igst', label: t('reports.gst.igst'), value: rupees(report.igst_paise) },
					{ key: 'total', label: t('reports.gst.total_tax'), value: rupees(totalTax), strong: true }
				]
			: []
	);
	const preset = $derived(
		start === thisMonth.start && end === thisMonth.end ? 'this' : start === lastMonth.start && end === lastMonth.end ? 'last' : ''
	);

	// The HSN summary as a spreadsheet for the accountant. Column names stay in English, the language GST returns use.
	function downloadCsv() {
		if (!report) return;
		const cell = (v: string | number) => {
			const s = String(v);
			return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
		};
		const amount = (paise: number) => (paise / 100).toFixed(2);
		const rows = [
			['HSN/SAC', 'GST rate %', 'Quantity', 'Taxable value (INR)', 'Tax (INR)'],
			...report.by_hsn.map((r) => [r.hsn, r.rate_pct, r.qty, amount(r.taxable_paise), amount(r.tax_paise)])
		];
		const csv = rows.map((r) => r.map(cell).join(',')).join('\r\n');
		const url = URL.createObjectURL(new Blob(['﻿', csv], { type: 'text/csv;charset=utf-8' }));
		const a = document.createElement('a');
		a.href = url;
		a.download = `gst-hsn-${report.start}-to-${report.end}.csv`;
		document.body.appendChild(a);
		a.click();
		a.remove();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}
</script>

<div class="mb-5 flex flex-wrap items-end gap-3">
	<div class="flex gap-1.5" role="group" aria-label={t('reports.gst.period')}>
		<button type="button" aria-pressed={preset === 'this'} onclick={() => ((start = thisMonth.start), (end = thisMonth.end))} class="rounded-full px-3.5 py-1.5 text-sm font-bold ring-1 {preset === 'this' ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}">{t('reports.gst.this_month')}</button>
		<button type="button" aria-pressed={preset === 'last'} onclick={() => ((start = lastMonth.start), (end = lastMonth.end))} class="rounded-full px-3.5 py-1.5 text-sm font-bold ring-1 {preset === 'last' ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}">{t('reports.gst.last_month')}</button>
	</div>
	<div class="flex flex-wrap items-end gap-2">
		<label class="flex flex-col gap-1 text-sm font-semibold text-ink-2">
			{t('reports.gst.from')}
			<input type="date" class="input w-auto py-2 tabular" max={today()} bind:value={start} aria-invalid={badRange} />
		</label>
		<label class="flex flex-col gap-1 text-sm font-semibold text-ink-2">
			{t('reports.gst.to')}
			<input type="date" class="input w-auto py-2 tabular" max={today()} bind:value={end} aria-invalid={badRange} />
		</label>
	</div>
</div>

{#if badRange}
	<div class="mb-4"><Notice kind="warning">{t('reports.gst.bad_range')}</Notice></div>
{/if}
{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<ul class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
			{#each tiles as tile (tile.key)}
				<li class="min-w-0 rounded-2xl p-4 ring-1 {tile.strong ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule'}">
					<p class="text-sm {tile.strong ? 'text-on-dark-mute' : 'text-slate'}">{tile.label}</p>
					<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere]">{tile.value}</p>
				</li>
			{/each}
		</ul>

		{#if !report.bills}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('reports.gst.empty')}</p>
		{:else}
			<div class="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
				<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
					<h2 class="mb-3 text-lg font-extrabold">{t('reports.gst.by_rate')}</h2>
					<table class="w-full text-sm">
						<thead class="border-b border-rule text-left text-slate">
							<tr>
								<th scope="col" class="py-2 pr-3 font-semibold">{t('reports.gst.rate')}</th>
								<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.gst.taxable')}</th>
								<th scope="col" class="py-2 pl-3 text-right font-semibold">{t('reports.gst.tax')}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-rule">
							{#each report.by_rate as r (r.rate_pct)}
								<tr>
									<td class="py-2 pr-3 font-semibold tabular">{formatNumber(r.rate_pct, 2)}%</td>
									<td class="px-3 py-2 text-right tabular">{rupees(r.taxable_paise)}</td>
									<td class="py-2 pl-3 text-right font-bold tabular">{rupees(r.tax_paise)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</section>

				<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
					<div class="mb-3 flex flex-wrap items-center justify-between gap-2">
						<h2 class="text-lg font-extrabold">{t('reports.gst.by_hsn')}</h2>
						<Button variant="secondary" onclick={downloadCsv} disabled={!report.by_hsn.length}>{t('reports.gst.download')}</Button>
					</div>
					<div class="hidden sm:block">
						<table class="w-full text-sm">
							<thead class="border-b border-rule text-left text-slate">
								<tr>
									<th scope="col" class="py-2 pr-3 font-semibold">{t('reports.gst.hsn')}</th>
									<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.gst.rate')}</th>
									<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.gst.qty')}</th>
									<th scope="col" class="px-3 py-2 text-right font-semibold">{t('reports.gst.taxable')}</th>
									<th scope="col" class="py-2 pl-3 text-right font-semibold">{t('reports.gst.tax')}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-rule">
								{#each report.by_hsn as r (`${r.hsn}-${r.rate_pct}`)}
									<tr>
										<td class="py-2 pr-3 font-semibold tabular">{r.hsn}</td>
										<td class="px-3 py-2 text-right tabular">{formatNumber(r.rate_pct, 2)}%</td>
										<td class="px-3 py-2 text-right tabular">{formatNumber(r.qty, 2)}</td>
										<td class="px-3 py-2 text-right tabular">{rupees(r.taxable_paise)}</td>
										<td class="py-2 pl-3 text-right font-bold tabular">{rupees(r.tax_paise)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
					<ul class="divide-y divide-rule border-t border-rule text-sm sm:hidden">
						{#each report.by_hsn as r (`${r.hsn}-${r.rate_pct}`)}
							<li class="py-2.5">
								<div class="flex justify-between gap-3">
									<span class="font-semibold tabular">{t('reports.gst.hsn')} {r.hsn}</span>
									<span class="font-bold tabular">{rupees(r.tax_paise)}</span>
								</div>
								<p class="mt-0.5 text-slate tabular">
									{formatNumber(r.rate_pct, 2)}% · {t('reports.gst.qty_n', { qty: formatNumber(r.qty, 2) })} · {t('reports.gst.taxable_n', { amount: rupees(r.taxable_paise) })}
								</p>
							</li>
						{/each}
					</ul>
				</section>
			</div>
		{/if}
	</div>
{/if}
