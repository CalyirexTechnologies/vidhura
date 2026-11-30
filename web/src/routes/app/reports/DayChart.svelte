<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { columnPath, compactRupees, niceTicks, parseIso, type RangeDay } from './report.ts';

	// Sales for each day of the period: one series, so the title names it and there is no legend. Columns grow from
	// one baseline with 4px rounded tops; the best day is in the brand colour with its value on the cap. Hover, or
	// focus the chart and use the arrow keys, to read any day; the same numbers are in the table below.
	let { days, best }: { days: RangeDay[]; best: string | null } = $props();

	let width = $state(0);
	let active = $state<number | null>(null);

	const H = 220;
	const PAD = { top: 22, right: 4, bottom: 26, left: 48 };

	const max = $derived(Math.max(0, ...days.map((d) => d.sales_paise)));
	const ticks = $derived(niceTicks(max));
	const top = $derived(ticks[ticks.length - 1] || 1);
	const bestIndex = $derived(best ? days.findIndex((d) => d.date === best) : -1);

	const plotW = $derived(Math.max(0, width - PAD.left - PAD.right));
	const plotH = H - PAD.top - PAD.bottom;
	const base = H - PAD.bottom;
	const slot = $derived(days.length ? plotW / days.length : 0);
	// A 2px gap between neighbours while there is room for it; very long periods draw hairline columns.
	const gap = $derived(slot >= 6 ? 2 : slot >= 3 ? 1 : 0);
	const barW = $derived(Math.max(0.75, Math.min(24, slot - gap)));
	const y = (v: number) => PAD.top + (1 - Math.max(0, v) / top) * plotH;
	const xOf = (i: number) => PAD.left + i * slot + (slot - barW) / 2;

	// Date labels at least ~48px apart; weekly and longer steps start on Mondays so they read as week starts.
	const labelStep = $derived.by(() => {
		for (const step of [1, 2, 7, 14, 28, 56, 91]) if (step * slot >= 48) return step;
		return 182;
	});
	const firstLabel = $derived(labelStep >= 7 ? Math.max(0, days.findIndex((d) => d.weekday === 0)) : 0);
	const dayLabel = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short' }).format(parseIso(iso));
	const longLabel = (iso: string) =>
		new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }).format(parseIso(iso));

	function dayText(d: RangeDay | undefined): string {
		if (!d) return '';
		return `${longLabel(d.date)}: ${rupees(d.sales_paise)}, ${d.bills ? t('reports.range.tip_bills', { bills: formatNumber(d.bills), avg: rupees(Math.round(d.average_bill_paise / 100) * 100) }) : t('reports.range.closed')}`;
	}

	const summary = $derived(
		bestIndex >= 0
			? t('reports.range.chart_summary', { date: longLabel(days[bestIndex].date), amount: rupees(days[bestIndex].sales_paise) })
			: t('reports.range.no_sales')
	);

	const tip = $derived.by(() => {
		if (active === null || !days[active]) return null;
		const d = days[active];
		const cx = PAD.left + active * slot + slot / 2;
		const align = cx < 80 ? 'left' : cx > width - 80 ? 'right' : 'center';
		return { cx, top: y(d.sales_paise), align, day: d };
	});

	function onpointermove(event: PointerEvent) {
		const box = (event.currentTarget as SVGElement).getBoundingClientRect();
		const i = Math.floor((event.clientX - box.left - PAD.left) / (slot || 1));
		active = i >= 0 && i < days.length ? i : null;
	}

	function onkeydown(event: KeyboardEvent) {
		const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		if (event.key === 'Home' || event.key === 'End') {
			event.preventDefault();
			active = event.key === 'Home' ? 0 : days.length - 1;
		} else if (step) {
			event.preventDefault();
			active = Math.min(days.length - 1, Math.max(0, (active ?? (step > 0 ? -1 : days.length)) + step));
		}
	}
</script>

<div class="relative" bind:clientWidth={width}>
	{#if width > 0 && max > 0}
		<!-- Keyboard: the chart is a slider over the days, so the arrow keys read one day at a time. -->
		<svg
			{width}
			height={H}
			viewBox="0 0 {width} {H}"
			role="slider"
			aria-label={`${t('reports.range.chart_title')}. ${summary}`}
			aria-valuemin={1}
			aria-valuemax={days.length}
			aria-valuenow={(active ?? Math.max(0, bestIndex)) + 1}
			aria-valuetext={dayText(days[active ?? Math.max(0, bestIndex)])}
			tabindex="0"
			class="block overflow-visible rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ink"
			{onpointermove}
			onpointerleave={() => (active = null)}
			onfocus={() => (active ??= bestIndex >= 0 ? bestIndex : days.length - 1)}
			onblur={() => (active = null)}
			{onkeydown}
		>
			{#each ticks as tick (tick)}
				<line x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} class="stroke-rule" stroke-width="1" shape-rendering="crispEdges" />
				<text x={PAD.left - 8} y={y(tick)} dy="0.32em" text-anchor="end" class="fill-slate text-[11px] tabular">{compactRupees(tick)}</text>
			{/each}

			{#if active !== null}
				<!-- the hovered day's column, as a quiet band behind the bar -->
				<rect x={PAD.left + active * slot} y={PAD.top} width={slot} height={plotH} class="fill-surface" />
			{/if}

			{#each days as d, i (d.date)}
				{#if d.sales_paise > 0}
					<path d={columnPath(xOf(i), y(d.sales_paise), barW, base)} class={i === bestIndex ? 'fill-accent' : active === i ? 'fill-ink' : 'fill-ink-2'} />
				{/if}
				{#if i >= firstLabel && (i - firstLabel) % labelStep === 0}
					<text x={PAD.left + i * slot + slot / 2} y={H - 6} text-anchor={i === 0 ? 'start' : 'middle'} class="fill-slate text-[11px]">{dayLabel(d.date)}</text>
				{/if}
			{/each}

			{#if bestIndex >= 0 && active === null}
				<text
					x={PAD.left + bestIndex * slot + slot / 2}
					y={y(max) - 6}
					text-anchor={bestIndex < days.length * 0.1 ? 'start' : bestIndex > days.length * 0.9 ? 'end' : 'middle'}
					class="fill-ink text-[11px] font-bold tabular">{compactRupees(max)}</text
				>
			{/if}
		</svg>

		{#if tip}
			<div
				class="pointer-events-none absolute z-10 rounded-lg bg-paper px-3 py-2 text-xs whitespace-nowrap shadow-lg ring-1 ring-rule"
				style="left: {tip.cx}px; top: {Math.max(0, tip.top - 8)}px; transform: translate({tip.align === 'left' ? '-12px' : tip.align === 'right' ? 'calc(-100% + 12px)' : '-50%'}, -100%)"
			>
				<p class="text-sm font-extrabold tabular">{rupees(tip.day.sales_paise)}</p>
				<p class="text-slate">{longLabel(tip.day.date)}</p>
				<p class="text-slate tabular">
					{tip.day.bills ? t('reports.range.tip_bills', { bills: formatNumber(tip.day.bills), avg: rupees(Math.round(tip.day.average_bill_paise / 100) * 100) }) : t('reports.range.closed')}
				</p>
			</div>
		{/if}
	{/if}
</div>
<p class="mt-2 text-sm text-slate">{summary}</p>
