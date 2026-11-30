<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, percent, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { groupBy, margin, run, sayProblem, type RecipeRow } from './inventory.ts';
	import LoadFailed from './LoadFailed.svelte';
	import RecipeSheet from './RecipeSheet.svelte';
	import type { StockData } from './stock.svelte.ts';

	// Every item on sale with what its recipe costs against its price. Items sold as they are (a bottle of water,
	// a soap) are tracked one piece at a time from "Sold as is".
	let { data }: { data: StockData } = $props();

	const LOW_MARGIN = 50;
	const canManage = $derived(app.can('inventory.stock.manage'));

	let rows = $state<RecipeRow[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let search = $state('');
	let onlyMissing = $state(false);
	let sheetOpen = $state(false);
	let selected = $state<RecipeRow | null>(null);

	let picked = $state<Record<string, boolean>>({});
	let tracking = $state(false);
	let trackNote = $state('');
	let trackProblem = $state('');

	async function load() {
		const res = await run(api.GET('/api/inventory/recipes/'));
		if (res.data) {
			rows = res.data as unknown as RecipeRow[];
			status = 'ready';
		} else {
			problem = sayProblem(res.problem);
			status = 'error';
		}
	}

	onMount(() => {
		load();
		data.loadItems();
	});

	const costOf = (r: RecipeRow) => (r.has_recipe ? r.recipe_cost_paise : null);
	const missing = $derived(rows.filter((r) => !r.has_recipe).length);
	const shown = $derived.by(() => {
		const q = search.trim().toLowerCase();
		return rows.filter((r) => (!onlyMissing || !r.has_recipe) && (!q || r.name.toLowerCase().includes(q) || r.category.toLowerCase().includes(q)));
	});
	const sections = $derived(groupBy(shown, (r) => r.category));

	// Retail goods with no recipe yet can be tracked as they are.
	const sellable = $derived(rows.filter((r) => !r.has_recipe && r.kind === 'product'));
	const tracked = $derived(data.items.filter((i) => i.kind === 'ready' && i.sold_item_name && i.is_active !== false));
	const pickedIds = $derived(Object.keys(picked).filter((id) => picked[id]));

	function open(r: RecipeRow) {
		selected = r;
		sheetOpen = true;
	}

	async function track() {
		if (!pickedIds.length) return;
		tracking = true;
		trackNote = '';
		trackProblem = '';
		const res = await run(api.POST('/api/inventory/items/ready-to-sell/', { body: { items: pickedIds } }));
		tracking = false;
		if (!res.data) {
			trackProblem = sayProblem(res.problem);
			return;
		}
		trackNote = res.data.length === 1 ? t('inv.rec.tracked_one') : t('inv.rec.tracked', { n: formatNumber(res.data.length) });
		picked = {};
		await Promise.all([load(), data.loadItems(true)]);
	}
</script>

{#if status === 'loading' && !rows.length}
	<ul class="flex flex-col gap-2" aria-hidden="true">
		{#each [0, 1, 2, 3] as i (i)}<li class="h-16 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></li>{/each}
	</ul>
	<p class="sr-only" role="status">{t('common.loading')}</p>
{:else if status === 'error' && !rows.length}
	<LoadFailed message={problem} onretry={() => ((status = 'loading'), load())} />
{:else if !rows.length}
	<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{t('inv.rec.no_items')}</p>
		<Button href="/app/catalog">{t('inv.rec.to_catalog')}</Button>
	</div>
{:else}
	<div class="mb-5 flex flex-col gap-3">
		<div class="relative">
			<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate" fill="currentColor" aria-hidden="true"
				><path fill-rule="evenodd" d="M9 3.5a5.5 5.5 0 1 0 3.4 9.83l3.64 3.63a.75.75 0 1 0 1.06-1.06l-3.63-3.64A5.5 5.5 0 0 0 9 3.5ZM5 9a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z" clip-rule="evenodd" /></svg
			>
			<input type="search" class="input pl-9" placeholder={t('inv.rec.search')} aria-label={t('inv.rec.search')} bind:value={search} />
		</div>
		<div class="flex flex-wrap items-center gap-2">
			<button
				type="button"
				aria-pressed={!onlyMissing}
				onclick={() => (onlyMissing = false)}
				class="min-h-11 rounded-full px-4 py-1.5 text-sm font-bold ring-1 transition {!onlyMissing ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
			>{t('inv.rec.all', { n: formatNumber(rows.length) })}</button>
			<button
				type="button"
				aria-pressed={onlyMissing}
				onclick={() => (onlyMissing = true)}
				class="min-h-11 rounded-full px-4 py-1.5 text-sm font-bold ring-1 transition {onlyMissing ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
			>{t('inv.rec.missing', { n: formatNumber(missing) })}</button>
		</div>
		<p class="text-sm text-slate">{t('inv.rec.intro')}</p>
	</div>

	{#if !shown.length}
		<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{onlyMissing ? t('inv.rec.all_have') : t('inv.stock.no_match')}</p>
	{:else}
		<div class="flex flex-col gap-6">
			{#each sections as section, si (section.name)}
				<section aria-labelledby="rec-g{si}">
					<h2 id="rec-g{si}" class="eyebrow mb-2">{section.name || t('inv.stock.other')}</h2>
					<ul class="grid grid-cols-1 gap-2 lg:grid-cols-2">
						{#each section.rows as r (r.item)}
							{@const cost = costOf(r)}
							{@const m = margin(r.price_paise, cost)}
							<li>
								<button type="button" class="flex w-full items-center justify-between gap-3 rounded-2xl bg-paper p-4 text-left ring-1 ring-rule transition hover:ring-rule-2" onclick={() => open(r)}>
									<span class="min-w-0">
										<span class="block truncate font-bold">{r.name}</span>
										<span class="block text-sm text-slate tabular">
											{#if r.has_recipe}
												{t('inv.rec.cost_vs_price', { cost: cost !== null ? rupees(cost) : '—', price: rupees(r.price_paise) })}
											{:else}
												{t('inv.rec.price_only', { price: rupees(r.price_paise) })}
											{/if}
										</span>
									</span>
									{#if !r.has_recipe}
										<span class="shrink-0 rounded-full bg-warning-100 px-2.5 py-1 text-xs font-bold text-warning">{t('inv.rec.no_recipe')}</span>
									{:else if m !== null}
										<span class="shrink-0 text-right">
											<span class="block text-lg font-extrabold tabular {m < LOW_MARGIN ? 'text-warning' : ''}">{percent(m)}</span>
											<span class="block text-xs text-slate">{t('inv.rec.margin')}</span>
										</span>
									{:else}
										<span class="shrink-0 text-xs font-semibold text-slate">{t('inv.rec.cost_unknown')}</span>
									{/if}
								</button>
							</li>
						{/each}
					</ul>
				</section>
			{/each}
		</div>
	{/if}

	<section class="mt-8 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="rec-ready">
		<h2 id="rec-ready" class="mb-1 text-lg font-extrabold">{t('inv.rec.ready_title')}</h2>
		<p class="mb-3 text-sm text-slate">{t('inv.rec.ready_intro')}</p>
		{#if trackNote}<div class="mb-3"><Notice kind="success">{trackNote}</Notice></div>{/if}
		{#if trackProblem}<div class="mb-3"><Notice kind="danger">{trackProblem}</Notice></div>{/if}
		{#if tracked.length}
			<p class="mb-3 text-sm"><span class="font-semibold">{t('inv.rec.ready_now')}</span> {tracked.map((i) => i.sold_item_name).join(', ')}</p>
		{/if}
		{#if !sellable.length}
			<p class="rounded-xl bg-wash p-4 text-sm text-slate">{t('inv.rec.ready_none')}</p>
		{:else if canManage}
			<fieldset class="flex flex-col gap-1">
				<legend class="sr-only">{t('inv.rec.ready_pick')}</legend>
				{#each sellable as r (r.item)}
					<label class="flex min-h-11 items-center gap-3 rounded-lg px-2 hover:bg-wash">
						<input type="checkbox" class="size-5 accent-ink" bind:checked={picked[r.item]} />
						<span class="min-w-0 flex-1 truncate font-semibold">{r.name}</span>
						<span class="shrink-0 text-sm text-slate tabular">{rupees(r.price_paise)}</span>
					</label>
				{/each}
			</fieldset>
			<div class="mt-3">
				<Button loading={tracking} disabled={!pickedIds.length} onclick={track}>
					{pickedIds.length ? pickedIds.length === 1 ? t('inv.rec.track_one') : t('inv.rec.track_n', { n: formatNumber(pickedIds.length) }) : t('inv.rec.track')}
				</Button>
			</div>
		{:else}
			<p class="text-sm text-slate">{sellable.map((r) => r.name).join(', ')}</p>
		{/if}
	</section>
{/if}

<RecipeSheet bind:open={sheetOpen} row={selected} {data} onsaved={load} />
