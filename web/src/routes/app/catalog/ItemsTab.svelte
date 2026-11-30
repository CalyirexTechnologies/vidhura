<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { formatNumber, percent } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import BulkBar from './BulkBar.svelte';
	import {
		costOverTarget,
		groupByCategory,
		hoursText,
		liveVariants,
		priceText,
		type AddonGroup,
		type Category,
		type Item
	} from './catalog.ts';

	let {
		items,
		categories,
		groups,
		loading,
		refreshing,
		loadError,
		search = $bindable(''),
		category = $bindable(''),
		onretry,
		onadd,
		onedit,
		onchanged
	}: {
		items: Item[];
		categories: Category[];
		groups: AddonGroup[];
		loading: boolean;
		refreshing: boolean;
		loadError: string;
		search?: string;
		category?: string;
		onretry: () => void;
		onadd: () => void;
		onedit: (item: Item) => void;
		onchanged: (updated: Item[], message?: string) => void;
	} = $props();

	const LOW_MARGIN = 40;

	const canManage = $derived(app.can('catalog.items.manage'));
	const canCost = $derived(app.can('catalog.cost.view'));
	const canSoldOut = $derived(canManage || app.can('sales.checkout.use'));
	const addLabel = $derived(tFirst([`catalog.add.${app.template}`, 'catalog.add'], 'Add'));
	// Wide screens get table columns; narrower screens get two-line cards from the same markup.
	const cols = $derived(
		canCost
			? 'xl:grid-cols-[minmax(0,1fr)_4.5rem_4.5rem_8rem_9.5rem_5rem]'
			: 'xl:grid-cols-[minmax(0,1fr)_4.5rem_8rem_9.5rem_5rem]'
	);

	let toggling = $state<Record<string, boolean>>({});
	let pageError = $state('');
	let selecting = $state(false);
	let picked = $state<Record<string, boolean>>({});

	const chips = $derived(categories.filter((c) => c.is_active !== false));
	const filtered = $derived(!!search.trim() || !!category);

	// Same matching as the server's search: part of the name, or the exact short code or barcode.
	const shown = $derived.by(() => {
		const q = search.trim().toLowerCase();
		return items.filter(
			(i) =>
				(!category || i.category === category) &&
				(!q || i.name.toLowerCase().includes(q) || (i.code ?? '').toLowerCase() === q || (i.barcode ?? '').toLowerCase() === q)
		);
	});
	const sections = $derived(groupByCategory(shown, categories));
	const selected = $derived(items.filter((i) => picked[i.id]));
	const allShownPicked = $derived(shown.length > 0 && shown.every((i) => picked[i.id]));

	// Add-on group names per item, for the second line of each row.
	const addonNames = $derived.by(() => {
		const out: Record<string, string[]> = {};
		for (const g of groups) {
			if (g.is_active === false) continue;
			for (const i of g.items) (out[i.id] ??= []).push(g.name);
		}
		return out;
	});

	const gstRate = (bp: number | undefined) => `${formatNumber((bp ?? 0) / 100, 2)}%`;

	function meta(item: Item): string {
		const sizes = liveVariants(item).length;
		const addons = addonNames[item.id] ?? [];
		return [
			item.code,
			item.kind === 'service' ? (item.duration_min ? t('catalog.minutes', { n: item.duration_min }) : t('catalog.service')) : '',
			sizes ? t('catalog.sizes', { n: sizes }) : '',
			addons.length ? t('catalog.addons_list', { names: addons.join(', ') }) : '',
			hoursText(item)
		]
			.filter(Boolean)
			.join(' · ');
	}

	async function toggleSoldOut(item: Item) {
		toggling[item.id] = true;
		pageError = '';
		const res = await api
			.POST('/api/catalog/items/{id}/sold-out/', { params: { path: { id: item.id } }, body: { sold_out: !item.sold_out } })
			.catch(() => null);
		toggling[item.id] = false;
		if (!res?.data) {
			pageError = t('catalog.sold_out_failed');
			return;
		}
		onchanged([res.data]);
	}

	function startSelecting() {
		selecting = !selecting;
		if (!selecting) picked = {};
	}

	function toggleAll(list: Item[], on: boolean) {
		const next = { ...picked };
		for (const i of list) {
			if (on) next[i.id] = true;
			else delete next[i.id];
		}
		picked = next;
	}
</script>

