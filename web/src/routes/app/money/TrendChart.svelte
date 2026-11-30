<script lang="ts">
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { compactRupees, monthKey, monthLabel, whole, type ProfitMonth } from './money.ts';

	// Net profit month by month: one series, so no legend. Bars grow from the zero line (a loss goes below it) with
	// 4px rounded data-ends; the month being looked at is in the brand colour with its value on the cap.
	// Hover shows any month; the same numbers are listed below as text.
	let { months, selected }: { months: ProfitMonth[]; selected: string } = $props();

	let width = $state(0);
	let hovered = $state<number | null>(null);

	const H = 200;
	const PAD = { top: 22, right: 4, bottom: 24, left: 52 };

	const rows = $derived(
		months.map((m) => {
			const key = monthKey(m.year, m.month);
			return {
				key,
				short: monthLabel(key, { month: 'short' }),
				long: monthLabel(key),
				net: m.net_profit_paise,
				sales: m.net_sales_paise,
				costs: m.cost_of_goods_paise + m.operating_expenses_paise
			};
		})
	);
	const values = $derived(rows.map((r) => r.net));
	const any = $derived(rows.some((r) => r.net !== 0 || r.sales !== 0 || r.costs !== 0));

	// Round tick steps in rupees (1, 2 or 5 × a power of ten), about three gridlines, always including zero.
	const ticks = $derived.by(() => {
		const hi = Math.max(0, ...values) / 100;
		const lo = Math.min(0, ...values) / 100;
		if (hi === lo) return [0];
		const raw = (hi - lo) / 3;
		const mag = 10 ** Math.floor(Math.log10(raw));
		const r = raw / mag;
		const step = (r <= 1 ? 1 : r <= 2 ? 2 : r <= 5 ? 5 : 10) * mag;
		const out: number[] = [];
		for (let v = Math.floor(lo / step) * step; v < hi + step - 1e-9; v += step) out.push(Math.round(v * 100));
		return out;
	});
	const top = $derived(ticks[ticks.length - 1] || 1);
	const bottom = $derived(ticks[0] < 0 ? ticks[0] : 0);

	const plotW = $derived(Math.max(0, width - PAD.left - PAD.right));
	const plotH = H - PAD.top - PAD.bottom;
	const slot = $derived(rows.length ? plotW / rows.length : 0);
	const barW = $derived(Math.max(4, Math.min(40, slot * 0.55)));
	const y = (v: number) => PAD.top + ((top - v) / (top - bottom || 1)) * plotH;
	const xOf = (i: number) => PAD.left + i * slot + (slot - barW) / 2;
	const selectedIndex = $derived(rows.findIndex((r) => r.key === selected));

	/** Column with a 4px rounded data-end and a square foot on the zero line (a loss hangs below it). */
	function bar(x: number, v: number, w: number): string {
		const y0 = y(0);
		const y1 = y(v);
		const h = Math.abs(y1 - y0);
		if (h < 0.5) return '';
		const r = Math.min(4, w / 2, h);
		const d = v >= 0 ? 1 : -1;
		return `M${x},${y0} V${y1 + d * r} Q${x},${y1} ${x + r},${y1} H${x + w - r} Q${x + w},${y1} ${x + w},${y1 + d * r} V${y0} Z`;
	}

	const best = $derived(rows.reduce<(typeof rows)[number] | null>((b, r) => (r.net > 0 && (!b || r.net > b.net) ? r : b), null));
	const summary = $derived(best ? t('money.trend.best', { month: best.long, amount: rupees(whole(best.net)) }) : t('money.trend.no_profit'));
	const tip = $derived.by(() => {
		if (hovered === null) return null;
		const row = rows[hovered];
		if (!row) return null;
		const cx = PAD.left + hovered * slot + slot / 2;
		const align = cx < 80 ? 'left' : cx > width - 80 ? 'right' : 'center';
		return { cx, top: Math.min(y(row.net), y(0)), align, row };
	});
</script>

