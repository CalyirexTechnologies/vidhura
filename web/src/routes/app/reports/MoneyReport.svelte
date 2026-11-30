<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import DateStepper from './DateStepper.svelte';
	import { fetchReport, type MoneyReport } from './report.ts';

	let { date = $bindable(), location }: { date: string; location: string } = $props();

	let report = $state<MoneyReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(day: string, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<MoneyReport>('money', { date: day, location: loc });
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		if (date) load(date, location);
	});

	const discountTotal = $derived(report?.discounts_by_person.reduce((s, r) => s + r.discount_paise, 0) ?? 0);
	const voidTotal = $derived(report?.voids.reduce((s, r) => s + r.total_paise, 0) ?? 0);
	const refundTotal = $derived(report?.refunds.reduce((s, r) => s + r.amount_paise, 0) ?? 0);
	const short = $derived(report?.drawers.filter((d) => d.counted_paise !== null && d.difference_paise < 0).length ?? 0);
</script>

<div class="mb-5"><DateStepper bind:date id="money-date" /></div>

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<ul class="grid grid-cols-2 gap-3 lg:grid-cols-4">
			<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
				<p class="text-sm text-slate">{t('reports.money.discounts')}</p>
				<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere]">{rupees(discountTotal)}</p>
			</li>
			<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
				<p class="text-sm text-slate">{t('reports.money.cancelled')}</p>
				<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere]">{formatNumber(report.voids.length)} <span class="text-sm font-semibold text-slate">· {rupees(voidTotal)}</span></p>
			</li>
			<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
				<p class="text-sm text-slate">{t('reports.money.refunds')}</p>
				<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere]">{rupees(refundTotal)}</p>
			</li>
			<li class="min-w-0 rounded-2xl p-4 ring-1 {short ? 'bg-danger-100 ring-danger/30' : 'bg-paper ring-rule'}">
				<p class="text-sm {short ? 'text-danger' : 'text-slate'}">{t('reports.money.drawers_short')}</p>
				<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere] {short ? 'text-danger' : ''}">{formatNumber(short)}</p>
			</li>
		</ul>

		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
			<h2 class="text-lg font-extrabold">{t('reports.money.drawers')}</h2>
			<p class="mb-3 text-sm text-slate">{t('reports.money.drawers_intro')}</p>
			{#if !report.drawers.length}
				<p class="text-sm text-slate">{t('reports.money.no_drawers')}</p>
			{:else}
				<ul class="flex flex-col gap-2">
					{#each report.drawers as d, i (`${i}-${d.location}`)}
						{@const counted = d.counted_paise !== null}
						{@const diff = d.difference_paise}
						<li class="rounded-xl p-3 ring-1 {!counted ? 'ring-rule' : diff < 0 ? 'bg-danger-100 ring-danger/30' : diff > 0 ? 'bg-warning-100 ring-warning/30' : 'ring-rule'}">
							<div class="flex flex-wrap items-baseline justify-between gap-2">
								<span class="font-bold">{d.location}</span>
								{#if !counted}
									<span class="text-sm text-slate">{t('reports.money.not_counted')}</span>
								{:else if diff < 0}
									<span class="text-sm font-extrabold text-danger">{t('reports.money.short_by', { amount: rupees(-diff) })}</span>
								{:else if diff > 0}
									<span class="text-sm font-extrabold text-warning">{t('reports.money.over_by', { amount: rupees(diff) })}</span>
								{:else}
									<span class="text-sm font-bold text-success">{t('reports.money.matches')}</span>
								{/if}
							</div>
							<dl class="mt-1 flex flex-wrap gap-x-5 gap-y-0.5 text-sm">
								<div class="flex gap-1.5"><dt class="text-slate">{t('reports.money.expected')}</dt><dd class="font-semibold tabular">{rupees(d.expected_paise)}</dd></div>
								<div class="flex gap-1.5"><dt class="text-slate">{t('reports.money.counted')}</dt><dd class="font-semibold tabular">{counted ? rupees(d.counted_paise) : '—'}</dd></div>
							</dl>
						</li>
					{/each}
				</ul>
			{/if}
		</section>

		<div class="grid gap-4 lg:grid-cols-3">
			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
				<h2 class="mb-3 text-lg font-extrabold">{t('reports.money.by_person')}</h2>
				{#if !report.discounts_by_person.length}
					<p class="text-sm text-slate">{t('reports.money.no_discounts')}</p>
				{:else}
					<ul class="divide-y divide-rule text-sm">
						{#each [...report.discounts_by_person].sort((a, b) => b.discount_paise - a.discount_paise) as p (p.person)}
							<li class="flex items-baseline justify-between gap-3 py-2">
								<span class="min-w-0"><span class="font-semibold">{p.person}</span> <span class="text-slate">· {t('reports.money.bills_n', { count: p.bills })}</span></span>
								<span class="shrink-0 font-bold tabular">{rupees(p.discount_paise)}</span>
							</li>
						{/each}
					</ul>
				{/if}
			</section>

			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
				<h2 class="mb-3 text-lg font-extrabold">{t('reports.money.cancelled_bills')}</h2>
				{#if !report.voids.length}
					<p class="text-sm text-slate">{t('reports.money.no_voids')}</p>
				{:else}
					<ul class="divide-y divide-rule text-sm">
						{#each report.voids as v, i (`${i}-${v.bill_number}`)}
							<li class="py-2">
								<div class="flex items-baseline justify-between gap-3">
									<span class="font-semibold tabular">{t('reports.money.bill', { number: v.bill_number || '—' })}</span>
									<span class="shrink-0 font-bold tabular">{rupees(v.total_paise)}</span>
								</div>
								<p class="text-slate">{v.reason || t('reports.money.no_reason')}</p>
							</li>
						{/each}
					</ul>
				{/if}
			</section>

			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
				<h2 class="mb-3 text-lg font-extrabold">{t('reports.money.refunds')}</h2>
				{#if !report.refunds.length}
					<p class="text-sm text-slate">{t('reports.money.no_refunds')}</p>
				{:else}
					<ul class="divide-y divide-rule text-sm">
						{#each report.refunds as r, i (`${i}-${r.credit_note}`)}
							<li class="py-2">
								<div class="flex items-baseline justify-between gap-3">
									<span class="font-semibold tabular">{t('reports.money.credit_note', { number: r.credit_note || '—' })}</span>
									<span class="shrink-0 font-bold tabular">{rupees(r.amount_paise)}</span>
								</div>
								<p class="text-slate">{r.reason || t('reports.money.no_reason')}</p>
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		</div>
	</div>
{/if}
