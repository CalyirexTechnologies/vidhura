<script lang="ts">
	import { untrack } from 'svelte';
	import MarkWatermark from '#lib/ui/MarkWatermark.svelte';
	import { command } from '#lib/ai/command.svelte.ts';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, percent } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import { dateLabel, daysLeft, perUnit, qty, roundRupees, run, sayProblem, type Overview, type Tab } from './inventory.ts';
	import LoadFailed from './LoadFailed.svelte';
	import StateBadge from './StateBadge.svelte';

	// The stock summary in plain words, in the AI's red (spec §17.3), written from the overview numbers on the
	// device: no AI call. Under it, the four figures and what needs doing.
	let { location, onopen }: { location: string; onopen: (tab: Tab) => void } = $props();

	let view = $state<Overview | null>(null);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let seq = 0;

	const canChat = $derived(app.can('ai.chat.use'));

	async function load(loc: string) {
		const mine = ++seq;
		const res = await run(api.GET('/api/inventory/overview/', { params: { query: { location: loc } } }));
		if (mine !== seq) return;
		if (res.data) {
			view = res.data as unknown as Overview;
			status = 'ready';
		} else {
			problem = sayProblem(res.problem);
			status = 'error';
		}
	}

	$effect(() => {
		const loc = location;
		untrack(() => {
			status = 'loading';
			load(loc);
		});
	});

	const join = (names: string[]) => new Intl.ListFormat(i18n.locale, { style: 'long', type: 'conjunction' }).format(names);

	const wasted = $derived((view?.wastage_last_7_days ?? []).reduce((sum, w) => sum + (w.value_paise ?? 0), 0));
	const toOrder = $derived((view?.orders_to_place ?? []).reduce((sum, o) => sum + (o.approx_cost_paise ?? 0), 0));
	const expiring = $derived(view?.expiring_soon ?? []);
	const expiringValue = $derived(expiring.reduce((sum, e) => sum + (e.value_paise ?? 0), 0));

	/** "expires today", "expires tomorrow", "expires in 3 days", "expired". */
	function expiresIn(days: number): string {
		if (days < 0) return t('inv.exp.expired');
		if (days === 0) return t('inv.exp.today');
		if (days === 1) return t('inv.exp.tomorrow');
		return t('inv.exp.days', { n: formatNumber(days) });
	}

	const attention = $derived(view ? [...view.out_of_stock.map((r) => ({ ...r, state: 'out' as const })), ...view.running_low.map((r) => ({ ...r, state: 'low' as const }))] : []);

	/** What matters, most urgent first, in short sentences. */
	const summary = $derived.by(() => {
		if (!view) return [] as string[];
		const out: string[] = [];
		if (view.out_of_stock.length) out.push(t('inv.ai.out', { names: join(view.out_of_stock.map((r) => r.name)) }));
		if (view.running_low.length) {
			const shown = view.running_low.slice(0, 4).map((r) => (r.days_left ? t('inv.ai.low_item', { name: r.name, days: daysLeft(r.days_left) }) : r.name));
			const more = view.running_low.length - shown.length;
			if (more > 0) shown.push(t('inv.ai.more', { n: formatNumber(more) }));
			out.push(t('inv.ai.low', { list: join(shown) }));
		}
		if (expiring.length) {
			const shown = expiring.slice(0, 3).map((e) => t('inv.ai.expiring_item', { name: e.stock_item, when: expiresIn(e.days_left) }));
			const more = expiring.length - shown.length;
			if (more > 0) shown.push(t('inv.ai.more', { n: formatNumber(more) }));
			out.push(t('inv.ai.expiring', { list: join(shown) }));
		}
		for (const rise of view.purchase_price_rises.slice(0, 2)) out.push(t('inv.ai.rise', { name: rise.item, pct: percent(rise.change_pct) }));
		const late = view.suppliers_owed.filter((s) => s.overdue_days > 0);
		for (const s of late.slice(0, 2)) {
			out.push(t(s.overdue_days === 1 ? 'inv.ai.owe_late_one' : 'inv.ai.owe_late', { name: s.name, amount: roundRupees(s.balance_paise), days: formatNumber(s.overdue_days) }));
		}
		if (!late.length && view.suppliers_owed[0]?.due_on) {
			const s = view.suppliers_owed[0];
			out.push(t('inv.ai.owe_due', { name: s.name, amount: roundRupees(s.balance_paise), date: dateLabel(s.due_on) }));
		}
		if (!out.length) out.push(t('inv.ai.all_good'));
		if (view.orders_to_place.length) {
			out.push(view.orders_to_place.length === 1 ? t('inv.ai.orders_one') : t('inv.ai.orders', { n: formatNumber(view.orders_to_place.length) }));
		}
		return out;
	});

	const tile = 'flex min-h-24 flex-col justify-between gap-2 rounded-2xl bg-paper p-4 text-left ring-1 ring-rule transition hover:ring-rule-2';
