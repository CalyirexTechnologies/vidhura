<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import RangePicker from './RangePicker.svelte';
	import { fetchReport, rangeProblem, type StaffReport } from './report.ts';

	/** Totals and averages read better in whole rupees. */
	const whole = (paise: number) => Math.round(paise / 100) * 100;

	let { start = $bindable(), end = $bindable(), location }: { start: string; end: string; location: string } = $props();

	let report = $state<StaffReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(s: string, e: string, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<StaffReport>('staff', { start: s, end: e, location: loc });
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		if (start && end && !rangeProblem(start, end)) load(start, end, location);
	});

	const people = $derived(report?.people ?? []);
	const anyServices = $derived(people.some((p) => p.services > 0));
	const share = (paise: number) => (report?.sales_paise ? (paise / report.sales_paise) * 100 : 0);
</script>

<RangePicker bind:start bind:end id="staff" />

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		{#if !people.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('reports.range.empty')}</p>
		{:else}
			<section class="rounded-2xl bg-paper ring-1 ring-rule">
				<div class="p-5 pb-3">
					<div class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
						<h2 class="text-lg font-extrabold">{t('reports.staff.title')}</h2>
						<p class="text-sm text-slate">{t('reports.staff.total', { amount: rupees(whole(report.sales_paise)) })}</p>
					</div>
					<p class="mt-1 text-sm text-slate">{t('reports.staff.how')}</p>
				</div>
				<ol class="divide-y divide-rule border-t border-rule">
					{#each people as p, i (p.membership_id ?? `none-${i}`)}
						{@const pct = share(p.sales_paise)}
						<li class="px-5 py-4">
							<div class="flex items-baseline justify-between gap-3">
								<p class="min-w-0">
									<span class="mr-1.5 text-slate tabular">{i + 1}.</span>
									<span class="font-bold">{p.membership_id ? p.name : t('reports.staff.unknown')}</span>
									{#if p.role}<span class="text-sm text-slate"> · {p.role}</span>{/if}
								</p>
								<p class="shrink-0 text-right">
									<span class="font-extrabold">{rupees(whole(p.sales_paise))}</span>
									<span class="text-sm text-slate tabular"> · {formatNumber(pct, 0)}%</span>
								</p>
							</div>
							<div class="mt-2 h-1.5 rounded-full bg-surface" aria-hidden="true">
								<div class="h-1.5 rounded-full bg-ink-2" style="width: {Math.max(pct, p.sales_paise > 0 ? 1 : 0)}%"></div>
							</div>
							<dl class="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm">
								<div class="flex gap-1"><dt class="text-slate">{t('reports.day.bills')}</dt><dd class="font-semibold tabular">{formatNumber(p.bills)}</dd></div>
								{#if anyServices}
									<div class="flex gap-1"><dt class="text-slate">{t('reports.staff.services')}</dt><dd class="font-semibold tabular">{formatNumber(p.services)}</dd></div>
								{/if}
								<div class="flex gap-1"><dt class="text-slate">{t('reports.day.average_bill')}</dt><dd class="font-semibold tabular">{rupees(whole(p.average_bill_paise))}</dd></div>
								<div class="flex gap-1">
									<dt class="text-slate">{t('reports.day.discounts')}</dt>
									<dd class="font-semibold tabular">{rupees(p.discount_given_paise)}</dd>
								</div>
							</dl>
						</li>
					{/each}
				</ol>
				<p class="border-t border-rule px-5 py-3 text-sm text-slate">{t('reports.staff.note')}</p>
			</section>
		{/if}
	</div>
{/if}
