<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import { daysLeft, groupBy, qty, run, sayProblem, STATE_ORDER, type Level, type LevelState } from './inventory.ts';
	import ItemSheet from './ItemSheet.svelte';
	import LoadFailed from './LoadFailed.svelte';
	import StateBadge from './StateBadge.svelte';
	import type { StockData } from './stock.svelte.ts';

	// Every tracked item with what is on hand, grouped (Dairy, Dry goods…). Out and low come first in each group.
	let { location, data }: { location: string; data: StockData } = $props();

	const STATES: LevelState[] = ['out', 'low', 'ok', 'unset'];
	const chipTone: Record<LevelState, string> = {
		out: 'bg-danger-100 text-danger ring-danger/30',
		low: 'bg-warning-100 text-warning ring-warning/30',
		ok: 'bg-success-100 text-success ring-success/30',
		unset: 'bg-paper text-ink-2 ring-rule-2'
	};

	const canManage = $derived(app.can('inventory.stock.manage'));

	let rows = $state<Level[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let search = $state('');
	let filter = $state<LevelState | null>(null);
	let seq = 0;

	let sheetOpen = $state(false);
	let sheetId = $state<string | null>(null);

	async function load(loc: string) {
		const mine = ++seq;
		const res = await run(api.GET('/api/inventory/items/levels/', { params: { query: { location: loc } } }));
		if (mine !== seq) return;
		if (res.data) {
			rows = res.data as unknown as Level[];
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

	const counts = $derived(Object.fromEntries(STATES.map((s) => [s, rows.filter((r) => r.state === s).length])) as Record<LevelState, number>);
	const shown = $derived.by(() => {
		const q = search.trim().toLowerCase();
		return rows.filter((r) => (!filter || r.state === filter) && (!q || r.name.toLowerCase().includes(q) || (r.group ?? '').toLowerCase().includes(q)));
	});
	const sections = $derived(
		groupBy(shown, (r) => r.group).map((g) => ({
			...g,
			rows: [...g.rows].sort((a, b) => STATE_ORDER[a.state] - STATE_ORDER[b.state] || a.name.localeCompare(b.name))
		}))
	);
	const selected = $derived(rows.find((r) => r.id === sheetId) ?? null);

	function open(id: string | null) {
		sheetId = id;
		sheetOpen = true;
	}
</script>

<div class="mb-5 flex flex-col gap-3">
	<div class="flex gap-2">
		<div class="relative min-w-0 flex-1">
			<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate" fill="currentColor" aria-hidden="true"
				><path fill-rule="evenodd" d="M9 3.5a5.5 5.5 0 1 0 3.4 9.83l3.64 3.63a.75.75 0 1 0 1.06-1.06l-3.63-3.64A5.5 5.5 0 0 0 9 3.5ZM5 9a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z" clip-rule="evenodd" /></svg
			>
			<input type="search" class="input pl-9" placeholder={t('inv.stock.search')} aria-label={t('inv.stock.search')} bind:value={search} />
		</div>
		{#if canManage}<Button onclick={() => open(null)}>{t('inv.stock.add')}</Button>{/if}
	</div>
	{#if rows.length}
		<div class="flex flex-wrap gap-2" role="group" aria-label={t('inv.stock.filter')}>
			<button
				type="button"
				aria-pressed={filter === null}
				onclick={() => (filter = null)}
				class="flex min-h-11 items-center gap-2 rounded-full px-4 py-1.5 text-sm font-bold ring-1 transition {filter === null ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
			>
				<span class="tabular">{formatNumber(rows.length)}</span>{t('inv.stock.all')}
			</button>
			{#each STATES.filter((s) => counts[s] > 0) as s (s)}
				<button
					type="button"
					aria-pressed={filter === s}
					onclick={() => (filter = filter === s ? null : s)}
					class="flex min-h-11 items-center gap-2 rounded-full px-4 py-1.5 text-sm font-bold ring-1 transition {chipTone[s]} {filter === s ? '!ring-2 !ring-ink' : ''}"
				>
					<span class="tabular">{formatNumber(counts[s])}</span>{t(`inv.state.${s}`)}
				</button>
			{/each}
		</div>
	{/if}
</div>

{#if status === 'loading' && !rows.length}
	<ul class="grid grid-cols-1 gap-2 sm:grid-cols-2" aria-hidden="true">
		{#each [0, 1, 2, 3] as i (i)}<li class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></li>{/each}
	</ul>
	<p class="sr-only" role="status">{t('common.loading')}</p>
{:else if status === 'error' && !rows.length}
	<LoadFailed message={problem} onretry={() => ((status = 'loading'), load(location))} />
{:else if !rows.length}
	<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{t('inv.stock.empty')}</p>
		{#if canManage}<Button onclick={() => open(null)}>{t('inv.stock.add_first')}</Button>{/if}
	</div>
{:else if !shown.length}
	<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{t('inv.stock.no_match')}</p>
		<Button variant="secondary" onclick={() => ((search = ''), (filter = null))}>{t('inv.stock.clear')}</Button>
	</div>
{:else}
	<div class="flex flex-col gap-6 {status === 'loading' ? 'opacity-60' : ''}">
		{#each sections as section, si (section.name)}
			<section aria-labelledby="inv-grp-{si}">
				<h2 id="inv-grp-{si}" class="eyebrow mb-2">{section.name || t('inv.stock.other')}</h2>
				<ul class="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-3">
					{#each section.rows as r (r.id)}
						{@const usual = r.par_level ?? r.suggested_par}
						<li>
							<button
								type="button"
								class="flex h-full w-full flex-col gap-2 rounded-2xl bg-paper p-4 text-left ring-1 transition hover:ring-rule-2 {r.state === 'out' ? 'ring-danger/40' : r.state === 'low' ? 'ring-warning/40' : 'ring-rule'}"
								onclick={() => open(r.id)}
							>
								<span class="flex w-full items-start justify-between gap-3">
									<span class="min-w-0">
										<span class="block truncate font-bold">{r.name}</span>
										<span class="block text-sm text-ink-2">
											<span class="font-semibold tabular">{qty(r.on_hand, r.unit)}</span>{r.on_hand > 0 && r.days_left !== null ? ` · ${daysLeft(r.days_left)}` : ''}
										</span>
									</span>
									<StateBadge state={r.state} />
								</span>
								<span class="flex flex-wrap items-center gap-x-1.5 text-sm">
									{#if r.par_level !== null}
										<span class="text-slate">{t('inv.stock.keep', { qty: qty(r.par_level, r.unit) })}</span>
									{:else if usual !== null}
										<!-- Vidhura's own suggestion: a small red spark marks it as the AI's, the words stay quiet. -->
										<span class="inline-flex items-center gap-1 text-ink-2">
											<svg viewBox="0 0 20 20" class="size-3.5 shrink-0 text-accent" fill="currentColor" aria-hidden="true"><path d="M10 1.5l1.6 4.4 4.4 1.6-4.4 1.6L10 13.5l-1.6-4.4L4 7.5l4.4-1.6L10 1.5Zm5 10 .8 2.2 2.2.8-2.2.8L15 17.5l-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" /></svg>
											{t('inv.stock.suggests', { qty: qty(usual, r.unit) })}
										</span>
									{:else}
										<span class="text-slate">{t('inv.stock.no_usual')}</span>
									{/if}
									{#if r.reorder_qty > 0}<span class="text-slate" aria-hidden="true">·</span><span class="font-semibold">{t('inv.stock.order', { qty: qty(r.reorder_qty, r.unit) })}</span>{/if}
								</span>
							</button>
						</li>
					{/each}
				</ul>
			</section>
		{/each}
	</div>
{/if}

<ItemSheet bind:open={sheetOpen} itemId={sheetId} level={selected} {location} {data} onsaved={() => load(location)} />
