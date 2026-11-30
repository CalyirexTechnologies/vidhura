<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { inr, inrShort, list, num, obj, str, tn, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// "Show me today's sales": the day's total, bills and guests, how it compares with last week, sales by hour,
	// the top sellers and how people paid.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const sales = $derived(num(data.sales_rupees) ?? 0);
	const bills = $derived(num(data.bills) ?? 0);
	const avg = $derived(num(data.average_bill_rupees));
	const guests = $derived(num(data.guests));
	const day = $derived(str(data.date));
	const isToday = $derived(!day || day === new Date().toLocaleDateString('en-CA'));
	const dayName = $derived(
		new Intl.DateTimeFormat(i18n.locale, { weekday: 'long' }).format(day ? new Date(`${day}T12:00:00`) : new Date())
	);
	const title = $derived(
		isToday ? t('focus.v.sales_summary') : t('focus.v.sales_on', { date: new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short' }).format(new Date(`${day}T12:00:00`)) })
	);

	// Compared with the same time last week (a fair comparison mid-day), else the whole day last week.
	const lastWeek = $derived(num(obj(isToday ? data.same_time_last_week : data.same_day_last_week).sales_rupees) ?? num(obj(data.same_day_last_week).sales_rupees));
	const change = $derived(lastWeek ? Math.round(((sales - lastWeek) / lastWeek) * 100) : null);
	const normal = $derived(num(data.normal_day_sales_rupees));

	// By hour (the tool gives paise per hour, 0-23): from the first to the last hour with sales, at least 8 hours.
	const hours = $derived.by(() => {
		// The tool sends rupees (by_hour_rupees); older replies sent paise (by_hour).
		const raw = Array.isArray(data.by_hour_rupees)
			? (data.by_hour_rupees as unknown[]).map((v) => num(v) ?? 0)
			: Array.isArray(data.by_hour)
				? (data.by_hour as unknown[]).map((v) => (num(v) ?? 0) / 100)
				: [];
		if (!raw.some((v) => v > 0)) return [];
		let first = raw.findIndex((v) => v > 0);
		let last = raw.length - 1 - [...raw].reverse().findIndex((v) => v > 0);
		const now = new Date().getHours();
		if (isToday) last = Math.max(last, Math.min(23, now));
		while (last - first < 7) {
			if (first > 6) first--;
			else last++;
		}
		return raw.slice(first, last + 1).map((value, i) => ({ hour: first + i, value }));
	});
	const peak = $derived(hours.reduce((m, h) => (h.value > m.value ? h : m), { hour: -1, value: 0 }));
	const top = $derived(list(data.top_items).slice(0, 3));
	const topMax = $derived(Math.max(1, ...top.map((i) => num(i.revenue_rupees) ?? 0)));
	const methods = $derived(
		(data.by_method_rupees
			? Object.entries(obj(data.by_method_rupees)).map(([key, v]) => ({ key, value: num(v) ?? 0 }))
			: Object.entries(obj(data.by_method)).map(([key, v]) => ({ key, value: (num(v) ?? 0) / 100 }))
		)
			.filter((m) => m.value > 0)
			.sort((a, b) => b.value - a.value)
	);
	const methodTotal = $derived(methods.reduce((s, m) => s + m.value, 0) || 1);

	const hourLabel = (h: number) => new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric' }).format(new Date(2026, 0, 1, h));
	const payLabel = (key: string) => (['cash', 'upi', 'card', 'udhaar'].includes(key) ? t(`focus.pay.${key}`) : t('focus.pay.other'));

	// Chart geometry, in real pixels (the chart is drawn at its own width, so labels stay one size everywhere).
	let chartW = $state(0);
	const W = $derived(chartW || 320);
	const H = 104;
	const BASE = 84;
	let hover = $state<number | null>(null);
	const gap = $derived(W < 360 ? 2 : 4);
	const barW = $derived(hours.length ? Math.max(3, (W - (hours.length - 1) * gap) / hours.length) : 0);
	const step = $derived(barW + gap);
	const maxVal = $derived(Math.max(1, ...hours.map((h) => h.value)));
	const barH = (v: number) => (v <= 0 ? 0 : Math.max(3, (v / maxVal) * (BASE - 8)));
	/** A bar with 4px rounded ends at the top, square on the baseline. */
	function bar(x: number, h: number, w: number): string {
		const r = Math.min(4, w / 2, h);
		const y = BASE - h;
		return `M${x},${BASE} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${BASE} Z`;
	}
	const tip = $derived(hover !== null ? hours[hover] : null);
</script>

<Frame {title} {onclose}>
	<div class="flex flex-wrap items-end gap-x-4 gap-y-1">
		<p class="focus-hero">{inr(sales)}</p>
		{#if change !== null}
			<p class="mb-1.5 inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[0.8125rem] font-semibold ring-1 ring-white/10 ring-inset {change < 0 ? 'bg-[var(--focus-hot-soft)] text-[var(--focus-hot)]' : 'bg-white/[0.07] text-white'}">
				<span aria-hidden="true">{change > 0 ? '↑' : change < 0 ? '↓' : '→'}</span>
				{change === 0
					? t('focus.sales.vs_week_same', { day: dayName })
					: t(change > 0 ? 'focus.sales.vs_week_up' : 'focus.sales.vs_week_down', { pct: Math.abs(change), day: dayName })}
			</p>
		{/if}
	</div>
	<p class="mt-1.5 text-sm text-[var(--focus-ink-2)]">
		{[tn('focus.sales.bills', bills), avg !== null ? t('focus.sales.avg', { amount: inr(avg) }) : '', guests ? tn('focus.sales.guests', guests) : '']
			.filter(Boolean)
			.join(' · ')}
	</p>
	{#if normal}<p class="mt-0.5 text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.sales.normal', { amount: inr(normal) })}</p>{/if}

	{#if hours.length}
		<div class="mt-5">
			<div class="flex items-baseline justify-between">
				<h3 class="focus-sub">{t('focus.sales.by_hour')}</h3>
				<p class="text-xs text-[var(--focus-mute)] tabular-nums" aria-live="polite">
					{#if tip}{hourLabel(tip.hour)} · {inr(tip.value)}{:else if peak.value}{t('focus.sales.peak', { hour: hourLabel(peak.hour), amount: inrShort(peak.value) })}{/if}
				</p>
			</div>
			<div class="mt-2" bind:clientWidth={chartW}>
			<svg viewBox="0 0 {W} {H}" width={W} height={H} class="block overflow-visible" role="img" aria-label={t('focus.sales.by_hour')}>
				<defs>
					<linearGradient id="focus-bar" x1="0" y1="0" x2="0" y2="1">
						<stop offset="0" stop-color="#ffb066" />
						<stop offset="1" stop-color="#ff6a3d" />
					</linearGradient>
				</defs>
				<line x1="0" x2={W} y1={BASE + 0.5} y2={BASE + 0.5} stroke="rgba(255,255,255,0.14)" stroke-width="1" />
				{#each hours as h, i (h.hour)}
					{@const x = i * step}
					{@const bh = barH(h.value)}
					<g role="presentation" onpointerenter={() => (hover = i)} onpointerleave={() => (hover = null)}>
						<rect {x} y="0" width={step} height={H} fill="transparent" />
						{#if bh > 0}
							<path d={bar(x, bh, barW)} fill="url(#focus-bar)" opacity={hover === null || hover === i ? 1 : 0.45} class="transition-opacity">
								<title>{hourLabel(h.hour)}: {inr(h.value)}</title>
							</path>
						{:else}
							<rect {x} y={BASE - 1.5} width={barW} height="1.5" rx="0.75" fill="rgba(255,255,255,0.16)" />
						{/if}
						{#if i % 3 === 0}
							<text x={x + barW / 2} y={H - 2} text-anchor="middle" class="fill-[var(--focus-mute)] text-[11px]">{hourLabel(h.hour)}</text>
						{/if}
					</g>
				{/each}
			</svg>
			</div>
		</div>
	{:else}
		<p class="mt-4 text-sm text-[var(--focus-mute)]">{t('focus.sales.none')}</p>
	{/if}

	{#if top.length || methods.length}
		<div class="mt-5 grid gap-5 sm:grid-cols-2">
			{#if top.length}
				<div>
					<h3 class="focus-sub">{t('focus.sales.top')}</h3>
					<ul class="mt-2 space-y-2">
						{#each top as item (str(item.name))}
							<li>
								<div class="flex items-baseline justify-between gap-2 text-sm">
									<span class="truncate text-white">{str(item.name)}</span>
									<span class="shrink-0 text-[var(--focus-ink-2)] tabular-nums">{inr(num(item.revenue_rupees))}</span>
								</div>
								<div class="mt-1 h-1 rounded-full bg-white/[0.07]">
									<div class="h-1 rounded-full bg-[var(--focus-amber)]" style="width: {Math.max(4, ((num(item.revenue_rupees) ?? 0) / topMax) * 100)}%"></div>
								</div>
							</li>
						{/each}
					</ul>
				</div>
			{/if}
			{#if methods.length}
				<div>
					<h3 class="focus-sub">{t('focus.sales.pay')}</h3>
					<ul class="mt-2 space-y-2">
						{#each methods.slice(0, 4) as m (m.key)}
							<li>
								<div class="flex items-baseline justify-between gap-2 text-sm">
									<span class="text-white">{payLabel(m.key)}</span>
									<span class="text-[var(--focus-ink-2)] tabular-nums">{inr(m.value)} <span class="text-[var(--focus-mute)]">· {Math.round((m.value / methodTotal) * 100)}%</span></span>
								</div>
								<div class="mt-1 h-1 rounded-full bg-white/[0.07]">
									<div class="h-1 rounded-full bg-[var(--focus-amber)]" style="width: {Math.max(4, (m.value / methodTotal) * 100)}%"></div>
								</div>
							</li>
						{/each}
					</ul>
				</div>
			{/if}
		</div>
	{/if}
</Frame>
