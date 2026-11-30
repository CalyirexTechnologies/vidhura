<script lang="ts">
	import { untrack } from 'svelte';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import {
		downloadPack,
		fetchPack,
		fyName,
		monthKey,
		periodName,
		quarterMonths,
		quarterOf,
		shiftMonth,
		shiftQuarter,
		type CaPack,
		type CaProfitMonth,
		type Mode,
		type Period
	} from './ca.ts';
	import { parseIso, today } from './report.ts';

	// For your CA: the month's or quarter's GST return figures, registers, dues and profit, and one ZIP to send.
	let { location }: { location: string } = $props();

	const thisMonth = monthKey(new Date());
	const lastMonth = monthKey(new Date(new Date().getFullYear(), new Date().getMonth() - 1, 1));

	let mode = $state<Mode>('month');
	let month = $state(lastMonth);
	let quarter = $state(quarterOf(lastMonth));
	const period = $derived<Period>({ mode, month, quarter });

	let pack = $state<CaPack | null>(null);
	let loading = $state(true);
	let error = $state('');
	let downloading = $state(false);
	let note = $state<{ kind: 'success' | 'danger'; text: string } | null>(null);
	let seq = 0;

	async function load(p: Period, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchPack(p, loc);
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('reports.ca.offline');
		if (res.data) pack = res.data;
	}

	$effect(() => {
		const p = period;
		const loc = location;
		untrack(() => {
			note = null;
			load(p, loc);
		});
	});

	function setMode(next: Mode) {
		if (next === 'quarter' && mode === 'month') quarter = quarterOf(month);
		mode = next;
	}

	const atEnd = $derived(mode === 'month' ? month >= thisMonth : quarter >= quarterOf(thisMonth));
	function step(by: number) {
		if (mode === 'month') month = shiftMonth(month, by);
		else quarter = shiftQuarter(quarter, by);
	}

	async function download() {
		downloading = true;
		note = null;
		const res = await downloadPack(period, location);
		downloading = false;
		note = res.file
			? { kind: 'success', text: t('reports.ca.saved', { file: res.file }) }
			: { kind: 'danger', text: res.error || t('reports.ca.offline') };
	}

	// ---- display helpers ----
	const name = $derived(periodName(period));
	const longDate = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short', year: 'numeric' }).format(parseIso(iso));
	const shortDate = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short' }).format(parseIso(iso));
	const monthName = (m: CaProfitMonth) => new Intl.DateTimeFormat(i18n.locale, { month: 'long', year: 'numeric' }).format(new Date(m.year, m.month - 1, 1));
	/** "1 bill" / "2 bills" (keys end in .one and .other). */
	const count = (key: string, n: number) => t(`${key}.${n === 1 ? 'one' : 'other'}`, { count: formatNumber(n) });
	const rate = (pct: number) => `${formatNumber(pct, 2)}%`;
	const supplyType = (type: string) => t(type.startsWith('inter') ? 'reports.ca.inter' : 'reports.ca.intra');

	const subtitle = $derived.by(() => {
		if (!pack) return '';
		const dates = t('reports.ca.dates', { start: longDate(pack.start), end: longDate(pack.end) });
		if (mode === 'month') return dates;
		const { q, fy } = quarterMonths(quarter);
		return `${t('reports.ca.quarter_of', { q, fy: fyName(fy) })} · ${dates}`;
	});
	const inProgress = $derived(!!pack && pack.end >= today());

	const g1 = $derived(pack?.gstr1);
	const g3 = $derived(pack?.gstr3b);
	const extraCredit = $derived(g3 ? Math.max(g3.itc_total_paise - g3.output_tax_paise, 0) : 0);
	const hsnMissing = $derived(!!g1?.hsn.some((r) => !r.hsn));
	const alerts = $derived((pack?.checks ?? []).filter((c) => c.level !== 'info'));

	const TOP = 5;
	const owed = $derived([...(pack?.receivables ?? [])].sort((a, b) => b.balance_paise - a.balance_paise));
	const owe = $derived([...(pack?.payables ?? [])].sort((a, b) => b.balance_paise - a.balance_paise));

	const plTotal = $derived.by(() => {
		const months = pack?.profit_and_loss ?? [];
		const sum = (k: keyof CaProfitMonth) => months.reduce((s, m) => s + (Number(m[k]) || 0), 0);
		return {
			net_sales_paise: sum('net_sales_paise'),
			gross_profit_paise: sum('gross_profit_paise'),
			operating_expenses_paise: sum('operating_expenses_paise'),
			net_profit_paise: sum('net_profit_paise')
		};
	});

	const canTeam = $derived(app.can('people.members.manage'));
	const segment = (on: boolean) =>
		`min-h-11 rounded-lg px-4 text-sm font-bold whitespace-nowrap transition ${on ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}`;
