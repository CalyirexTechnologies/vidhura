<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t, tFirst } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import DateStepper from './DateStepper.svelte';
	import HourChart from './HourChart.svelte';
	import { change, fetchReport, parseIso, shiftDate, today, type DayReport } from './report.ts';

	/** Averages read better in whole rupees. */
	const whole = (paise: number) => Math.round(paise / 100) * 100;

	let { date = $bindable(), location }: { date: string; location: string } = $props();

	let report = $state<DayReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(day: string, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<DayReport>('day', { date: day, location: loc });
		if (mine !== seq) return; // a newer request is on its way
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		if (date) load(date, location);
	});

	const weekday = $derived(date ? new Intl.DateTimeFormat(i18n.locale, { weekday: 'long' }).format(parseIso(date)) : '');
	const lastWeekLabel = $derived(
		date ? new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short' }).format(parseIso(shiftDate(date, -7))) : ''
	);
	const methods = $derived(
		report ? Object.entries(report.by_method).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]) : []
	);
	const methodTotal = $derived(methods.reduce((s, [, v]) => s + v, 0));
	type Tile = { key: string; label: string; value: string; note?: string; warn?: boolean };
	// People who came (the guest count taken at billing) shows only on days that have one.
	const people = $derived(!!report?.guests);
	const tiles = $derived.by((): Tile[] => {
		if (!report) return [];
		const out: Tile[] = [
			{ key: 'bills', label: t('reports.day.bills'), value: formatNumber(report.bills) },
			{ key: 'avg', label: t('reports.day.average_bill'), value: rupees(whole(report.average_bill_paise)) }
		];
		if (report.guests) {
			const partial = report.guest_bills < report.bills;
			out.push({
				key: 'people',
				label: t('reports.day.guests'),
				value: formatNumber(report.guests),
				note: partial ? t('reports.day.guests_from', { n: formatNumber(report.guest_bills), all: formatNumber(report.bills) }) : undefined
			});
			if (report.per_guest_paise) out.push({ key: 'per', label: t('reports.day.per_guest'), value: rupees(whole(report.per_guest_paise)) });
		}
		out.push(
			{ key: 'gst', label: t('reports.day.gst'), value: rupees(report.gst_paise) },
			{ key: 'disc', label: t('reports.day.discounts'), value: rupees(report.discount_paise) },
			{ key: 'ref', label: t('reports.day.refunded'), value: rupees(report.refunded_paise) },
			{ key: 'void', label: t('reports.day.cancelled'), value: formatNumber(report.voided_bills), warn: report.voided_bills > 0 }
		);
		return out;
	});
</script>

