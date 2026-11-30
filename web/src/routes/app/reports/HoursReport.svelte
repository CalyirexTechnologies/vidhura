<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import { compactRupees, fetchReport, hourLabel, hourRange, weekdayName, type HourCell, type HoursReport } from './report.ts';

	let { location }: { location: string } = $props();

	const WEEKS = [4, 8, 12];
	let weeks = $state(4);
	let report = $state<HoursReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(days: number, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<HoursReport>('hours', { days, location: loc });
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		load(weeks * 7, location);
	});

	/** Averages read better in whole rupees. */
	const whole = (paise: number) => Math.round(paise / 100) * 100;
	const DAYS = [0, 1, 2, 3, 4, 5, 6];

	const grid = $derived.by(() => {
		const map = new Map<number, HourCell>();
		for (const c of report?.cells ?? []) map.set(c.weekday * 24 + c.hour, c);
		return map;
	});
	const cell = (w: number, h: number): HourCell => grid.get(w * 24 + h) ?? { weekday: w, hour: h, bills: 0, sales_paise: 0 };

	// Only the hours that ever had a sale, kept continuous so quiet gaps in the day still show.
	const hours = $derived.by(() => {
		const busy = (report?.cells ?? []).filter((c) => c.bills > 0 || c.sales_paise > 0).map((c) => c.hour);
		if (!busy.length) return [] as number[];
		const first = Math.min(...busy);
		const last = Math.max(...busy);
		return Array.from({ length: last - first + 1 }, (_, i) => first + i);
	});
	const max = $derived(Math.max(0, ...(report?.cells ?? []).map((c) => c.sales_paise)));

	// Sequential colour: one hue (the brand red) from near the surface to full strength, in five even steps of the
	// busiest hour. Hours with no sales stay a neutral grey, so "nothing" never reads as "a little".
	const STEPS = [22, 40, 58, 78, 100];
	const step = (paise: number) => (paise > 0 && max > 0 ? Math.min(5, Math.max(1, Math.ceil((paise / max) * 5))) : 0);
	const fill = (s: number) => (s ? `color-mix(in oklab, var(--color-accent) ${STEPS[s - 1]}%, var(--color-paper))` : 'var(--color-wash)');
	const bounds = $derived([1, 2, 3, 4, 5].map((s) => ({ s, from: Math.round(((s - 1) / 5) * max), to: Math.round((s / 5) * max) })));

	const when = (c: HourCell) => t('reports.hours.when', { weekday: weekdayName(c.weekday), hour: hourRange(c.hour) });
	const list = (parts: string[]) => {
		try {
			return new Intl.ListFormat(i18n.locale, { type: 'conjunction' }).format(parts);
		} catch {
			return parts.join(', ');
		}
	};
	const cellText = (c: HourCell) =>
		c.sales_paise > 0
			? t('reports.hours.cell', { amount: rupees(whole(c.sales_paise)), bills: formatNumber(c.bills, 1) })
			: t('reports.hours.no_sales_cell');

	// Hover or tap a square, or tab into the map (an ARIA grid) and move with the arrow keys.
	let wrap = $state<HTMLDivElement>();
	let width = $state(0);
	let active = $state<{ w: number; h: number } | null>(null);
	let tip = $state<{ x: number; y: number; align: 'left' | 'center' | 'right' } | null>(null);

	function place(target: Element | null) {
		if (!wrap || !target) return (tip = null);
		const outer = wrap.getBoundingClientRect();
		const box = target.getBoundingClientRect();
		const x = box.left - outer.left + box.width / 2;
		tip = { x, y: box.top - outer.top, align: x < 90 ? 'left' : x > outer.width - 90 ? 'right' : 'center' };
	}

	function show(w: number, h: number, target: EventTarget | null) {
		active = { w, h };
		place(target as Element | null);
	}

	function clear() {
		active = null;
		tip = null;
	}

	// One tab stop for the whole map: the square last looked at, else the busiest one.
	const tabStop = $derived.by(() => {
		if (active) return active;
		const top = report?.busiest[0];
		if (top && hours.includes(top.hour)) return { w: top.weekday, h: top.hour };
		return hours.length ? { w: 0, h: hours[0] } : null;
	});

	function onkeydown(event: KeyboardEvent) {
		if (!hours.length || !tabStop) return;
		const first = hours[0];
		const last = hours[hours.length - 1];
		const moves: Record<string, (c: { w: number; h: number }) => { w: number; h: number }> = {
			ArrowLeft: (c) => ({ w: c.w, h: Math.max(first, c.h - 1) }),
			ArrowRight: (c) => ({ w: c.w, h: Math.min(last, c.h + 1) }),
			ArrowUp: (c) => ({ w: Math.max(0, c.w - 1), h: c.h }),
			ArrowDown: (c) => ({ w: Math.min(6, c.w + 1), h: c.h }),
			Home: (c) => ({ w: c.w, h: first }),
			End: (c) => ({ w: c.w, h: last })
		};
		const move = moves[event.key];
		if (!move) return;
		event.preventDefault();
		const next = move(active ?? tabStop);
		const el = wrap?.querySelector<HTMLElement>(`[data-cell="${next.w}-${next.h}"]`);
		el?.focus(); // its focus handler shows the tooltip
		el?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	}

	// Hour labels on every column when there is room, else every second or third.
	const colW = $derived(hours.length ? (width - 48) / hours.length : 0);
	const labelEvery = $derived(colW >= 40 ? 1 : colW >= 22 ? 2 : 3);
	const activeCell = $derived(active ? cell(active.w, active.h) : null);