{#if any}
	<div class="relative" bind:clientWidth={width}>
		{#if width > 0}
			<svg {width} height={H} viewBox="0 0 {width} {H}" role="img" aria-label={`${t('money.trend.title')}. ${summary}`} class="block overflow-visible">
				{#each ticks as tick (tick)}
					<line x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} class={tick === 0 ? 'stroke-ink-2' : 'stroke-rule'} stroke-width="1" shape-rendering="crispEdges" />
					<text x={PAD.left - 8} y={y(tick)} dy="0.32em" text-anchor="end" class="fill-slate text-[11px] tabular">{compactRupees(tick)}</text>
				{/each}

				{#each rows as row, i (row.key)}
					{@const d = bar(xOf(i), row.net, barW)}
					{#if d}
						<path {d} class={i === selectedIndex ? 'fill-accent' : hovered === i ? 'fill-ink' : 'fill-ink-2'} />
					{/if}
					<text x={PAD.left + i * slot + slot / 2} y={H - 6} text-anchor="middle" class="text-[11px] {i === selectedIndex ? 'fill-ink font-bold' : 'fill-slate'}">{row.short}</text>
					<!-- the whole column is the hover target, bigger than the bar -->
					<rect
						x={PAD.left + i * slot}
						y={PAD.top}
						width={slot}
						height={plotH}
						fill="transparent"
						role="presentation"
						onpointerenter={() => (hovered = i)}
						onpointerleave={() => (hovered = null)}
					/>
				{/each}

				{#if selectedIndex >= 0 && hovered === null && rows[selectedIndex].net !== 0}
					{@const row = rows[selectedIndex]}
					<text
						x={selectedIndex === rows.length - 1 ? PAD.left + (selectedIndex + 1) * slot - 2 : PAD.left + selectedIndex * slot + slot / 2}
						y={row.net >= 0 ? y(row.net) - 6 : y(row.net) + 14}
						text-anchor={selectedIndex === rows.length - 1 ? 'end' : 'middle'}
						class="fill-ink text-[11px] font-bold tabular">{compactRupees(row.net)}</text
					>
				{/if}
			</svg>

			{#if tip}
				<div
					class="pointer-events-none absolute z-10 rounded-lg bg-paper px-3 py-2 text-xs whitespace-nowrap shadow-lg ring-1 ring-rule"
					style="left: {tip.cx}px; top: {Math.max(0, tip.top - 8)}px; transform: translate({tip.align === 'left' ? '-12px' : tip.align === 'right' ? 'calc(-100% + 12px)' : '-50%'}, -100%)"
				>
					<p class="font-bold">{tip.row.long}</p>
					<p class="text-sm font-extrabold tabular {tip.row.net < 0 ? 'text-danger' : ''}">{t(tip.row.net < 0 ? 'money.trend.loss' : 'money.trend.profit', { amount: rupees(whole(Math.abs(tip.row.net))) })}</p>
					<p class="text-slate tabular">{t('money.trend.sales', { amount: rupees(whole(tip.row.sales)) })}</p>
					<p class="text-slate tabular">{t('money.trend.costs', { amount: rupees(whole(tip.row.costs)) })}</p>
				</div>
			{/if}
		{/if}
	</div>
	<p class="mt-2 text-sm text-slate">{summary}</p>
	<details class="mt-2 text-sm">
		<summary class="flex min-h-10 cursor-pointer items-center font-semibold text-ink-2">{t('money.show_numbers')}</summary>
		<table class="mt-2 w-full">
			<thead class="text-left text-slate">
				<tr>
					<th scope="col" class="py-1 font-semibold">{t('money.month')}</th>
					<th scope="col" class="py-1 text-right font-semibold">{t('money.trend.col_sales')}</th>
					<th scope="col" class="py-1 text-right font-semibold">{t('money.trend.col_costs')}</th>
					<th scope="col" class="py-1 text-right font-semibold">{t('money.trend.col_profit')}</th>
				</tr>
			</thead>
			<tbody class="divide-y divide-rule border-t border-rule">
				{#each rows as row (row.key)}
					<tr>
						<th scope="row" class="py-1.5 text-left font-normal text-slate">{row.short}</th>
						<td class="py-1.5 pl-2 text-right tabular">{rupees(whole(row.sales))}</td>
						<td class="py-1.5 pl-2 text-right tabular">{rupees(whole(row.costs))}</td>
						<td class="py-1.5 pl-2 text-right font-semibold tabular {row.net < 0 ? 'text-danger' : ''}">{rupees(whole(row.net))}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</details>
{:else}
	<p class="text-sm text-slate">{t('money.trend.empty')}</p>
{/if}