</script>

{#snippet chevron()}
	<svg viewBox="0 0 20 20" class="size-5 shrink-0 text-slate transition group-open:rotate-180" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M5.22 8.22a.75.75 0 0 1 1.06 0L10 11.94l3.72-3.72a.75.75 0 1 1 1.06 1.06l-4.25 4.25a.75.75 0 0 1-1.06 0L5.22 9.28a.75.75 0 0 1 0-1.06Z" clip-rule="evenodd" /></svg>
{/snippet}

{#snippet disclosure(title: string, hint: string, badge: string)}
	<summary class="flex min-h-14 cursor-pointer list-none items-center gap-3 px-4 py-2.5 hover:bg-wash [&::-webkit-details-marker]:hidden">
		<span class="min-w-0 flex-1">
			<span class="block font-bold">{title}</span>
			<span class="block text-sm text-slate">{hint}</span>
		</span>
		<span class="shrink-0 rounded-full bg-surface px-2.5 py-0.5 text-sm font-bold whitespace-nowrap text-ink-2 tabular">{badge}</span>
		{@render chevron()}
	</summary>
{/snippet}

<!-- period: a month or a financial-year quarter, one step at a time -->
<div class="mb-5 flex flex-wrap items-center gap-3">
	<div class="inline-flex gap-1 rounded-xl bg-surface p-1" role="group" aria-label={t('reports.ca.period')}>
		<button type="button" aria-pressed={mode === 'month'} class={segment(mode === 'month')} onclick={() => setMode('month')}>{t('reports.ca.month')}</button>
		<button type="button" aria-pressed={mode === 'quarter'} class={segment(mode === 'quarter')} onclick={() => setMode('quarter')}>{t('reports.ca.quarter')}</button>
	</div>
	<div class="flex items-center gap-1">
		<button
			type="button"
			class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface"
			aria-label={t(mode === 'month' ? 'reports.ca.prev_month' : 'reports.ca.prev_quarter')}
			onclick={() => step(-1)}
		>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.27-5.27a.75.75 0 0 1 0-1.06l5.27-5.27a.75.75 0 0 1 1.06 0Z" /></svg>
		</button>
		<p class="min-w-36 px-2 text-center font-bold whitespace-nowrap" aria-live="polite">{name}</p>
		<button
			type="button"
			class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface disabled:opacity-40"
			aria-label={t(mode === 'month' ? 'reports.ca.next_month' : 'reports.ca.next_quarter')}
			disabled={atEnd}
			onclick={() => step(1)}
		>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M7.2 15.8a.75.75 0 0 1 0-1.06L11.94 10 7.2 5.26a.75.75 0 1 1 1.06-1.06l5.27 5.27a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 0 1-1.06 0Z" /></svg>
		</button>
	</div>
</div>

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !pack && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if pack && g1 && g3}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<!-- the pack to send -->
		<section class="rounded-2xl bg-band p-5 text-on-dark sm:p-6">
			<p class="text-sm font-semibold text-on-dark-mute">{subtitle}</p>
			<h2 class="mt-1 text-2xl font-extrabold text-balance">{t('reports.ca.title', { period: name })}</h2>
			<p class="mt-2 max-w-2xl text-on-dark-2">{t('reports.ca.intro')}</p>
			{#if pack.identity?.gstin}
				<p class="mt-2 text-sm font-semibold text-on-dark-mute">{t('reports.ca.identity', { name: pack.identity.legal_name, gstin: pack.identity.gstin, pan: pack.identity.pan, fy: pack.identity.financial_year })}</p>
			{/if}
			<Button variant="accent" loading={downloading} onclick={download} class="mt-4 min-h-12 w-full px-5 text-base sm:w-auto">
				<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"><path d="M10.75 2.75a.75.75 0 0 0-1.5 0v8.69L6.28 8.47a.75.75 0 0 0-1.06 1.06l4.25 4.25a.75.75 0 0 0 1.06 0l4.25-4.25a.75.75 0 1 0-1.06-1.06l-2.97 2.97V2.75Z" /><path d="M3.5 12.75a.75.75 0 0 0-1.5 0v2.5A2.75 2.75 0 0 0 4.75 18h10.5A2.75 2.75 0 0 0 18 15.25v-2.5a.75.75 0 0 0-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5Z" /></svg>
				{t('reports.ca.download')}
			</Button>
		</section>
		{#if note}<Notice kind={note.kind}>{note.text}</Notice>{/if}
		{#if inProgress}<Notice kind="info">{t('reports.ca.in_progress')}</Notice>{/if}
		{#if alerts.length}
			<Notice kind="warning">
				<p class="font-bold">{t('reports.ca.checks')}</p>
				<ul class="mt-1 list-disc pl-5">
					{#each alerts as c, i (i)}<li>{c.text}</li>{/each}
				</ul>
			</Notice>
		{/if}

		<!-- GSTR-3B: output minus credit equals what to pay -->
		<section class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
			<h2 class="text-lg font-extrabold">{t('reports.ca.gst.title')}</h2>
			<p class="mb-3 text-sm text-slate">{t('reports.ca.gst.intro')}</p>
			<div class="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)_auto_minmax(0,1fr)] sm:gap-3">
				<div class="flex min-w-0 flex-col rounded-xl bg-wash p-4 ring-1 ring-rule">
					<p class="text-sm font-semibold text-ink-2">{t('reports.ca.gst.output')}</p>
					<p class="mt-1 text-2xl font-extrabold whitespace-nowrap tabular">{rupees(g3.output_tax_paise)}</p>
					<p class="mt-auto pt-1 text-sm text-slate">{t('reports.ca.gst.output_sub', { amount: rupees(g3.outward_taxable_paise) })}</p>
				</div>
				<div class="hidden place-items-center text-2xl font-bold text-slate sm:grid" aria-hidden="true">−</div>
				<div class="flex min-w-0 flex-col rounded-xl bg-wash p-4 ring-1 ring-rule">
					<p class="text-sm font-semibold text-ink-2"><span class="mr-1 sm:hidden" aria-hidden="true">−</span><span class="sr-only">{t('reports.ca.gst.minus')} </span>{t('reports.ca.gst.credit')}</p>
					<p class="mt-1 text-2xl font-extrabold whitespace-nowrap tabular">{rupees(g3.itc_total_paise)}</p>
					<p class="mt-auto pt-1 text-sm text-slate">{g3.itc_ineligible_paise ? t('reports.ca.gst.not_claimable', { amount: rupees(g3.itc_ineligible_paise) }) : t('reports.ca.gst.credit_sub', { purchases: rupees(g3.itc_purchases_paise), expenses: rupees(g3.itc_expenses_paise) })}</p>
				</div>
				<div class="hidden place-items-center text-2xl font-bold text-slate sm:grid" aria-hidden="true">=</div>
				<div class="flex min-w-0 flex-col rounded-xl bg-ink p-4 text-paper ring-1 ring-ink">
					<p class="text-sm font-semibold text-on-dark-mute"><span class="mr-1 sm:hidden" aria-hidden="true">=</span><span class="sr-only">{t('reports.ca.gst.equals')} </span>{t('reports.ca.gst.pay')}</p>
					<p class="mt-1 text-2xl font-extrabold whitespace-nowrap tabular">{rupees(g3.net_payable_paise)}</p>
					<p class="mt-auto pt-1 text-sm text-on-dark-mute">{t('reports.ca.gst.pay_sub')}</p>
				</div>
			</div>
			{#if extraCredit}
				<p class="mt-3 text-sm font-semibold text-ink-2">{t('reports.ca.gst.extra_credit', { amount: rupees(extraCredit) })}</p>
			{/if}
			{#if g3.rcm?.tax_paise}
				<dl class="mt-3 flex items-baseline justify-between gap-3 border-t border-rule pt-3 text-sm">
					<dt class="text-ink-2">{t('reports.ca.gst.rcm')}</dt>
					<dd class="font-bold whitespace-nowrap tabular">+ {rupees(g3.rcm.tax_paise)}</dd>
				</dl>
			{/if}
			<dl class="mt-3 flex items-baseline justify-between gap-3 border-t border-rule pt-3 text-sm">
				<dt class="text-ink-2">{t('reports.ca.gst.credit_notes')}</dt>
				<dd class="font-bold tabular">{count('reports.ca.n.notes', g1.credit_notes.length)} · {rupees(g3.credit_notes_paise)}</dd>
			</dl>
			{#if g3.note}
				<p class="mt-3 flex gap-2 text-sm text-slate">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm.75 11.5a.75.75 0 0 1-1.5 0v-4a.75.75 0 0 1 1.5 0v4ZM10 7.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg>
					<span>{g3.note}</span>
				</p>
			{/if}
		</section>

		<!-- GSTR-1: the sales return -->
		<section class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
			<h2 class="text-lg font-extrabold">{t('reports.ca.g1.title')}</h2>
			<p class="mb-3 text-sm text-slate">{t('reports.ca.g1.intro')}</p>
			{#if !g1.totals.bills}
				<p class="rounded-xl bg-wash p-6 text-center text-slate">{t('reports.ca.g1.empty')}</p>
			{:else}
				<ul class="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-3">
					{#each [{ k: 'bills', v: formatNumber(g1.totals.bills) }, { k: 'taxable', v: rupees(g1.totals.taxable_paise) }, { k: 'cgst', v: rupees(g1.totals.cgst_paise) }, { k: 'sgst', v: rupees(g1.totals.sgst_paise) }, { k: 'igst', v: rupees(g1.totals.igst_paise) }, { k: 'total', v: rupees(g1.totals.total_paise) }] as tile (tile.k)}
						<li class="min-w-0 rounded-xl bg-wash p-3 ring-1 ring-rule sm:p-4">
							<p class="text-sm text-slate">{t(`reports.ca.g1.${tile.k}`)}</p>
							<p class="mt-1 text-lg font-extrabold whitespace-nowrap tabular sm:text-xl">{tile.v}</p>
						</li>
					{/each}
				</ul>

				<div class="mt-3 rounded-xl bg-wash px-4 py-3 text-sm ring-1 ring-rule">
					<p class="font-bold">{t('reports.ca.g1.docs')}</p>
					<p class="mt-0.5 text-ink-2">
						{#if g1.documents.first}
							<span class="whitespace-nowrap tabular">{g1.documents.first}</span>
							{t('reports.ca.g1.to')}
							<span class="whitespace-nowrap tabular">{g1.documents.last}</span>
							·
						{/if}
						<span class="whitespace-nowrap">{t('reports.ca.g1.issued', { count: formatNumber(g1.documents.issued) })}</span>
						·
						<span class="whitespace-nowrap">{t('reports.ca.g1.cancelled', { count: formatNumber(g1.documents.cancelled) })}</span>
					</p>
				</div>

				<div class="mt-3 divide-y divide-rule overflow-hidden rounded-xl ring-1 ring-rule">
					<details class="group">
						{@render disclosure(t('reports.ca.g1.b2b'), t('reports.ca.g1.b2b_hint'), count('reports.ca.n.bills', g1.b2b_count))}
						{#if g1.b2b.length}
							<div class="overflow-x-auto border-t border-rule">
								<table class="w-full min-w-[40rem] text-sm">
									<thead class="text-left text-slate">
										<tr>
											<th scope="col" class="whitespace-nowrap px-4 py-2 font-semibold">{t('reports.ca.col.bill')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 font-semibold">{t('reports.ca.col.buyer')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 font-semibold">{t('reports.ca.col.place')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 text-right font-semibold">{t('reports.ca.col.taxable')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 text-right font-semibold">{t('reports.ca.col.tax')}</th>
											<th scope="col" class="whitespace-nowrap px-4 py-2 text-right font-semibold">{t('reports.ca.col.total')}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-rule border-t border-rule">
										{#each g1.b2b as r (r.bill)}
											<tr>
												<td class="px-4 py-2 whitespace-nowrap"><span class="font-semibold tabular">{r.bill}</span><span class="block text-slate">{shortDate(r.date)}</span></td>
												<td class="px-3 py-2"><span class="font-semibold">{r.buyer || '—'}</span><span class="block whitespace-nowrap text-slate tabular">{r.gstin}</span></td>
												<td class="px-3 py-2 whitespace-nowrap tabular">{r.place_of_supply || '—'}</td>
												<td class="px-3 py-2 text-right whitespace-nowrap tabular">{rupees(r.taxable_paise)}</td>
												<td class="px-3 py-2 text-right whitespace-nowrap tabular">{rupees(r.cgst_paise + r.sgst_paise + r.igst_paise)}</td>
												<td class="px-4 py-2 text-right font-bold whitespace-nowrap tabular">{rupees(r.total_paise)}</td>
											</tr>
										{/each}
									</tbody>
								</table>
							</div>
						{:else}
							<p class="border-t border-rule px-4 py-3 text-sm text-slate">{t('reports.ca.g1.none')}</p>
						{/if}
					</details>

					<details class="group">
						{@render disclosure(t('reports.ca.g1.b2cs'), t('reports.ca.g1.b2cs_hint'), count('reports.ca.n.rows', g1.b2cs.length))}
						{#if g1.b2cs.length}
							<div class="overflow-x-auto border-t border-rule">
								<table class="w-full min-w-[32rem] text-sm">
									<thead class="text-left text-slate">
										<tr>
											<th scope="col" class="whitespace-nowrap px-4 py-2 font-semibold">{t('reports.ca.col.place')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 font-semibold">{t('reports.ca.col.type')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 text-right font-semibold">{t('reports.ca.col.rate')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 text-right font-semibold">{t('reports.ca.col.taxable')}</th>
											<th scope="col" class="whitespace-nowrap px-4 py-2 text-right font-semibold">{t('reports.ca.col.tax')}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-rule border-t border-rule">
										{#each g1.b2cs as r, i (i)}
											<tr>
												<td class="px-4 py-2 font-semibold whitespace-nowrap">{r.place_of_supply || '—'}</td>
												<td class="px-3 py-2 whitespace-nowrap">{supplyType(r.supply)}</td>
												<td class="px-3 py-2 text-right whitespace-nowrap tabular">{rate(r.rate_pct)}</td>
												<td class="px-3 py-2 text-right whitespace-nowrap tabular">{rupees(r.taxable_paise)}</td>
												<td class="px-4 py-2 text-right font-bold whitespace-nowrap tabular">{rupees(r.tax_paise)}</td>
											</tr>
										{/each}
									</tbody>
								</table>
							</div>
						{:else}
							<p class="border-t border-rule px-4 py-3 text-sm text-slate">{t('reports.ca.g1.none')}</p>
						{/if}
					</details>

					<details class="group">
						{@render disclosure(t('reports.ca.g1.hsn'), t('reports.ca.g1.hsn_hint'), count('reports.ca.n.rows', g1.hsn.length))}
						{#if hsnMissing}
							<p class="border-t border-rule bg-warning-100 px-4 py-2.5 text-sm font-medium text-warning">{t('reports.ca.g1.hsn_missing')}</p>
						{/if}
						{#if g1.hsn.length}
							<div class="overflow-x-auto border-t border-rule">
								<table class="w-full min-w-[40rem] text-sm">
									<thead class="text-left text-slate">
										<tr>
											<th scope="col" class="whitespace-nowrap px-4 py-2 font-semibold">{t('reports.ca.col.hsn')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 text-right font-semibold">{t('reports.ca.col.rate')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 text-right font-semibold">{t('reports.ca.col.qty')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 text-right font-semibold">{t('reports.ca.col.taxable')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 text-right font-semibold">{t('reports.ca.col.tax')}</th>
											<th scope="col" class="whitespace-nowrap px-4 py-2 text-right font-semibold">{t('reports.ca.col.total')}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-rule border-t border-rule">
										{#each g1.hsn as r, i (i)}
											<tr>
												<td class="px-4 py-2">
													{#if r.hsn}<span class="font-semibold whitespace-nowrap tabular">{r.hsn}</span>{:else}<span class="text-slate">{t('reports.ca.g1.no_code')}</span>{/if}
													{#if r.description}<span class="block text-slate">{r.description}</span>{/if}
												</td>
												<td class="px-3 py-2 text-right whitespace-nowrap tabular">{rate(r.rate_pct)}</td>
												<td class="px-3 py-2 text-right whitespace-nowrap tabular">{formatNumber(r.qty, 2)}</td>
												<td class="px-3 py-2 text-right whitespace-nowrap tabular">{rupees(r.taxable_paise)}</td>
												<td class="px-3 py-2 text-right whitespace-nowrap tabular">{rupees(r.tax_paise)}</td>
												<td class="px-4 py-2 text-right font-bold whitespace-nowrap tabular">{rupees(r.total_paise)}</td>
											</tr>
										{/each}
									</tbody>
								</table>
							</div>
						{:else}
							<p class="border-t border-rule px-4 py-3 text-sm text-slate">{t('reports.ca.g1.none')}</p>
						{/if}
					</details>

					<details class="group">
						{@render disclosure(t('reports.ca.g1.notes'), t('reports.ca.g1.notes_hint'), count('reports.ca.n.notes', g1.credit_notes.length))}
						{#if g1.credit_notes.length}
							<div class="overflow-x-auto border-t border-rule">
								<table class="w-full min-w-[36rem] text-sm">
									<thead class="text-left text-slate">
										<tr>
											<th scope="col" class="whitespace-nowrap px-4 py-2 font-semibold">{t('reports.ca.col.note')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 font-semibold">{t('reports.ca.col.against')}</th>
											<th scope="col" class="whitespace-nowrap px-3 py-2 font-semibold">{t('reports.ca.col.reason')}</th>
											<th scope="col" class="whitespace-nowrap px-4 py-2 text-right font-semibold">{t('reports.ca.col.amount')}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-rule border-t border-rule">
										{#each g1.credit_notes as r, i (i)}
											<tr>
												<td class="px-4 py-2 whitespace-nowrap"><span class="font-semibold tabular">{r.credit_note || '—'}</span><span class="block text-slate">{shortDate(r.date)}</span></td>
												<td class="px-3 py-2 whitespace-nowrap tabular">{r.against_bill}{#if r.gstin}<span class="block text-slate">{r.gstin}</span>{/if}</td>
												<td class="px-3 py-2">{r.reason || '—'}</td>
												<td class="px-4 py-2 text-right font-bold whitespace-nowrap tabular">{rupees(r.amount_paise)}</td>
											</tr>
										{/each}
									</tbody>
								</table>
							</div>
						{:else}
							<p class="border-t border-rule px-4 py-3 text-sm text-slate">{t('reports.ca.g1.none')}</p>
						{/if}
					</details>
				</div>
			{/if}
		</section>

		<!-- registers: each is a spreadsheet in the ZIP -->
		<section>
			<h2 class="text-lg font-extrabold">{t('reports.ca.reg.title')}</h2>
			<p class="mb-3 text-sm text-slate">{t('reports.ca.reg.intro')}</p>
			<ul class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
				{#each [{ k: 'sales', n: 'reports.ca.n.bills', r: pack.registers.sales }, { k: 'purchases', n: 'reports.ca.n.entries', r: pack.registers.purchases }, { k: 'expenses', n: 'reports.ca.n.entries', r: pack.registers.expenses }, { k: 'salaries', n: 'reports.ca.n.entries', r: pack.registers.salaries }] as reg (reg.k)}
					<li class="flex min-w-0 flex-col rounded-2xl bg-paper p-4 ring-1 ring-rule">
						<p class="text-sm text-slate">{t(`reports.ca.reg.${reg.k}`)}</p>
						<p class="mt-1 text-lg font-extrabold whitespace-nowrap tabular sm:text-xl">{rupees(reg.r.total_paise)}</p>
						<p class="mt-auto pt-1 text-sm text-ink-2">{count(reg.n, reg.r.rows)}</p>
					</li>
				{/each}
				<li class="col-span-2 flex min-w-0 flex-col rounded-2xl bg-paper p-4 ring-1 ring-rule sm:col-span-1">
					<p class="text-sm text-slate">{t('reports.ca.reg.cash_book')}</p>
					<p class="mt-1 text-lg font-extrabold whitespace-nowrap tabular sm:text-xl">{formatNumber(pack.registers.cash_book.rows)}</p>
					<p class="mt-auto pt-1 text-sm text-ink-2">{t('reports.ca.reg.cash_sub')}</p>
				</li>
			</ul>
		</section>

		<!-- dues, as at the end of the period (today while it runs) -->
		<div class="grid gap-4 sm:grid-cols-2">
			<section class="flex min-w-0 flex-col rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
				<h2 class="text-lg font-extrabold">{t('reports.ca.owed.title')}</h2>
				<p class="text-sm text-slate">{t('reports.ca.dues.as_at', { date: longDate(pack.as_at) })}</p>
				<p class="mt-2 text-2xl font-extrabold whitespace-nowrap tabular">{rupees(pack.receivables_paise)}</p>
				{#if owed.length}
					<ul class="mt-3 divide-y divide-rule border-t border-rule text-sm">
						{#each owed.slice(0, TOP) as r, i (i)}
							<li class="flex items-baseline justify-between gap-3 py-2">
								<span class="min-w-0"><span class="font-semibold">{r.customer || '—'}</span> <span class="whitespace-nowrap text-slate tabular">{r.phone}</span></span>
								<span class="shrink-0 font-bold tabular">{rupees(r.balance_paise)}</span>
							</li>
						{/each}
					</ul>
					{#if owed.length > TOP}<p class="mt-1 text-sm text-slate">{t('reports.ca.dues.more', { count: formatNumber(owed.length - TOP) })}</p>{/if}
				{:else}
					<p class="mt-3 text-sm text-slate">{t('reports.ca.owed.empty')}</p>
				{/if}
			</section>
			<section class="flex min-w-0 flex-col rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
				<h2 class="text-lg font-extrabold">{t('reports.ca.owe.title')}</h2>
				<p class="text-sm text-slate">{t('reports.ca.dues.as_at', { date: longDate(pack.as_at) })}</p>
				<p class="mt-2 text-2xl font-extrabold whitespace-nowrap tabular">{rupees(pack.payables_paise)}</p>
				{#if owe.length}
					<ul class="mt-3 divide-y divide-rule border-t border-rule text-sm">
						{#each owe.slice(0, TOP) as r, i (i)}
							<li class="flex items-baseline justify-between gap-3 py-2">
								<span class="min-w-0">
									<span class="font-semibold">{r.supplier || '—'}</span>
									{#if r.overdue_days > 0}<span class="block font-semibold text-warning">{count('reports.ca.overdue', r.overdue_days)}</span>{/if}
								</span>
								<span class="shrink-0 font-bold tabular">{rupees(r.balance_paise)}</span>
							</li>
						{/each}
					</ul>
					{#if owe.length > TOP}<p class="mt-1 text-sm text-slate">{t('reports.ca.dues.more', { count: formatNumber(owe.length - TOP) })}</p>{/if}
				{:else}
					<p class="mt-3 text-sm text-slate">{t('reports.ca.owe.empty')}</p>
				{/if}
			</section>
		</div>

		<!-- profit, one line a month -->
		<section class="rounded-2xl bg-paper ring-1 ring-rule">
			<div class="px-4 pt-4 sm:px-5 sm:pt-5">
				<h2 class="text-lg font-extrabold">{t('reports.ca.pl.title')}</h2>
				<p class="text-sm text-slate">{t('reports.ca.pl.intro')}</p>
			</div>
			<ul class="mt-3 divide-y divide-rule border-t border-rule">
				{#each pack.profit_and_loss as m (`${m.year}-${m.month}`)}
					{@render plRow(monthName(m), m, false)}
				{/each}
				{#if pack.profit_and_loss.length > 1}
					{@render plRow(t('reports.ca.pl.total'), plTotal, true)}
				{/if}
			</ul>
		</section>

		<!-- the CA's own login -->
		<section class="flex gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
			<span class="grid size-10 shrink-0 place-items-center rounded-full bg-accent-100 text-accent-txt" aria-hidden="true">
				<svg viewBox="0 0 20 20" class="size-5" fill="currentColor"><path d="M10 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM6 8a2 2 0 1 1-4 0 2 2 0 0 1 4 0ZM1.49 15.33a.68.68 0 0 1-.28-.6A4.5 4.5 0 0 1 6.5 10.5c.33.03.65.1.96.2A6.97 6.97 0 0 0 5 15.82v.18c-1.33-.06-2.54-.3-3.51-.67ZM18.79 14.73a.68.68 0 0 1-.28.6c-.97.37-2.18.61-3.51.67V16a6.97 6.97 0 0 0-2.46-5.3c.31-.1.63-.17.96-.2a4.5 4.5 0 0 1 5.29 4.23ZM18 8a2 2 0 1 1-4 0 2 2 0 0 1 4 0ZM5.3 16.34A5.5 5.5 0 0 1 14.7 16.34a.82.82 0 0 1 .3.66c-1.38.64-3.08 1-5 1s-3.62-.36-5-1a.82.82 0 0 1 .3-.66Z" /></svg>
			</span>
			<div class="min-w-0">
				<h2 class="font-extrabold">{t('reports.ca.share.title')}</h2>
				<p class="mt-0.5 text-sm text-ink-2">{t('reports.ca.share.body')}</p>
				{#if canTeam}
					<a href="/app/settings/team" class="-ml-2 mt-1 inline-flex min-h-11 items-center rounded-lg px-2 text-sm font-bold text-accent-txt hover:bg-accent-100">{t('reports.ca.share.open')}</a>
				{:else}
					<p class="mt-1 text-sm text-slate">{t('reports.ca.share.ask')}</p>
				{/if}
			</div>
		</section>
	</div>
{/if}

{#snippet plRow(label: string, m: { net_sales_paise: number; gross_profit_paise: number; operating_expenses_paise: number; net_profit_paise: number }, total: boolean)}
	<li class="px-4 py-3 sm:px-5 {total ? 'bg-wash' : ''}">
		<p class="mb-1.5 font-bold">{label}</p>
		<dl class="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
			{#each [{ k: 'sales', v: m.net_sales_paise }, { k: 'gross', v: m.gross_profit_paise }, { k: 'expenses', v: m.operating_expenses_paise }, { k: 'net', v: m.net_profit_paise }] as cell, i (cell.k)}
				<div class="min-w-0">
					<dt class="text-slate"><span class="hidden sm:inline" aria-hidden="true">{i ? '→ ' : ''}</span>{t(`reports.ca.pl.${cell.k}`)}</dt>
					<dd class="font-bold whitespace-nowrap tabular {cell.k === 'net' && cell.v < 0 ? 'text-danger' : ''}">{rupees(Math.round(cell.v / 100) * 100)}</dd>
				</div>
			{/each}
		</dl>
	</li>
{/snippet}