{#snippet delta(now: number, base: number | null)}
	{@const pct = change(now, base)}
	{#if !report?.bills}
		<!-- no bills yet: a "down 100%" would only alarm -->
	{:else if pct === null}
		<span class="text-slate">{t('reports.no_compare')}</span>
	{:else if Math.abs(pct) < 1}
		<span class="font-semibold text-ink-2">{t('reports.about_same')}</span>
	{:else}
		<span class="inline-flex items-center gap-1 font-bold {pct > 0 ? 'text-success' : 'text-danger'}">
			<svg viewBox="0 0 20 20" class="size-3.5 {pct > 0 ? '' : 'rotate-180'}" fill="currentColor" aria-hidden="true"><path d="M10 4 16 12H4Z" /></svg>
			{t(pct > 0 ? 'reports.up' : 'reports.down', { pct: `${formatNumber(Math.abs(pct), 0)}%` })}
		</span>
	{/if}
{/snippet}

<div class="mb-5"><DateStepper bind:date id="day-date" /></div>

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<p class="eyebrow mb-2">{t('reports.day.sales')}</p>
			<p class="text-5xl font-extrabold sm:text-6xl">{rupees(report.sales_paise)}</p>
			<p class="mt-1 text-sm text-slate">{t('reports.day.before_gst', { amount: rupees(report.net_sales_paise) })}</p>
			{#if report.bills === 0}
				<p class="mt-3 text-sm text-slate">{t('reports.day.no_bills')}</p>
			{/if}
			<dl class="mt-5 grid gap-3 border-t border-rule pt-4 sm:grid-cols-2">
				<div>
					<dt class="text-sm text-slate">{t('reports.day.vs_last_week', { weekday, date: lastWeekLabel })}</dt>
					<dd class="mt-0.5 flex flex-wrap items-baseline gap-x-2">
						<span class="font-bold tabular">{rupees(whole(report.same_day_last_week.sales_paise))}</span>
						{@render delta(report.sales_paise, report.same_day_last_week.sales_paise)}
					</dd>
				</div>
				<div>
					<dt class="text-sm text-slate">{t('reports.day.vs_normal', { weekday })}</dt>
					<dd class="mt-0.5 flex flex-wrap items-baseline gap-x-2">
						{#if report.normal_day_sales_paise === null}
							<span class="text-slate">{t('reports.day.no_history')}</span>
						{:else}
							<span class="font-bold tabular">{rupees(whole(report.normal_day_sales_paise))}</span>
							{@render delta(report.sales_paise, report.normal_day_sales_paise)}
						{/if}
					</dd>
				</div>
			</dl>
			{#if date === today()}
				<p class="mt-3 text-xs text-slate">{t('reports.day.not_over')}</p>
			{/if}
		</section>

		<ul class="grid grid-cols-2 gap-3 {people ? 'sm:grid-cols-4' : 'sm:grid-cols-3 lg:grid-cols-6'}">
			{#each tiles as tile (tile.key)}
				<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
					<p class="text-sm text-slate">{tile.label}</p>
					<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere] {tile.warn ? 'text-warning' : ''}">{tile.value}</p>
					{#if tile.note}<p class="mt-0.5 text-xs text-slate">{tile.note}</p>{/if}
				</li>
			{/each}
		</ul>

		<div class="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
			<section class="min-w-0 rounded-2xl bg-paper p-5 ring-1 ring-rule">
				<h2 class="mb-4 text-lg font-extrabold">{t('reports.day.by_hour')}</h2>
				<HourChart values={report.by_hour} />
			</section>

			<div class="flex min-w-0 flex-col gap-4">
				<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
					<h2 class="mb-3 text-lg font-extrabold">{t('reports.day.by_method')}</h2>
					{#if !methods.length}
						<p class="text-sm text-slate">{t('reports.day.no_payments')}</p>
					{:else}
						<ul class="flex flex-col gap-3">
							{#each methods as [method, amount] (method)}
								{@const share = methodTotal ? (amount / methodTotal) * 100 : 0}
								<li>
									<div class="mb-1 flex items-baseline justify-between gap-3 text-sm">
										<span class="font-semibold">{tFirst([`pay.${method}`], method)}</span>
										<span class="tabular"><b>{rupees(amount)}</b> <span class="text-slate">· {formatNumber(share, 0)}%</span></span>
									</div>
									<div class="h-2 rounded-full bg-surface"><div class="h-2 rounded-full bg-ink-2" style="width: {share}%"></div></div>
								</li>
							{/each}
						</ul>
					{/if}
				</section>

				<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
					<h2 class="mb-3 text-lg font-extrabold">{t('reports.day.top_items')}</h2>
					{#if !report.top_items.length}
						<p class="text-sm text-slate">{t('reports.day.no_items')}</p>
					{:else}
						<ol class="divide-y divide-rule text-sm">
							{#each report.top_items as item, i (`${i}-${item.name}`)}
								<li class="flex items-baseline justify-between gap-3 py-2">
									<span class="min-w-0"><span class="mr-2 text-slate tabular">{i + 1}.</span><span class="font-semibold">{item.name}</span> <span class="text-slate">× {formatNumber(item.qty, 2)}</span></span>
									<span class="shrink-0 font-bold tabular">{rupees(item.revenue_paise)}</span>
								</li>
							{/each}
						</ol>
					{/if}
				</section>
			</div>
		</div>
	</div>
{/if}
