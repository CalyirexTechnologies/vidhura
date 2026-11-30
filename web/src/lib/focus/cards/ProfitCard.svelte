<script lang="ts">
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { inr, inrShort, list, num, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// "How much profit?": the month's net profit and how sales turn into it (a waterfall: sales, minus the cost of
	// what was sold, gross profit, minus running costs, net profit), with the trend when there are several months.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const months = $derived(list(data.months));
	const m = $derived(months[months.length - 1] ?? {});
	const monthName = (row: Data, style: 'long' | 'short' = 'long') => {
		const y = num(row.year);
		const mo = num(row.month);
		return y && mo ? new Intl.DateTimeFormat(i18n.locale, { month: style }).format(new Date(y, mo - 1, 15)) : '';
	};
	const sales = $derived(num(m.net_sales_rupees) ?? num(m.sales_rupees) ?? 0);
	const cogs = $derived(num(m.cost_of_goods_rupees) ?? 0);
	const gross = $derived(num(m.gross_profit_rupees) ?? sales - cogs);
	const opex = $derived(num(m.operating_expenses_rupees) ?? 0);
	const net = $derived(num(m.net_profit_rupees) ?? gross - opex);
	const margin = $derived(num(m.net_margin_pct));
	const breakEven = $derived(num(m.break_even_sales_rupees));

	type Step = { key: string; label: string; from: number; to: number; total: boolean };
	const steps = $derived<Step[]>([
		{ key: 'sales', label: t('focus.profit.sales'), from: 0, to: sales, total: true },
		{ key: 'cogs', label: t('focus.profit.cogs'), from: sales, to: sales - cogs, total: false },
		{ key: 'gross', label: t('focus.profit.gross'), from: 0, to: gross, total: true },
		{ key: 'opex', label: t('focus.profit.expenses'), from: gross, to: gross - opex, total: false },
		{ key: 'net', label: t('focus.profit.net'), from: 0, to: net, total: true }
	]);

	// Geometry: one axis from the lowest point (0, or a loss) to sales.
	// In real pixels: the chart is drawn at its own width, so its labels are one size on a phone and a big screen.
	let chartW = $state(0);
	const W = $derived(chartW || 340);
	const TOP = 20;
	const BASE = 128;
	const H = 172;
	/** A label in one line, or two on a narrow card ("Cost of" / "goods"). */
	const lines = (label: string): string[] => {
		const words = label.split(' ');
		if (colW >= 96 || words.length < 2) return [label];
		const cut = Math.ceil(words.length / 2);
		return [words.slice(0, cut).join(' '), words.slice(cut).join(' ')];
	};
	const lo = $derived(Math.min(0, ...steps.map((s) => Math.min(s.from, s.to))));
	const hi = $derived(Math.max(1, ...steps.map((s) => Math.max(s.from, s.to))));
	const y = (v: number) => TOP + ((hi - v) / (hi - lo)) * (BASE - TOP);
	const colW = $derived(W / 5);
	const barW = $derived(Math.min(44, colW * 0.56));
	let hover = $state<number | null>(null);

	const trend = $derived(months.length > 1 ? months.map((row) => ({ label: monthName(row, 'short'), value: num(row.net_profit_rupees) ?? 0 })) : []);
	const trendMax = $derived(Math.max(1, ...trend.map((p) => Math.abs(p.value))));
</script>

<Frame title={t('focus.profit.month', { month: monthName(m) })} {onclose}>
	<p class="text-[0.8125rem] font-medium text-[var(--focus-mute)]">{t(net < 0 ? 'focus.profit.loss' : 'focus.profit.net')}</p>
	<div class="flex flex-wrap items-end gap-x-3 gap-y-1">
		<p class="focus-hero">{inr(net)}</p>
		{#if margin !== null}<p class="mb-1.5 text-sm text-[var(--focus-ink-2)]">{t('focus.profit.margin', { pct: margin })}</p>{/if}
	</div>

	<div class="mt-4" bind:clientWidth={chartW}>
	<svg viewBox="0 0 {W} {H}" width={W} height={H} class="block overflow-visible" role="img" aria-label={t('focus.profit.how')}>
		<line x1="0" x2={W} y1={y(0) + 0.5} y2={y(0) + 0.5} stroke="rgba(255,255,255,0.16)" stroke-width="1" />
		{#each steps as s, i (s.key)}
			{@const x = i * colW + (colW - barW) / 2}
			{@const top = Math.min(y(s.from), y(s.to))}
			{@const h = Math.max(2, Math.abs(y(s.from) - y(s.to)))}
			<g role="presentation" onpointerenter={() => (hover = i)} onpointerleave={() => (hover = null)} opacity={hover === null || hover === i ? 1 : 0.55} class="transition-opacity">
				<rect x={i * colW} y="0" width={colW} height={H} fill="transparent" />
				{#if i > 0}
					<!-- the connector from the last bar's level -->
					<line x1={x - (colW - barW)} x2={x} y1={y(s.from) + 0.5} y2={y(s.from) + 0.5} stroke="rgba(255,255,255,0.18)" stroke-width="1" />
				{/if}
				<rect
					{x}
					y={top}
					width={barW}
					height={h}
					rx="4"
					fill={s.total ? (s.key === 'net' ? (net < 0 ? 'var(--focus-hot)' : 'url(#focus-net)') : 'rgba(255, 176, 102, 0.9)') : 'rgba(255,255,255,0.22)'}
				>
					<title>{s.label}: {s.total ? '' : '−'}{inr(Math.abs(s.to - s.from))}</title>
				</rect>
				<text x={x + barW / 2} y={top - 5} text-anchor="middle" class="fill-white text-[12px] font-semibold tabular-nums">
					{s.total ? inrShort(s.to) : `−${inrShort(Math.abs(s.to - s.from))}`}
				</text>
				<text x={x + barW / 2} y={BASE + 16} text-anchor="middle" class="fill-[var(--focus-mute)] text-[11px]"
					>{#each lines(s.label) as line, l (l)}<tspan x={x + barW / 2} dy={l === 0 ? 0 : 13}>{line}</tspan>{/each}</text
				>
			</g>
		{/each}
		<defs>
			<linearGradient id="focus-net" x1="0" y1="0" x2="0" y2="1">
				<stop offset="0" stop-color="#ff8a4c" />
				<stop offset="1" stop-color="#e32e12" />
			</linearGradient>
		</defs>
	</svg>
	</div>
	{#if hover !== null}
		{@const s = steps[hover]}
		<p class="-mt-1 text-center text-xs text-[var(--focus-ink-2)] tabular-nums">{s.label}: {s.total ? '' : '−'}{inr(Math.abs(s.to - s.from))}</p>
	{/if}

	{#if trend.length}
		<div class="mt-4">
			<h3 class="focus-sub">{t('focus.profit.trend')}</h3>
			<div class="mt-2 flex items-end gap-2">
				{#each trend as p (p.label)}
					<div class="flex min-w-0 flex-1 flex-col items-center gap-1">
						<span class="text-[0.6875rem] text-[var(--focus-ink-2)] tabular-nums">{inrShort(p.value)}</span>
						<div class="flex h-12 w-full items-end justify-center">
							<div
								class="w-full max-w-10 rounded-t-[4px] {p.value < 0 ? 'bg-[var(--focus-hot)]' : 'bg-[var(--focus-amber)]'}"
								style="height: {Math.max(3, (Math.abs(p.value) / trendMax) * 48)}px"
								title="{p.label}: {inr(p.value)}"
							></div>
						</div>
						<span class="text-[0.6875rem] text-[var(--focus-mute)]">{p.label}</span>
					</div>
				{/each}
			</div>
		</div>
	{/if}
	{#if breakEven}<p class="mt-4 text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.profit.break_even', { amount: inr(breakEven) })}</p>{/if}
</Frame>