</script>

<div class="mb-5 flex flex-wrap items-center gap-2" role="group" aria-label={t('reports.range.period')}>
	{#each WEEKS as w (w)}
		<button
			type="button"
			aria-pressed={weeks === w}
			onclick={() => (weeks = w)}
			class="min-h-10 rounded-full px-3.5 py-1.5 text-sm font-bold ring-1 {weeks === w ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
		>{t('reports.hours.last_weeks', { weeks: w })}</button>
	{/each}
</div>

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		{#if !hours.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('reports.hours.empty', { weeks })}</p>
		{:else}
			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
				<ul class="flex flex-col gap-3">
					{#if report.busiest.length}
						{@const top = report.busiest[0]}
						<li class="flex gap-3">
							<span class="mt-1.5 size-2.5 shrink-0 rounded-full bg-accent" aria-hidden="true"></span>
							<p>
								<b>{t('reports.hours.busiest', { when: when(top), amount: rupees(whole(top.sales_paise)) })}</b>
								{#if report.busiest.length > 1}
									<span class="text-slate">{t('reports.hours.then', { list: list(report.busiest.slice(1).map(when)) })}</span>
								{/if}
								<span class="block text-sm text-slate">{t('reports.hours.busiest_tip')}</span>
							</p>
						</li>
					{/if}
					{#if report.quietest_open.length}
						<li class="flex gap-3">
							<span class="mt-1.5 size-2.5 shrink-0 rounded-full bg-rule-2" aria-hidden="true"></span>
							<p>
								<b>{t('reports.hours.quiet', { list: list(report.quietest_open.map(when)) })}</b>
								<span class="block text-sm text-slate">{t('reports.hours.quiet_tip')}</span>
							</p>
						</li>
					{/if}
				</ul>
			</section>

			<section class="min-w-0 rounded-2xl bg-paper p-5 ring-1 ring-rule">
				<h2 class="text-lg font-extrabold">{t('reports.hours.title')}</h2>
				<p class="mb-4 text-sm text-slate">{t('reports.hours.intro', { weeks })}</p>

				<div class="relative" bind:this={wrap} bind:clientWidth={width}>
					<!-- The map scrolls inside its own box on narrow phones; the page never does. -->
					<div class="overflow-x-auto pb-1" onscroll={clear}>
						<div
							class="grid gap-0.5 p-1"
							style="grid-template-columns: 2.75rem repeat({hours.length}, minmax(1.25rem, 1fr)); min-width: calc(2.75rem + {hours.length} * 1.375rem)"
							role="grid"
							tabindex="-1"
							aria-label={t('reports.hours.map_label')}
							{onkeydown}
						>
							<div role="row" class="contents">
								<span role="columnheader"><span class="sr-only">{t('reports.hours.day')}</span></span>
								{#each hours as h, i (h)}
									<span role="columnheader" class="relative h-5 text-[11px] text-slate" aria-label={hourRange(h)}>
										{#if i % labelEvery === 0}<span class="absolute left-0 whitespace-nowrap" aria-hidden="true">{hourLabel(h)}</span>{/if}
									</span>
								{/each}
							</div>
							{#each DAYS as w (w)}
								<div role="row" class="contents">
									<span role="rowheader" class="flex items-center pr-1 text-xs font-semibold text-ink-2">{weekdayName(w, 'short')}</span>
									{#each hours as h (h)}
										{@const c = cell(w, h)}
										{@const on = active?.w === w && active?.h === h}
										<span
											role="gridcell"
											data-cell="{w}-{h}"
											tabindex={tabStop?.w === w && tabStop?.h === h ? 0 : -1}
											aria-label="{when(c)}: {cellText(c)}"
											class="h-8 rounded-[3px] outline-none {on ? 'ring-2 ring-ink ring-offset-1 ring-offset-paper' : ''}"
											style="background: {fill(step(c.sales_paise))}"
											onpointerenter={(e) => e.pointerType === 'mouse' && show(w, h, e.currentTarget)}
											onpointerleave={(e) => e.pointerType === 'mouse' && clear()}
											onfocus={(e) => show(w, h, e.currentTarget)}
											onblur={clear}
										></span>
									{/each}
								</div>
							{/each}
						</div>
					</div>

					{#if tip && active && activeCell}
						<div
							class="pointer-events-none absolute z-10 rounded-lg bg-paper px-3 py-2 text-xs whitespace-nowrap shadow-lg ring-1 ring-rule"
							style="left: {tip.x}px; top: {Math.max(0, tip.y - 6)}px; transform: translate({tip.align === 'left' ? '-12px' : tip.align === 'right' ? 'calc(-100% + 12px)' : '-50%'}, -100%)"
						>
							<p class="text-sm font-extrabold tabular">
								{activeCell.sales_paise > 0 ? t('reports.hours.tip_amount', { amount: rupees(whole(activeCell.sales_paise)) }) : t('reports.hours.no_sales_cell')}
							</p>
							{#if activeCell.sales_paise > 0}
								<p class="text-slate tabular">{t('reports.hours.tip_bills', { bills: formatNumber(activeCell.bills, 1) })}</p>
							{/if}
							<p class="text-slate">{when(activeCell)}</p>
						</div>
					{/if}
				</div>

				<!-- legend: what each shade means -->
				<div class="mt-4 flex flex-wrap items-center gap-x-5 gap-y-3 text-xs text-slate">
					<span class="flex items-center gap-1.5">
						<span class="size-4 rounded-[3px]" style="background: {fill(0)}" aria-hidden="true"></span>
						{t('reports.hours.legend_none')}
					</span>
					<span class="flex items-center gap-2">
						<span>{t('reports.hours.legend_less')}</span>
						<span class="flex gap-0.5">
							{#each bounds as b (b.s)}
								<span class="h-4 w-7 rounded-[3px]" style="background: {fill(b.s)}" title="{compactRupees(b.from)} – {compactRupees(b.to)}"></span>
							{/each}
						</span>
						<span>{t('reports.hours.legend_more', { amount: compactRupees(max) })}</span>
					</span>
				</div>

				<details class="mt-3 text-sm">
					<summary class="cursor-pointer py-1 font-semibold text-ink-2">{t('reports.show_numbers')}</summary>
					<p class="mt-1 text-slate">{t('reports.hours.table_intro')}</p>
					<div class="mt-2 max-h-96 overflow-auto rounded-lg ring-1 ring-rule">
						<table class="w-full text-sm">
							<thead class="sticky top-0 bg-paper text-slate shadow-[0_1px_0_var(--color-rule)]">
								<tr>
									<th scope="col" class="px-2 py-2 text-left font-semibold">{t('reports.hours.hour')}</th>
									{#each DAYS as w (w)}<th scope="col" class="px-2 py-2 text-right font-semibold">{weekdayName(w, 'short')}</th>{/each}
								</tr>
							</thead>
							<tbody class="divide-y divide-rule">
								{#each hours as h (h)}
									<tr>
										<th scope="row" class="px-2 py-1.5 text-left font-semibold whitespace-nowrap">{hourRange(h)}</th>
										{#each DAYS as w (w)}
											{@const c = cell(w, h)}
											<td class="px-2 py-1.5 text-right tabular whitespace-nowrap">
												{#if c.sales_paise > 0}
													<span class="font-semibold">{rupees(whole(c.sales_paise))}</span>
													<span class="block text-xs text-slate">{formatNumber(c.bills, 1)}</span>
												{:else}<span class="text-slate">—</span>{/if}
											</td>
										{/each}
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				</details>
			</section>
		{/if}
	</div>
{/if}
