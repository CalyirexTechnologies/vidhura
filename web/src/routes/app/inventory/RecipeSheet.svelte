<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { percent, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { groupBy, margin, qty, qtyInput, readNumber, run, sayProblem, unitName, type ItemCostChange, type Recipe, type RecipeRow } from './inventory.ts';
	import type { StockData } from './stock.svelte.ts';

	// What goes into one of a menu item (or one size of it). Saving replaces the whole recipe, and the item's cost
	// then follows it. A size with no lines of its own uses the "every size" lines.
	let { open = $bindable(false), row, data, onsaved }: { open?: boolean; row: RecipeRow | null; data: StockData; onsaved: () => void } = $props();

	type Line = { key: number; variant: string | null; stock_item: string; qty: string };
	const SHARED = '';

	const canManage = $derived(app.can('inventory.stock.manage'));

	let recipe = $state<Recipe | null>(null);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let loadProblem = $state('');
	let lines = $state<Line[]>([]);
	let size = $state(SHARED);
	let problem = $state('');
	let saving = $state(false);
	let changes = $state<{ text: string }[]>([]);
	let savedNote = $state('');
	let nextKey = 1;

	const sizes = $derived((recipe?.sizes ?? []).filter((s) => s.variant !== null));
	const hasSizes = $derived(sizes.length > 0);
	const options = $derived(groupBy(data.active, (i) => i.group ?? ''));

	function take(r: Recipe) {
		recipe = r;
		lines = r.lines.map((l) => ({ key: nextKey++, variant: l.variant, stock_item: l.stock_item, qty: qtyInput(l.qty) }));
		const withSizes = r.sizes.filter((s) => s.variant !== null);
		if (size !== SHARED && !withSizes.some((s) => s.variant === size)) size = SHARED;
	}

	/** Open on the first size with its own lines; else on the lines every size shares. */
	function firstSize(r: Recipe): string {
		const own = r.sizes.find((s) => s.variant !== null && r.lines.some((l) => l.variant === s.variant));
		return own?.variant ?? SHARED;
	}

	async function load(itemId: string) {
		status = 'loading';
		const res = await run(api.GET('/api/inventory/recipes/{item_id}/', { params: { path: { item_id: itemId } } }));
		if (itemId !== row?.item) return;
		if (res.data) {
			const r = res.data as unknown as Recipe;
			size = firstSize(r);
			take(r);
			status = 'ready';
		} else {
			loadProblem = sayProblem(res.problem);
			status = 'error';
		}
	}

	$effect(() => {
		if (!open || !row) return;
		const id = row.item;
		untrack(() => {
			recipe = null;
			lines = [];
			problem = '';
			changes = [];
			savedNote = '';
			size = SHARED;
			data.loadItems();
			load(id);
		});
	});

	const own = (key: string) => lines.filter((l) => (l.variant ?? SHARED) === key);
	const shown = $derived(own(size));
	const usesShared = $derived(size !== SHARED && !shown.length && own(SHARED).length > 0);
	const costed = $derived(usesShared ? own(SHARED) : shown);
	const current = $derived(size === SHARED ? null : sizes.find((s) => s.variant === size));
	const price = $derived(current ? current.price_paise : (recipe?.price_paise ?? row?.price_paise ?? 0));

	/** Paise for one line, or null when the item has no cost yet or the quantity isn't a number. */
	function lineCost(l: Line): number | null {
		const item = data.item(l.stock_item);
		const n = readNumber(l.qty);
		if (!item || item.cost_per_unit_paise === null || item.cost_per_unit_paise === undefined || n === null || Number.isNaN(n)) return null;
		return n * item.cost_per_unit_paise;
	}
	const total = $derived.by(() => {
		let sum = 0;
		for (const l of costed) {
			if (!l.stock_item) continue;
			const c = lineCost(l);
			if (c === null) return null;
			sum += c;
		}
		return sum;
	});
	const missingCost = $derived(costed.some((l) => l.stock_item && (data.item(l.stock_item)?.cost_per_unit_paise ?? null) === null));

	async function addLine() {
		lines = [...lines, { key: nextKey++, variant: size === SHARED ? null : size, stock_item: '', qty: '' }];
		await tick();
		document.getElementById(`rl-item-${lines[lines.length - 1].key}`)?.focus();
	}

	function copyShared() {
		lines = [...lines, ...own(SHARED).map((l) => ({ ...l, key: nextKey++, variant: size }))];
	}

	function removeLine(key: number) {
		lines = lines.filter((l) => l.key !== key);
	}

	function sizeName(key: string): string {
		return key === SHARED ? t('inv.rec.every_size') : (sizes.find((s) => s.variant === key)?.name ?? '');
	}

	async function save() {
		if (!row) return;
		problem = '';
		savedNote = '';
		changes = [];
		const body = [];
		const seen = new Set<string>();
		for (const l of lines) {
			if (!l.stock_item && !l.qty.trim()) continue; // an empty line nobody filled in
			const n = readNumber(l.qty);
			const where = hasSizes ? ` (${sizeName(l.variant ?? SHARED)})` : '';
			if (!l.stock_item) {
				problem = t('inv.rec.pick_item') + where;
				size = l.variant ?? SHARED;
				return;
			}
			if (n === null || Number.isNaN(n) || n <= 0) {
				problem = t('inv.rec.qty_needed', { name: data.item(l.stock_item)?.name ?? '' }) + where;
				size = l.variant ?? SHARED;
				return;
			}
			const key = `${l.variant ?? ''}:${l.stock_item}`;
			if (seen.has(key)) {
				problem = t('inv.rec.twice', { name: data.item(l.stock_item)?.name ?? '' }) + where;
				size = l.variant ?? SHARED;
				return;
			}
			seen.add(key);
			body.push({ variant: l.variant, stock_item: l.stock_item, qty: n });
		}
		saving = true;
		const res = await run(api.PUT('/api/inventory/recipes/{item_id}/', { params: { path: { item_id: row.item } }, body: { lines: body } }));
		saving = false;
		if (!res.data) {
			problem = sayProblem(res.problem);
			return;
		}
		const saved = res.data as unknown as Recipe;
		take(saved);
		changes = (saved.cost_changes ?? []).map((c) => ({ text: changeText(c, saved) }));
		if (!changes.length) savedNote = t('inv.rec.saved');
		onsaved();
	}

	function changeText(c: ItemCostChange, r: Recipe): string {
		const match = r.sizes.find((s) => (s.variant ? `${r.name} (${s.name})` : r.name) === c.item);
		const p = match?.price_paise ?? r.price_paise;
		const m = margin(p, c.new_paise);
		return t(m === null ? 'inv.rec.cost_changed' : 'inv.rec.cost_changed_margin', { name: c.item, old: rupees(c.old_paise), new: rupees(c.new_paise), margin: percent(m) });
	}
</script>

<Sheet bind:open title={row ? t('inv.rec.title', { name: row.name }) : ''}>
	{#if !row}
		<span></span>
	{:else if status === 'loading'}
		<p class="text-slate" role="status">{t('common.loading')}</p>
	{:else if status === 'error'}
		<Notice kind="danger">{loadProblem}</Notice>
	{:else if recipe}
		<div class="flex flex-col gap-4">
			{#each changes as c, i (i)}<Notice kind="success">{c.text}</Notice>{/each}
			{#if savedNote}<Notice kind="success">{savedNote}</Notice>{/if}
			{#if problem}<Notice kind="danger">{problem}</Notice>{/if}

			{#if hasSizes}
				<div class="-mx-1 overflow-x-auto px-1">
					<div class="inline-flex gap-1 rounded-xl bg-wash p-1" role="group" aria-label={t('inv.rec.sizes')}>
						{#each [...sizes.map((s) => s.variant ?? SHARED), SHARED] as key (key || 'shared')}
							<button
								type="button"
								aria-pressed={size === key}
								onclick={() => (size = key)}
								class="min-h-10 rounded-lg px-3 text-sm font-bold whitespace-nowrap transition {size === key ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}"
							>{sizeName(key)}</button>
						{/each}
					</div>
				</div>
				<p class="text-sm text-slate">{size === SHARED ? t('inv.rec.every_size_hint') : t('inv.rec.size_hint', { name: sizeName(size) })}</p>
			{/if}

			{#if usesShared}
				<div class="flex flex-col items-start gap-2 rounded-xl bg-wash p-3 text-sm">
					<p>{t('inv.rec.uses_shared', { name: sizeName(size) })}</p>
					{#if canManage}<Button variant="secondary" onclick={copyShared}>{t('inv.rec.own_recipe', { name: sizeName(size) })}</Button>{/if}
				</div>
			{/if}

			{#if !shown.length && !usesShared}
				<p class="rounded-xl bg-wash p-4 text-sm text-slate">{t('inv.rec.empty', { name: current?.name ?? recipe.name })}</p>
			{/if}

			{#if shown.length}
				<ul class="flex flex-col gap-2">
					{#each shown as l (l.key)}
						{@const item = data.item(l.stock_item)}
						{@const cost = lineCost(l)}
						<li class="rounded-xl bg-paper p-3 ring-1 ring-rule">
							{#if canManage}
								<div class="flex items-center gap-2">
									<label class="sr-only" for="rl-item-{l.key}">{t('inv.rec.item')}</label>
									<select id="rl-item-{l.key}" class="input min-w-0 flex-1" bind:value={l.stock_item}>
										<option value="">{t('inv.pur.choose_item')}</option>
										{#each options as g (g.name)}
											<optgroup label={g.name || t('inv.stock.other')}>
												{#each g.rows as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
											</optgroup>
										{/each}
									</select>
									<button
										type="button"
										class="grid size-11 shrink-0 place-items-center rounded-lg text-slate ring-1 ring-rule-2 hover:bg-danger-100 hover:text-danger"
										aria-label={t('inv.rec.remove', { name: item?.name ?? '' })}
										onclick={() => removeLine(l.key)}
									>
										<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg>
									</button>
								</div>
								<div class="mt-2 flex items-center justify-between gap-3">
									<div class="relative w-36">
										<label class="sr-only" for="rl-qty-{l.key}">{t('inv.rec.qty', { name: item?.name ?? '' })}</label>
										<input id="rl-qty-{l.key}" class="input pr-12 tabular" inputmode="decimal" autocomplete="off" bind:value={l.qty} />
										{#if item}<span class="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-sm font-bold text-slate">{unitName(item.unit ?? '')}</span>{/if}
									</div>
									<span class="text-sm font-bold tabular">{cost !== null ? rupees(Math.round(cost * 100) / 100) : '—'}</span>
								</div>
							{:else}
								<div class="flex items-center justify-between gap-3 text-sm">
									<span class="min-w-0 font-semibold">{item?.name ?? ''} · <span class="tabular">{qty(readNumber(l.qty), item?.unit ?? '')}</span></span>
									<span class="shrink-0 font-bold tabular">{cost !== null ? rupees(Math.round(cost * 100) / 100) : '—'}</span>
								</div>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}

			{#if canManage}<div><Button variant="secondary" onclick={addLine}>{t('inv.rec.add_line')}</Button></div>{/if}

			<div class="rounded-xl bg-wash p-4">
				<dl class="grid grid-cols-3 gap-3 text-sm">
					<div><dt class="text-xs text-slate">{t('inv.rec.price')}</dt><dd class="font-bold tabular">{rupees(price)}</dd></div>
					<div><dt class="text-xs text-slate">{t('inv.rec.cost')}</dt><dd class="font-bold tabular">{total !== null && costed.length ? rupees(Math.round(total)) : '—'}</dd></div>
					<div>
						<dt class="text-xs text-slate">{t('inv.rec.margin')}</dt>
						<dd class="font-bold tabular">{total !== null && costed.length ? percent(margin(price, Math.round(total))) : '—'}</dd>
					</div>
				</dl>
				{#if missingCost}<p class="mt-2 text-xs text-warning">{t('inv.rec.missing_cost')}</p>{/if}
			</div>

			{#if canManage}
				<div class="flex flex-wrap justify-end gap-2">
					<Button variant="ghost" onclick={() => (open = false)}>{t('common.close')}</Button>
					<Button loading={saving} onclick={save}>{t('inv.rec.save')}</Button>
				</div>
				<p class="text-xs text-slate">{t('inv.rec.save_hint')}</p>
			{/if}
		</div>
	{/if}
</Sheet>
