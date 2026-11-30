<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import DayChart from './DayChart.svelte';
	import RangePicker from './RangePicker.svelte';
	import { fetchReport, parseIso, rangeProblem, weekdayName, type RangeReport } from './report.ts';

	/** Totals and averages read better in whole rupees. */
	const whole = (paise: number) => Math.round(paise / 100) * 100;

	let { start = $bindable(), end = $bindable(), location }: { start: string; end: string; location: string } = $props();

	let report = $state<RangeReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(s: string, e: string, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<RangeReport>('range', { start: s, end: e, location: loc });
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		if (start && end && !rangeProblem(start, end)) load(start, end, location);
	});

	const fullDate = (iso: string) =>
		new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }).format(parseIso(iso));

	// Table rows skip the year (the period is shown above) so the table fits a phone.
	const rowDate = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short' }).format(parseIso(iso));

	type Tile = { key: string; label: string; value: string; note?: string };
	// People who came (the guest count taken at billing) shows only when the period has one.
	const people = $derived(!!report?.guests);
	const tiles = $derived.by((): Tile[] => {
		if (!report) return [];
		const out: Tile[] = [
			{ key: 'bills', label: t('reports.day.bills'), value: formatNumber(report.bills) },
			{ key: 'avg', label: t('reports.day.average_bill'), value: rupees(whole(report.average_bill_paise)) },
			{ key: 'day', label: t('reports.range.average_day'), value: rupees(whole(report.average_day_paise)) },
			{ key: 'open', label: t('reports.range.days_open'), value: t('reports.range.days_open_n', { open: formatNumber(report.days_open), all: formatNumber(report.days.length) }) }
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
		return out;
	});
	const weekdayMax = $derived(Math.max(0, ...(report?.by_weekday ?? []).map((w) => w.average_sales_paise)));
	const rows = $derived([...(report?.days ?? [])].reverse()); // newest first in the table
</script>

<RangePicker bind:start bind:end id="range" />

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<p class="eyebrow mb-2">{t('reports.range.sales')}</p>
			<p class="text-5xl font-extrabold [overflow-wrap:anywhere] sm:text-6xl">{rupees(whole(report.sales_paise))}</p>
			<p class="mt-1 text-sm text-slate">{t('reports.range.between', { start: fullDate(report.start), end: fullDate(report.end) })}</p>
			{#if report.best_day}
				<p class="mt-4 border-t border-rule pt-4 text-sm">
					<span class="text-slate">{t('reports.range.best_day')}</span>
					<span class="font-bold">{fullDate(report.best_day.date)}</span>
					<span class="font-bold tabular">· {rupees(whole(report.best_day.sales_paise))}</span>
				</p>
			{/if}
		</section>

		<ul class="grid grid-cols-2 gap-3 {people ? 'sm:grid-cols-3 xl:grid-cols-6' : 'lg:grid-cols-4'}">
			{#each tiles as tile (tile.key)}
				<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
					<p class="text-sm text-slate">{tile.label}</p>
					<p class="mt-1 text-xl font-extrabold [overflow-wrap:anywhere]">{tile.value}</p>
					{#if tile.note}<p class="mt-0.5 text-xs text-slate">{tile.note}</p>{/if}
				</li>
			{/each}
		</ul>

		{#if !report.bills}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('reports.range.empty')}</p>
		{:else}
			<div class="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,1fr)]">
				<section class="min-w-0 rounded-2xl bg-paper p-5 ring-1 ring-rule">
					<h2 class="mb-4 text-lg font-extrabold">{t('reports.range.chart_title')}</h2>
					<DayChart days={report.days} best={report.best_day?.date ?? null} />

					<details class="mt-3 text-sm">
						<summary class="cursor-pointer py-1 font-semibold text-ink-2">{t('reports.show_numbers')}</summary>
						<div class="mt-2 max-h-96 overflow-auto rounded-lg ring-1 ring-rule">
							<table class="w-full text-sm">
								<thead class="sticky top-0 bg-paper text-left text-slate shadow-[0_1px_0_var(--color-rule)]">
									<tr>
										<th scope="col" class="px-2 py-2 sm:px-3 font-semibold">{t('reports.range.date')}</th>
										<th scope="col" class="px-2 py-2 sm:px-3 text-right font-semibold">{t('reports.day.bills')}</th>
										<th scope="col" class="px-2 py-2 sm:px-3 text-right font-semibold">{t('reports.range.sales')}</th>
										{#if people}<th scope="col" class="px-2 py-2 sm:px-3 text-right font-semibold">{t('reports.range.guests')}</th>{/if}
										<th scope="col" class="hidden px-2 py-2 sm:px-3 text-right font-semibold sm:table-cell">{t('reports.range.before_gst')}</th>
										<th scope="col" class="hidden px-2 py-2 sm:px-3 text-right font-semibold sm:table-cell">{t('reports.day.discounts')}</th>
										<!-- on a phone the people column takes the average bill's place -->
										<th scope="col" class="px-2 py-2 sm:px-3 text-right font-semibold {people ? 'hidden sm:table-cell' : ''}">{t('reports.day.average_bill')}</th>
									</tr>
								</thead>
								<tbody class="divide-y divide-rule">
									{#each rows as d (d.date)}
										<tr class={d.bills ? '' : 'text-slate'}>
											<th scope="row" class="px-2 py-1.5 sm:px-3 text-left font-semibold whitespace-nowrap">{rowDate(d.date)}</th>
											<td class="px-2 py-1.5 sm:px-3 text-right tabular">{formatNumber(d.bills)}</td>
											<td class="px-2 py-1.5 sm:px-3 text-right font-bold tabular">{rupees(d.sales_paise)}</td>
											{#if people}<td class="px-2 py-1.5 sm:px-3 text-right tabular">{d.guests ? formatNumber(d.guests) : '—'}</td>{/if}
											<td class="hidden px-2 py-1.5 sm:px-3 text-right tabular sm:table-cell">{rupees(d.net_sales_paise)}</td>
											<td class="hidden px-2 py-1.5 sm:px-3 text-right tabular sm:table-cell">{rupees(d.discount_paise)}</td>
											<td class="px-2 py-1.5 sm:px-3 text-right tabular {people ? 'hidden sm:table-cell' : ''}">{d.bills ? rupees(whole(d.average_bill_paise)) : '—'}</td>
										</tr>
									{/each}
								</tbody>
							</table>
						</div>
					</details>
				</section>

				<section class="min-w-0 rounded-2xl bg-paper p-5 ring-1 ring-rule">
					<h2 class="text-lg font-extrabold">{t('reports.range.by_weekday')}</h2>
					<p class="mb-3 text-sm text-slate">{t('reports.range.by_weekday_intro')}</p>
					<ul class="flex flex-col gap-3">
						{#each report.by_weekday as w (w.weekday)}
							{@const share = weekdayMax ? (w.average_sales_paise / weekdayMax) * 100 : 0}
							{@const top = weekdayMax > 0 && w.average_sales_paise === weekdayMax}
							<li>
								<div class="mb-1 flex items-baseline justify-between gap-3 text-sm">
									<span class="font-semibold">{weekdayName(w.weekday)}</span>
									<span class="font-bold tabular">{rupees(whole(w.average_sales_paise))}</span>
								</div>
								<div class="h-2 rounded-full bg-surface">
									<div class="h-2 rounded-full {top ? 'bg-accent' : 'bg-ink-2'}" style="width: {share}%"></div>
								</div>
							</li>
						{/each}
					</ul>
				</section>
			</div>
		{/if}
	</div>
{/if}
