<script lang="ts">
	import { rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { compactRupees } from '../reports/report.ts';
	import { hourLabel, hourRange } from './types.ts';

	// Sales by hour, today against a normal day for this weekday. Today is a dark bar; the normal day is a wider
	// light "ghost" bar behind it, so a short dark bar inside a tall ghost reads as "quieter than usual".
	// The current hour is marked "Now". Hover any hour for both numbers; the same numbers are listed below as text.
	let { today, normal, weekday }: { today: number[]; normal: number[]; weekday: string } = $props();

	let width = $state(0);
	let hovered = $state<number | null>(null);
	const now = new Date().getHours();

	/** Taller on wide cards, so the chart fills its column next to the payment and top-seller cards. */
	const H = $derived(width >= 480 ? 280 : 220);
	const PAD = { top: 30, right: 4, bottom: 24, left: 44 };

	const hasNormal = $derived(normal.some((v) => v > 0));

	// Opening hours 6–23, widened to any early or late hour with sales today or on a normal day.
	const hours = $derived.by(() => {
		const withData = Array.from({ length: 24 }, (_, h) => h).filter((h) => (today[h] ?? 0) > 0 || (normal[h] ?? 0) > 0);
		const first = Math.min(6, ...withData);
		const last = Math.max(23, ...withData);
		return Array.from({ length: last - first + 1 }, (_, i) => first + i);
	});
	const max = $derived(Math.max(0, ...today, ...normal));
	const todayMax = $derived(Math.max(0, ...today));
	const peak = $derived(todayMax > 0 ? today.indexOf(todayMax) : -1);
	const normalPeak = $derived(hasNormal ? normal.indexOf(Math.max(...normal)) : -1);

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
	const plotH = $derived(H - PAD.top - PAD.bottom);
	const base = $derived(H - PAD.bottom);
	const slot = $derived(hours.length ? plotW / hours.length : 0);
	const ghostW = $derived(Math.max(3, Math.min(24, slot - 2)));
	const barW = $derived(Math.max(2, Math.min(14, Math.round(ghostW * 0.55))));
	const y = (v: number) => PAD.top + (1 - v / top) * plotH;
	const cx = (i: number) => PAD.left + i * slot + slot / 2;
	const labelEvery = $derived(slot < 22 ? 3 : slot < 40 ? 2 : 1);

	/** Column with a 4px rounded data-end and a square foot on the baseline. */
	function bar(x: number, yTop: number, w: number): string {
		const r = Math.min(4, w / 2, base - yTop);
		return `M${x},${base} V${yTop + r} Q${x},${yTop} ${x + r},${yTop} H${x + w - r} Q${x + w},${yTop} ${x + w},${yTop + r} V${base} Z`;
	}

	const nowIndex = $derived(hours.indexOf(now));
	/** Hour labels every 1–3 hours, plus the current hour; a regular label that would crowd "now" steps aside. */
	const showLabel = (h: number) =>
		h === now ? nowIndex >= 0 : h % labelEvery === 0 && !(nowIndex >= 0 && Math.abs(h - now) < labelEvery);

	const summary = $derived(
		[
			peak >= 0
				? t('home.hour.summary', { hour: hourRange(peak, i18n.locale), amount: rupees(todayMax) })
				: t('home.hour.none'),
			normalPeak >= 0 ? t('home.hour.normal_peak', { day: weekday, hour: hourRange(normalPeak, i18n.locale) }) : ''
		]
			.filter(Boolean)
			.join(' ')
	);

	const tip = $derived.by(() => {
		if (hovered === null) return null;
		const i = hours.indexOf(hovered);
		if (i < 0) return null;
		const x = cx(i);
		const align = x < 80 ? 'left' : x > width - 80 ? 'right' : 'center';
		const v = Math.max(today[hovered] ?? 0, normal[hovered] ?? 0);
		return { x, top: y(v), align, today: today[hovered] ?? 0, normal: normal[hovered] ?? 0, label: hourRange(hovered, i18n.locale) };
	});

	const rows = $derived(hours.filter((h) => (today[h] ?? 0) > 0 || (normal[h] ?? 0) > 0));
</script>

<div class="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink-2">
	<span class="inline-flex items-center gap-1.5"><span class="inline-block size-3 rounded-sm bg-ink-2" aria-hidden="true"></span>{t('home.hour.today')}</span>
	{#if hasNormal}
		<span class="inline-flex items-center gap-1.5"
			><span class="inline-block size-3 rounded-sm bg-rule" aria-hidden="true"></span>{t('home.hour.normal', { day: weekday })}</span
		>
	{/if}
</div>

<div class="relative {max > 0 ? '' : 'hidden'}" bind:clientWidth={width}>
	{#if width > 0 && max > 0}
		<svg {width} height={H} viewBox="0 0 {width} {H}" role="img" aria-label={`${t('home.hour.title')}. ${summary}`} class="block overflow-visible">
			<!-- the current hour: a wash behind its column and a "Now" tag above it -->
			{#if nowIndex >= 0}
				<rect x={PAD.left + nowIndex * slot} y={PAD.top - 4} width={slot} height={plotH + 4} class="fill-wash" />
				<text
					x={cx(nowIndex)}
					y={PAD.top - 12}
					text-anchor={nowIndex < 1 ? 'start' : nowIndex > hours.length - 2 ? 'end' : 'middle'}
					class="fill-ink text-[11px] font-bold">{t('home.hour.now')}</text
				>
			{/if}

			<!-- hairline gridlines + round ticks -->
			{#each ticks as tick (tick)}
				<line x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} class="stroke-rule" stroke-width="1" shape-rendering="crispEdges" />
				<text x={PAD.left - 8} y={y(tick)} dy="0.32em" text-anchor="end" class="fill-slate text-[11px] tabular">{compactRupees(tick)}</text>
			{/each}

			{#each hours as h, i (h)}
				{@const v = today[h] ?? 0}
				{@const n = normal[h] ?? 0}
				{#if n > 0}
					<path d={bar(cx(i) - ghostW / 2, y(n), ghostW)} class="fill-rule" />
				{/if}
				{#if v > 0}
					<path d={bar(cx(i) - barW / 2, y(v), barW)} class={hovered === h || h === now ? 'fill-ink' : 'fill-ink-2'} />
				{/if}
				{#if showLabel(h)}
					<text x={cx(i)} y={H - 6} text-anchor="middle" class="text-[11px] {h === now ? 'fill-ink font-bold' : 'fill-slate'}"
						>{hourLabel(h, i18n.locale)}</text
					>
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

			<!-- one direct label: today's busiest hour, on its cap -->
			{#if peak >= 0 && hours.includes(peak) && hovered === null && peak !== now}
				{@const i = hours.indexOf(peak)}
				<text x={cx(i)} y={y(todayMax) - 6} text-anchor={i < 2 ? 'start' : i > hours.length - 3 ? 'end' : 'middle'} class="fill-ink text-[11px] font-bold tabular"
					>{compactRupees(todayMax)}</text
				>
			{/if}
		</svg>

		{#if tip}
			<div
				class="pointer-events-none absolute z-10 rounded-lg bg-paper px-3 py-2 text-xs whitespace-nowrap shadow-lg ring-1 ring-rule"
				style="left: {tip.x}px; top: {Math.max(0, tip.top - 8)}px; transform: translate({tip.align === 'left'
					? '-12px'
					: tip.align === 'right'
						? 'calc(-100% + 12px)'
						: '-50%'}, -100%)"
			>
				<p class="mb-1 font-semibold text-slate">{tip.label}</p>
				<p class="flex items-center gap-1.5">
					<span class="inline-block size-2.5 rounded-sm bg-ink-2" aria-hidden="true"></span>{t('home.hour.today')}
					<b class="ml-auto pl-3 tabular">{rupees(tip.today)}</b>
				</p>
				{#if hasNormal}
					<p class="flex items-center gap-1.5">
						<span class="inline-block size-2.5 rounded-sm bg-rule" aria-hidden="true"></span>{t('home.hour.normal', { day: weekday })}
						<b class="ml-auto pl-3 tabular">{rupees(tip.normal)}</b>
					</p>
				{/if}
			</div>
		{/if}
	{/if}
</div>

<p class="mt-2 text-sm text-slate">{summary}</p>
{#if rows.length}
	<details class="mt-2 text-sm">
		<summary class="cursor-pointer font-semibold text-ink-2">{t('home.show_numbers')}</summary>
		<table class="mt-2 w-full">
			<thead>
				<tr class="border-b border-rule text-left text-xs text-slate">
					<th class="py-1 font-semibold" scope="col">{t('home.hour.col_hour')}</th>
					<th class="py-1 text-right font-semibold" scope="col">{t('home.hour.today')}</th>
					{#if hasNormal}<th class="py-1 text-right font-semibold" scope="col">{t('home.hour.normal', { day: weekday })}</th>{/if}
				</tr>
			</thead>
			<tbody>
				{#each rows as h (h)}
					<tr class="border-b border-rule {h === now ? 'font-bold' : ''}">
						<th class="py-1 text-left font-normal text-slate" scope="row">{hourRange(h, i18n.locale)}{h === now ? ` · ${t('home.hour.now')}` : ''}</th>
						<td class="py-1 text-right font-semibold tabular">{(today[h] ?? 0) > 0 ? rupees(today[h]) : '—'}</td>
						{#if hasNormal}<td class="py-1 text-right tabular text-ink-2">{(normal[h] ?? 0) > 0 ? rupees(normal[h]) : '—'}</td>{/if}
					</tr>
				{/each}
			</tbody>
		</table>
	</details>
{/if}
