<script lang="ts">
	// Stock: what is on hand, what to reorder, purchases, recipes, suppliers, wastage and counts, one tab each.
	// Front-line staff who may only record wastage or count stock see just those two tabs.
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import { readLocal, writeLocal } from '../home/types.ts';
	import CountTab from './CountTab.svelte';
	import type { Purchase, Tab } from './inventory.ts';
	import OverviewTab from './OverviewTab.svelte';
	import PurchasesTab from './PurchasesTab.svelte';
	import RecipesTab from './RecipesTab.svelte';
	import ReorderTab from './ReorderTab.svelte';
	import { StockData } from './stock.svelte.ts';
	import StockTab from './StockTab.svelte';
	import SuppliersTab from './SuppliersTab.svelte';
	import WastageTab from './WastageTab.svelte';

	const LOCATION_KEY = 'eq.inventory.location';
	const ALL: Tab[] = ['overview', 'stock', 'reorder', 'purchases', 'recipes', 'suppliers', 'wastage', 'count'];

	const canView = $derived(app.can('inventory.stock.view'));
	const canManage = $derived(app.can('inventory.stock.manage'));
	const canWaste = $derived(canManage || app.can('inventory.wastage.record'));
	const canCount = $derived(canManage || app.can('inventory.count.do'));

	const tabs = $derived<Tab[]>(canView ? ALL : ALL.filter((k) => (k === 'wastage' && canWaste) || (k === 'count' && canCount)));
	let chosen = $state<string>(page.url.searchParams.get('tab') ?? '');
	const tab = $derived<Tab | undefined>((tabs as string[]).includes(chosen) ? (chosen as Tab) : tabs[0]);

	const title = $derived(
		navLabel(app.session?.nav.flatMap((g) => g.items).find((i) => i.key === 'inventory') ?? { key: 'inventory', label: t('nav.inventory') }, app.template)
	);

	// Stock is counted per place, so this screen always works on one location, remembered on this device.
	const locations = $derived(app.session?.locations ?? []);
	let location = $state(savedLocation());

	function savedLocation(): string {
		const list = app.session?.locations ?? [];
		const saved = readLocal(LOCATION_KEY);
		return list.find((l) => l.id === saved)?.id ?? list[0]?.id ?? '';
	}

	function changeLocation(id: string) {
		location = id;
		writeLocal(LOCATION_KEY, id);
	}

	const data = new StockData();

	/** A draft purchase made from a received order, for the Purchases tab to open. */
	let received = $state<Purchase | null>(null);

	function choose(next: Tab) {
		chosen = next;
		const url = new URL(page.url.href);
		url.searchParams.set('tab', next);
		goto(url, { replace: true, shallow: true });
	}

	function onTabKey(event: KeyboardEvent) {
		if (!tab) return;
		const i = tabs.indexOf(tab);
		const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		event.preventDefault();
		const next = tabs[(i + step + tabs.length) % tabs.length];
		choose(next);
		const el = document.getElementById(`inv-tab-${next}`);
		el?.focus();
		el?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	}

	// A tab opened from a link (?tab=suppliers) may sit off the edge of a phone's tab strip: bring it into view.
	$effect(() => {
		const key = tab;
		if (key) document.getElementById(`inv-tab-${key}`)?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	});

	function openReceived(purchase: Purchase) {
		received = purchase;
		choose('purchases');
	}
</script>

<PageHeader eyebrow={app.session?.tenant.name} {title} intro={canView ? t('inv.intro') : t('inv.intro_staff')}>
	{#snippet actions()}
		{#if locations.length > 1 && tab}
			<label class="sr-only" for="inv-location">{t('inv.location')}</label>
			<select id="inv-location" class="input w-auto max-w-[14rem] py-2 text-sm font-semibold" value={location} onchange={(e) => changeLocation(e.currentTarget.value)}>
				{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
			</select>
		{/if}
	{/snippet}
</PageHeader>

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !tab}
	<Notice kind="warning">{t('inv.no_access')}</Notice>
{:else if !location}
	<Notice kind="warning">{t('inv.no_location')}</Notice>
{:else}
	{#if tabs.length > 1}
		<!-- Eight tabs do not fit a phone: the strip scrolls sideways on its own, the page never does. -->
		<div class="-mx-4 mb-6 flex scroll-px-4 overflow-x-auto px-4 [scrollbar-width:thin] sm:mx-0 sm:scroll-px-0 sm:px-0">
			<div class="flex shrink-0 gap-1 rounded-xl bg-surface p-1" role="tablist" aria-label={title}>
				{#each tabs as key (key)}
					<button
						id="inv-tab-{key}"
						type="button"
						role="tab"
						aria-selected={tab === key}
						aria-controls="inv-panel-{key}"
						tabindex={tab === key ? 0 : -1}
						onclick={() => choose(key)}
						onkeydown={onTabKey}
						class="min-h-10 rounded-lg px-3.5 py-2 text-sm font-bold whitespace-nowrap transition {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
					>{t(`inv.tab.${key}`)}</button>
				{/each}
			</div>
		</div>
	{/if}

	<div id="inv-panel-{tab}" role="tabpanel" aria-labelledby={tabs.length > 1 ? `inv-tab-${tab}` : undefined}>
		{#if tab === 'overview'}
			<OverviewTab {location} onopen={choose} />
		{:else if tab === 'stock'}
			<StockTab {location} {data} />
		{:else if tab === 'reorder'}
			<ReorderTab {location} {data} onreceived={openReceived} />
		{:else if tab === 'purchases'}
			<PurchasesTab {location} {data} bind:focus={received} />
		{:else if tab === 'recipes'}
			<RecipesTab {data} />
		{:else if tab === 'suppliers'}
			<SuppliersTab {data} />
		{:else if tab === 'wastage'}
			<WastageTab {location} {data} />
		{:else}
			<CountTab {location} {data} />
		{/if}
	</div>
{/if}