{#snippet warnIcon()}
	<svg viewBox="0 0 20 20" class="size-3.5 shrink-0" fill="currentColor" aria-hidden="true"
		><path
			d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
		/></svg
	>
{/snippet}

{#if pageError}<div class="mb-4"><Notice kind="danger">{pageError}</Notice></div>{/if}

<div class="mb-5 flex flex-col gap-3">
	<div class="flex gap-2">
		<div class="relative min-w-0 flex-1">
			<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate" fill="currentColor" aria-hidden="true"
				><path
					fill-rule="evenodd"
					d="M9 3.5a5.5 5.5 0 1 0 3.4 9.83l3.64 3.63a.75.75 0 1 0 1.06-1.06l-3.63-3.64A5.5 5.5 0 0 0 9 3.5ZM5 9a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z"
					clip-rule="evenodd"
				/></svg
			>
			<input type="search" class="input pl-9" placeholder={t('catalog.search')} aria-label={t('catalog.search')} bind:value={search} />
		</div>
		{#if canManage && items.length}
			<Button variant={selecting ? 'primary' : 'secondary'} onclick={startSelecting}>
				{selecting ? t('catalog.select.done') : t('catalog.select.start')}
			</Button>
		{/if}
	</div>
	{#if chips.length}
		<div class="flex flex-wrap gap-2" role="group" aria-label={t('catalog.categories')}>
			<button
				type="button"
				aria-pressed={category === ''}
				onclick={() => (category = '')}
				class="rounded-full px-3 py-1.5 text-sm font-bold ring-1 transition {category === '' ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
			>
				{t('catalog.all')}
			</button>
			{#each chips as c (c.id)}
				<button
					type="button"
					aria-pressed={category === c.id}
					onclick={() => (category = c.id)}
					class="inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-bold ring-1 transition {category === c.id ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
				>
					{c.name}
				</button>
			{/each}
		</div>
	{/if}
	{#if selecting && shown.length}
		<label class="flex items-center gap-2 self-start text-sm font-semibold">
			<input type="checkbox" class="size-5 accent-ink" checked={allShownPicked} onchange={() => toggleAll(shown, !allShownPicked)} />
			{t('catalog.select.all_shown', { n: shown.length })}
		</label>
	{/if}
</div>

{#if loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if loadError}
	<div class="flex flex-col items-start gap-3">
		<Notice kind="danger">{loadError}</Notice>
		<Button variant="secondary" onclick={onretry}>{t('common.retry')}</Button>
	</div>
{:else if !shown.length}
	<div class="flex flex-col items-center gap-4 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{filtered ? t('catalog.no_match') : t('catalog.empty')}</p>
		{#if !filtered && canManage}<Button onclick={onadd}>{addLabel}</Button>{/if}
	</div>
{:else}
	<div class="flex flex-col gap-6 transition-opacity {refreshing ? 'opacity-60' : ''}" aria-busy={refreshing}>
		{#each sections as group (group.key)}
			{@const groupPicked = group.items.every((i) => picked[i.id])}
			<section>
				<h2 class="eyebrow mb-2 flex items-center gap-2">
					{#if selecting}
						<input
							type="checkbox"
							class="size-4 accent-ink"
							checked={groupPicked}
							onchange={() => toggleAll(group.items, !groupPicked)}
							aria-label={t('catalog.select.group', { name: group.name })}
						/>
					{/if}
					{group.name} · {group.items.length}
				</h2>
				<div class="overflow-hidden rounded-2xl bg-paper ring-1 ring-rule">
					<div class="hidden items-center gap-3 bg-surface/60 px-4 py-2.5 text-xs font-semibold text-slate uppercase xl:flex">
						{#if selecting}<span class="w-5 shrink-0"></span>{/if}
						<div class="grid flex-1 items-center gap-x-5 {cols}">
							<span>{t('catalog.col.name')}</span>
							<span>{t('catalog.col.gst')}</span>
							{#if canCost}<span class="text-right">{t('catalog.col.margin')}</span>{/if}
							<span class="text-right">{t('catalog.col.price')}</span>
							<span>{t('catalog.col.today')}</span>
							<span></span>
						</div>
					</div>
					<ul class="divide-y divide-rule">
						{#each group.items as item (item.id)}
							{@const off = item.is_active === false}
							{@const low = item.margin_pct !== null && item.margin_pct < LOW_MARGIN}
							{@const over = canCost ? costOverTarget(item, categories) : null}
							{@const info = meta(item)}
							<li class="flex items-start gap-3 px-4 py-3 xl:items-center {picked[item.id] ? 'bg-accent-100/70' : off ? 'bg-wash/70' : ''}">
								{#if selecting}
									<input
										type="checkbox"
										class="mt-1 size-5 shrink-0 accent-ink xl:mt-0"
										checked={!!picked[item.id]}
										onchange={() => (picked[item.id] = !picked[item.id])}
										aria-label={t('catalog.select.item', { name: item.name })}
									/>
								{/if}
								<div class="grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 xl:gap-x-5 xl:gap-y-2 {cols}">
									<!-- name: first cell everywhere -->
									<div class="flex min-w-0 items-center gap-3">
										{#if item.photo_url}<img
											src={item.photo_url}
											alt=""
											loading="lazy"
											decoding="async"
											class="size-11 shrink-0 rounded-lg bg-surface object-cover ring-1 ring-rule {off ? 'opacity-60' : ''}"
										/>{/if}
										<div class="min-w-0">
											<p class="font-bold break-words {off ? 'text-slate' : ''}">
												{item.name}
												{#if item.is_combo}<span class="ml-1 rounded bg-info-100 px-1.5 py-0.5 align-middle text-xs font-bold text-info">{t('catalog.combo.badge')}</span>{/if}
												{#if off}<span class="ml-1 rounded bg-surface px-1.5 py-0.5 align-middle text-xs font-bold text-slate">{t('catalog.not_on_sale')}</span>{/if}
											</p>
											{#if info}<p class="text-sm break-words text-slate">{info}</p>{/if}
											{#if over}
												<p class="mt-1">
													<span
														class="inline-flex items-center gap-1 rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold text-warning"
														title={t('catalog.cost_vs_target', { cost: percent(over.cost), target: percent(over.target) })}
													>
														{@render warnIcon()}
														{t('catalog.cost_above')}
														<span class="sr-only">({t('catalog.cost_vs_target', { cost: percent(over.cost), target: percent(over.target) })})</span>
													</span>
												</p>
											{/if}
										</div>
									</div>

									<!-- GST and margin: a full-width second line on phones, their own columns on wide screens -->
									<div class="col-span-2 col-start-1 row-start-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate xl:contents">
										<span class="tabular">
											<span class="xl:hidden">{t('catalog.col.gst')}</span>
											<span class="font-semibold text-ink-2">{gstRate(item.tax_bp)}</span>
											<span class="text-xs xl:block">{item.inclusive ? t('catalog.gst_in') : t('catalog.gst_extra')}</span>
										</span>
										{#if canCost}
											<span class="inline-flex items-center gap-1 tabular xl:justify-end {low ? 'font-bold text-warning' : ''}">
												<span class="xl:hidden">{t('catalog.margin')}</span>
												{#if item.margin_pct !== null}
													{#if low}{@render warnIcon()}<span class="sr-only">{t('catalog.margin_low')}</span>{/if}
													{percent(item.margin_pct)}
												{:else}
													—
												{/if}
											</span>
										{/if}
									</div>

									<!-- price: top right on phones -->
									<div class="col-start-2 row-start-1 text-right xl:col-start-auto xl:row-start-auto">
										{#if item.is_open_price && !liveVariants(item).length}
											<span class="text-sm font-semibold text-slate">{t('catalog.open_price')}</span>
										{:else}
											<span class="font-extrabold whitespace-nowrap tabular {off ? 'text-slate' : ''}">{priceText(item)}</span>
										{/if}
									</div>

									<!-- sold out today and edit: a full-width third line on phones -->
									<div class="col-span-2 col-start-1 row-start-3 -mb-1 flex items-center justify-between gap-2 xl:contents">
										<div>
											{#if !off && canSoldOut}
												<button
													type="button"
													role="switch"
													aria-checked={item.sold_out}
													disabled={toggling[item.id]}
													onclick={() => toggleSoldOut(item)}
													class="-ml-1 inline-flex min-h-10 items-center gap-2 rounded-lg px-1 text-xs font-bold whitespace-nowrap transition hover:bg-surface disabled:opacity-50 {item.sold_out ? 'text-warning' : 'text-slate'}"
												>
													<span class="relative h-5 w-9 shrink-0 rounded-full transition {item.sold_out ? 'bg-warning' : 'bg-rule-2'}">
														<span class="absolute top-0.5 left-0.5 size-4 rounded-full bg-paper shadow transition {item.sold_out ? 'translate-x-4' : ''}"></span>
													</span>
													{t('catalog.sold_out_today')}
												</button>
											{:else if !off && item.sold_out}
												<span class="rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold text-warning">{t('catalog.sold_out_today')}</span>
											{/if}
										</div>
										<div class="-mr-2 xl:mr-0 xl:text-right">
											{#if canManage && !selecting}<Button variant="ghost" onclick={() => onedit(item)}>{t('common.edit')}</Button>{/if}
										</div>
									</div>
								</div>
							</li>
						{/each}
					</ul>
				</div>
			</section>
		{/each}
	</div>
{/if}

{#if selecting}
	<BulkBar
		{selected}
		{categories}
		onclear={() => (picked = {})}
		onchanged={(updated, message) => onchanged(updated, message)}
	/>
{/if}