</script>

{#snippet chevron()}
	<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
		><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
	>
{/snippet}

{#if status === 'error' && !view}
	<LoadFailed message={problem} onretry={() => ((status = 'loading'), load(location))} />
{:else}
	<section class="mb-6 overflow-hidden rounded-2xl bg-paper ring-1 ring-accent-200" aria-labelledby="inv-ai" aria-busy={status === 'loading'}>
		<div class="relative overflow-hidden bg-accent p-5 text-on-dark sm:p-7">
			<div class="relative max-w-2xl">
				<h2 id="inv-ai" class="eyebrow mb-3 !text-on-dark-2">{t('inv.ai.eyebrow')}</h2>
				{#if status === 'loading' && !view}
					<p class="flex items-center gap-2 text-lg font-semibold text-on-dark-2" role="status">
						<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
						{t('inv.ai.loading')}
					</p>
				{:else}
					<p class="text-lg leading-snug font-extrabold sm:text-xl">
						{#each summary as sentence, i (i)}<span class={i === 0 ? '' : 'font-bold text-on-dark-2'}>{sentence}</span>{' '}{/each}
					</p>
				{/if}
				{#if canChat}
					<div class="mt-5 flex flex-wrap gap-2">
						<button
							type="button"
							class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 py-2.5 text-sm font-bold text-accent-txt transition hover:bg-accent-100"
							onclick={(e) => command.show(e.currentTarget)}
						>
							<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
								<rect x="5.5" y="3.5" width="7" height="11" rx="3.5" />
								<path d="M2.75 11.5a6.25 6.25 0 0 0 12.5 0M9 18v3" />
								<path d="M19 1.5l.95 2.05L22 4.5l-2.05.95L19 7.5l-.95-2.05L16 4.5l2.05-.95L19 1.5Z" fill="currentColor" stroke="none" />
							</svg>
							{t('inv.ai.ask')}
						</button>
					</div>
				{/if}
			</div>
			<MarkWatermark class="pointer-events-none absolute -right-6 -bottom-8 size-40 opacity-20" />
		</div>
	</section>

	{#if !view}
		<div class="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-hidden="true">
			{#each [0, 1, 2, 3] as i (i)}<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
		</div>
	{:else}
		<div class="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4 {status === 'loading' ? 'opacity-60' : ''}">
			<button type="button" class={tile} onclick={() => onopen('stock')}>
				<span class="text-sm font-semibold text-slate">{t('inv.tile.value')}</span>
				<span class="text-2xl font-extrabold tabular">{roundRupees(view.stock_value_paise)}</span>
			</button>
			<button type="button" class={tile} onclick={() => onopen('stock')}>
				<span class="text-sm font-semibold text-slate">{t('inv.tile.tracked')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(view.items_tracked)}</span>
			</button>
			<button type="button" class={tile} onclick={() => onopen('wastage')}>
				<span class="text-sm font-semibold text-slate">{t('inv.tile.wasted')}</span>
				<span class="text-2xl font-extrabold tabular">{roundRupees(wasted)}</span>
			</button>
			<button type="button" class={tile} onclick={() => onopen('reorder')}>
				<span class="text-sm font-semibold text-slate">{t('inv.tile.orders')}</span>
				<span>
					<span class="block text-2xl font-extrabold tabular">{formatNumber(view.orders_to_place.length)}</span>
					{#if toOrder}<span class="block text-xs text-slate tabular">{t('inv.tile.orders_cost', { amount: roundRupees(toOrder) })}</span>{/if}
				</span>
			</button>
		</div>

		<div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
			{#if expiring.length}
				<section class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-warning/40 sm:p-5" aria-labelledby="inv-ov-expiring">
					<div class="mb-1 flex items-baseline justify-between gap-3">
						<h2 id="inv-ov-expiring" class="text-lg font-extrabold">{t('inv.ov.use_first')}</h2>
						{#if expiringValue}<span class="shrink-0 text-sm font-bold text-warning tabular">{t('inv.ov.use_first_value', { amount: roundRupees(expiringValue) })}</span>{/if}
					</div>
					<p class="mb-3 text-sm text-slate">{t('inv.ov.use_first_hint')}</p>
					<ul class="divide-y divide-rule">
						{#each expiring as e, i (i)}
							<li class="flex items-center justify-between gap-3 py-2.5">
								<span class="min-w-0">
									<span class="block truncate font-bold">{e.stock_item}</span>
									<span class="block text-sm text-slate">{qty(e.qty, e.unit)} · {dateLabel(e.expiry_on, { weekday: 'short', day: 'numeric', month: 'short' })}</span>
								</span>
								<span class="flex shrink-0 flex-col items-end gap-0.5">
									<span class="rounded-full px-2.5 py-0.5 text-xs font-bold {e.days_left <= 0 ? 'bg-danger-100 text-danger' : 'bg-warning-100 text-warning'}">{expiresIn(e.days_left)}</span>
									{#if e.value_paise}<span class="text-xs text-slate tabular">{roundRupees(e.value_paise)}</span>{/if}
								</span>
							</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if attention.length}
				<section class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="inv-ov-low">
					<h2 id="inv-ov-low" class="mb-3 text-lg font-extrabold">{t('inv.ov.attention')}</h2>
					<ul class="divide-y divide-rule">
						{#each attention as row (row.name)}
							<li class="flex items-center justify-between gap-3 py-2.5">
								<span class="min-w-0">
									<span class="block truncate font-bold">{row.name}</span>
									<span class="block text-sm text-slate">
										{row.on_hand > 0 ? t('inv.on_hand_short', { qty: qty(row.on_hand, row.unit) }) : t('inv.days.none_cap')}{row.on_hand > 0 && row.days_left !== null ? ` · ${daysLeft(row.days_left)}` : ''}
									</span>
								</span>
								<StateBadge state={row.state} />
							</li>
						{/each}
					</ul>
					<div class="mt-3"><Button variant="secondary" onclick={() => onopen('reorder')}>{t('inv.ov.to_reorder')}</Button></div>
				</section>
			{/if}

			{#if view.suppliers_owed.length}
				<section class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="inv-ov-owed">
					<h2 id="inv-ov-owed" class="mb-3 text-lg font-extrabold">{t('inv.ov.owed')}</h2>
					<ul class="divide-y divide-rule">
						{#each view.suppliers_owed as s (s.id)}
							<li>
								<button type="button" class="flex w-full items-center justify-between gap-3 py-2.5 text-left" onclick={() => onopen('suppliers')}>
									<span class="min-w-0">
										<span class="block truncate font-bold">{s.name}</span>
										<span class="block text-sm {s.overdue_days ? 'font-semibold text-danger' : 'text-slate'}">
											{s.overdue_days
												? s.overdue_days === 1
													? t('inv.sup.late_one')
													: t('inv.sup.late', { n: formatNumber(s.overdue_days) })
												: s.due_on
													? t('inv.sup.due', { date: dateLabel(s.due_on) })
													: ''}
										</span>
									</span>
									<span class="flex shrink-0 items-center gap-2 font-extrabold tabular">{roundRupees(s.balance_paise)}{@render chevron()}</span>
								</button>
							</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if view.purchase_price_rises.length}
				<section class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="inv-ov-rises">
					<h2 id="inv-ov-rises" class="mb-1 text-lg font-extrabold">{t('inv.ov.rises')}</h2>
					<p class="mb-3 text-sm text-slate">{t('inv.ov.rises_hint')}</p>
					<ul class="divide-y divide-rule">
						{#each view.purchase_price_rises as r (r.item)}
							<li class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2.5">
								<span class="font-bold">{r.item}</span>
								<span class="text-sm tabular">
									<span class="text-slate">{perUnit(r.old_paise, r.unit)}</span>
									<span aria-hidden="true"> → </span><span class="sr-only">{t('inv.becomes')}</span>
									<span class="font-bold">{perUnit(r.new_paise, r.unit)}</span>
									<span class="ml-1 rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold text-warning">+{percent(r.change_pct)}</span>
								</span>
							</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if view.wastage_last_7_days.length}
				<section class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="inv-ov-waste">
					<h2 id="inv-ov-waste" class="mb-3 text-lg font-extrabold">{t('inv.ov.wasted')}</h2>
					<ul class="divide-y divide-rule">
						{#each view.wastage_last_7_days as w, i (i)}
							<li class="flex items-center justify-between gap-3 py-2.5">
								<span class="min-w-0">
									<span class="block truncate font-bold">{w.item}</span>
									<span class="block text-sm text-slate">{t(`inv.reason.${w.reason}`)}</span>
								</span>
								<span class="shrink-0 font-bold tabular">{w.value_paise !== null ? roundRupees(w.value_paise) : '—'}</span>
							</li>
						{/each}
					</ul>
					<div class="mt-3"><Button variant="secondary" onclick={() => onopen('wastage')}>{t('inv.ov.to_wastage')}</Button></div>
				</section>
			{/if}
		</div>

		{#if !expiring.length && !attention.length && !view.suppliers_owed.length && !view.purchase_price_rises.length && !view.wastage_last_7_days.length}
			{#if view.items_tracked === 0}
				<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
					<p class="text-slate">{t('inv.ov.empty')}</p>
					<Button onclick={() => onopen('stock')}>{t('inv.ov.empty_action')}</Button>
				</div>
			{:else}
				<p class="rounded-2xl bg-success-100 p-4 font-semibold text-success">{t('inv.ov.clear')}</p>
			{/if}
		{/if}
	{/if}
{/if}
