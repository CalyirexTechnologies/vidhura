<script lang="ts">
	import { rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { compactRupees } from './report.ts';

	// Sales by hour: one series, so no legend. Bars grow from one baseline, 4px rounded tops, the busiest hour in
	// the brand colour with its value on the cap. Hover shows any hour; the same numbers are listed below as text.
	let { values }: { values: number[] } = $props();

	let width = $state(0);
	let hovered = $state<number | null>(null);

	const H = 200;
	const PAD = { top: 22, right: 4, bottom: 24, left: 48 };

	// Opening hours 6–23, widened to any early or late hour that had sales.
	const hours = $derived.by(() => {
		const withSales = values.flatMap((v, h) => (v > 0 ? [h] : []));
		const first = Math.min(6, ...withSales);
		const last = Math.max(23, ...withSales);
		return Array.from({ length: last - first + 1 }, (_, i) => first + i);
	});
	const max = $derived(Math.max(0, ...values));
	const peak = $derived(max > 0 ? values.indexOf(max) : -1);

	// Round tick steps in rupees (1, 2 or 5 × a power of ten), about three gridlines.
	const ticks = $derived.by(() => {
		const rupeesMax = max / 100;
		if (rupeesMax <= 0) return [0];
		const raw = rupeesMax / 3;
		const mag = 10 ** Math.floor(Math.log10(raw));
		const r = raw / mag;
		const step = (r <= 1 ? 1 : r <= 2 ? 2 : r <= 5 ? 5 : 10) * mag;
		const out: number[] = [];
		for (let v = 0; v < rupeesMax + step; v += step) out.push(Math.round(v * 100));
		return out;
	});
	const top = $derived(ticks[ticks.length - 1] || 1);

	const plotW = $derived(Math.max(0, width - PAD.left - PAD.right));
	const plotH = H - PAD.top - PAD.bottom;
	const base = H - PAD.bottom;
	const slot = $derived(hours.length ? plotW / hours.length : 0);
	const barW = $derived(Math.max(2, Math.min(24, slot - 4)));
	const y = (v: number) => PAD.top + (1 - v / top) * plotH;
	const xOf = (i: number) => PAD.left + i * slot + (slot - barW) / 2;
	const labelEvery = $derived(slot < 22 ? 3 : slot < 40 ? 2 : 1);

	/** Column with a 4px rounded data-end and a square foot on the baseline. */
	function bar(x: number, yTop: number, w: number): string {
		const r = Math.min(4, w / 2, base - yTop);
		return `M${x},${base} V${yTop + r} Q${x},${yTop} ${x + r},${yTop} H${x + w - r} Q${x + w},${yTop} ${x + w},${yTop + r} V${base} Z`;
	}

	const hourLabel = (h: number) => new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric' }).format(new Date(2000, 0, 1, h));
	const hourRange = (h: number) => `${hourLabel(h)} – ${hourLabel((h + 1) % 24)}`;

	const summary = $derived(
		peak >= 0 ? t('reports.day.chart_summary', { hour: hourRange(peak), amount: rupees(max) }) : t('reports.day.no_sales_hours')
	);
	const tip = $derived.by(() => {
		if (hovered === null) return null;
		const i = hours.indexOf(hovered);
		if (i < 0) return null;
		const cx = PAD.left + i * slot + slot / 2;
		const align = cx < 70 ? 'left' : cx > width - 70 ? 'right' : 'center';
		return { cx, top: y(values[hovered] ?? 0), align, value: values[hovered] ?? 0, label: hourRange(hovered) };
	});
</script>

<div class="relative {max > 0 ? '' : 'hidden'}" bind:clientWidth={width}>
	{#if width > 0 && max > 0}
		<svg {width} height={H} viewBox="0 0 {width} {H}" role="img" aria-label={`${t('reports.day.by_hour')}. ${summary}`} class="block overflow-visible">
			<!-- hairline gridlines + round ticks -->
			{#each ticks as tick (tick)}
				<line x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} class="stroke-rule" stroke-width="1" shape-rendering="crispEdges" />
				<text x={PAD.left - 8} y={y(tick)} dy="0.32em" text-anchor="end" class="fill-slate text-[11px] tabular">{compactRupees(tick)}</text>
			{/each}

			{#each hours as h, i (h)}
				{@const v = values[h] ?? 0}
				{#if v > 0}
					<path d={bar(xOf(i), y(v), barW)} class={h === peak ? 'fill-accent' : hovered === h ? 'fill-ink' : 'fill-ink-2'} />
				{/if}
				{#if h % labelEvery === 0}
					<text x={PAD.left + i * slot + slot / 2} y={H - 6} text-anchor="middle" class="fill-slate text-[11px]">{hourLabel(h)}</text>
				{/if}
				<!-- the whole column is the hover target, bigger than the bar -->
				<rect
					x={PAD.left + i * slot}
					y={PAD.top}
					width={slot}
					height={plotH}
					fill="transparent"
					role="presentation"
					onpointerenter={() => (hovered = h)}
					onpointerleave={() => (hovered = null)}
				/>
			{/each}

			{#if peak >= 0 && hours.includes(peak) && hovered === null}
				{@const i = hours.indexOf(peak)}
				<text x={PAD.left + i * slot + slot / 2} y={y(max) - 6} text-anchor={i < 2 ? 'start' : i > hours.length - 3 ? 'end' : 'middle'} class="fill-ink text-[11px] font-bold tabular">{compactRupees(max)}</text>
			{/if}
		</svg>

		{#if tip}
			<div
				class="pointer-events-none absolute z-10 rounded-lg bg-paper px-3 py-2 text-xs whitespace-nowrap shadow-lg ring-1 ring-rule"
				style="left: {tip.cx}px; top: {Math.max(0, tip.top - 8)}px; transform: translate({tip.align === 'left' ? '-12px' : tip.align === 'right' ? 'calc(-100% + 12px)' : '-50%'}, -100%)"
			>
				<p class="text-sm font-extrabold tabular">{rupees(tip.value)}</p>
				<p class="text-slate">{tip.label}</p>
			</div>
		{/if}
	{/if}
</div>
<p class="mt-2 text-sm text-slate">{summary}</p>
{#if peak >= 0}
	<details class="mt-2 text-sm">
		<summary class="cursor-pointer font-semibold text-ink-2">{t('reports.show_numbers')}</summary>
		<ul class="mt-2 grid gap-x-6 gap-y-1 sm:grid-cols-2">
			{#each hours.filter((h) => (values[h] ?? 0) > 0) as h (h)}
				<li class="flex justify-between gap-3 border-b border-rule py-1">
					<span class="text-slate">{hourRange(h)}</span>
					<span class="font-semibold tabular">{rupees(values[h])}</span>
				</li>
			{/each}
		</ul>
	</details>
{/if}
