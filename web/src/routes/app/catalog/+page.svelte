<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { i18n, t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { ownWord } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import AddonSheet from './AddonSheet.svelte';
	import AddonsTab from './AddonsTab.svelte';
	import CategoriesTab from './CategoriesTab.svelte';
	import CategorySheet from './CategorySheet.svelte';
	import ImportSheet from './ImportSheet.svelte';
	import ItemSheet from './ItemSheet.svelte';
	import ItemsTab from './ItemsTab.svelte';
	import type { AddonGroup, Category, Item } from './catalog.ts';

	type Tab = 'items' | 'addons' | 'categories';
	const TABS: Tab[] = ['items', 'addons', 'categories'];

	const canView = $derived(app.can('catalog.items.view'));
	const canManage = $derived(app.can('catalog.items.manage'));

	// The business's own word for its catalogue ("Menu", "Services & products"), translated when we have it.
	const vocab = $derived(app.session?.tenant.vocabulary ?? {});
	const title = $derived(
		i18n.lang === 'en'
			? vocab.catalog || t('nav.catalog')
			: ownWord('catalog') || tFirst([`nav.catalog.${app.template}`, 'nav.catalog'], vocab.catalog ?? '')
	);
	const addLabel = $derived(tFirst([`catalog.add.${app.template}`, 'catalog.add'], 'Add'));

	let chosen = $state<string>(page.url.searchParams.get('tab') ?? '');
	const tab = $derived<Tab>((TABS as string[]).includes(chosen) ? (chosen as Tab) : 'items');

	function choose(next: Tab) {
		chosen = next;
		const url = new URL(page.url.href);
		url.searchParams.set('tab', next);
		goto(url, { replace: true, shallow: true });
	}

	function onTabKey(event: KeyboardEvent) {
		const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		event.preventDefault();
		const next = TABS[(TABS.indexOf(tab) + step + TABS.length) % TABS.length];
		choose(next);
		document.getElementById(`cat-tab-${next}`)?.focus();
	}

	let categories = $state<Category[]>([]);
	let items = $state<Item[]>([]);
	let groups = $state<AddonGroup[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let loadError = $state('');
	let groupsLoading = $state(true);
	let notice = $state('');
	// Kept here so the filters survive a tab switch and a new item lands in the chosen category.
	let search = $state('');
	let category = $state('');

	let itemSheet = $state<ReturnType<typeof ItemSheet>>();
	let addonSheet = $state<ReturnType<typeof AddonSheet>>();
	let categorySheet = $state<ReturnType<typeof CategorySheet>>();
	let importSheet = $state<ReturnType<typeof ImportSheet>>();

	async function loadCategories() {
		const res = await api.GET('/api/catalog/categories/').catch(() => null);
		if (res?.data) categories = res.data;
	}

	// Every item, on sale or not; the list filters on the device so search is instant.
	let ticket = 0;
	async function loadItems() {
		const mine = ++ticket;
		refreshing = true;
		const res = await api.GET('/api/catalog/items/', { params: { query: { active: 'all' } } }).catch(() => null);
		if (mine !== ticket) return;
		refreshing = false;
		loading = false;
		if (!res?.data) {
			loadError = t('common.error');
			return;
		}
		loadError = '';
		items = res.data;
	}

	async function loadGroups() {
		const res = await api.GET('/api/catalog/addon-groups/').catch(() => null);
		groupsLoading = false;
		if (res?.data) groups = res.data as AddonGroup[];
	}

	onMount(() => {
		if (canView) Promise.all([loadCategories(), loadItems(), loadGroups()]);
	});

	$effect(() => {
		if (!notice) return;
		const timer = setTimeout(() => (notice = ''), 5000);
		return () => clearTimeout(timer);
	});

	/** Put items the server sent back into the list without reloading everything. */
	function merge(updated: Item[], message = '') {
		const byId = new Map(updated.map((i) => [i.id, i]));
		items = items.map((i) => byId.get(i.id) ?? i);
		if (message) notice = message;
	}

	async function itemSaved(message: string) {
		if (message) notice = message;
		await Promise.all([loadItems(), loadGroups()]);
	}

	async function groupSaved(message: string) {
		notice = message;
		await Promise.all([loadGroups(), loadItems()]);
	}

	async function categorySaved(message: string) {
		notice = message;
		// A category's name and GST setting show on its items.
		await Promise.all([loadCategories(), loadItems()]);
	}

	function addNew() {
		if (tab === 'items') itemSheet?.start(null, category);
		else if (tab === 'addons') addonSheet?.start(null);
		else categorySheet?.start(null);
	}

	const addText = $derived(tab === 'items' ? addLabel : tab === 'addons' ? t('catalog.addon.add') : t('catalog.cat.add'));
</script>

<PageHeader eyebrow={app.session?.tenant.name} {title} intro={t('catalog.intro')}>
	{#snippet actions()}
		{#if canView && canManage}
			<Button variant="secondary" onclick={() => importSheet?.start()}>{tFirst([`catalog.import.button.${app.template}`, 'catalog.import.button'], 'Import')}</Button>
			<Button onclick={addNew}>{addText}</Button>
		{/if}
	{/snippet}
</PageHeader>

{#if !canView}
	<Notice kind="warning">{t('catalog.no_access')}</Notice>
{:else}
	<div class="mb-5">
		<div class="grid grid-flow-col gap-1 rounded-xl bg-surface p-1 sm:inline-grid" role="tablist" aria-label={title}>
			{#each TABS as key (key)}
				<button
					id="cat-tab-{key}"
					type="button"
					role="tab"
					aria-selected={tab === key}
					aria-controls="cat-panel-{key}"
					tabindex={tab === key ? 0 : -1}
					onclick={() => choose(key)}
					onkeydown={onTabKey}
					class="min-h-10 rounded-lg px-3 py-2 text-sm font-bold whitespace-nowrap transition sm:px-5 {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
				>
					{t(`catalog.tab.${key}`)}
				</button>
			{/each}
		</div>
	</div>

	{#if notice}<div class="mb-4"><Notice kind="success">{notice}</Notice></div>{/if}

	<div id="cat-panel-{tab}" role="tabpanel" aria-labelledby="cat-tab-{tab}">
		{#if tab === 'items'}
			<ItemsTab
				{items}
				{categories}
				{groups}
				{loading}
				{refreshing}
				{loadError}
				bind:search
				bind:category
				onretry={loadItems}
				onadd={() => itemSheet?.start(null, category)}
				onedit={(item) => itemSheet?.start(item)}
				onchanged={merge}
			/>
		{:else if tab === 'addons'}
			<AddonsTab {groups} loading={groupsLoading} onadd={() => addonSheet?.start(null)} onedit={(g) => addonSheet?.start(g)} />
		{:else}
			<CategoriesTab {categories} {items} onadd={() => categorySheet?.start(null)} onedit={(c) => categorySheet?.start(c)} />
		{/if}
	</div>

	<ItemSheet bind:this={itemSheet} {categories} {items} {groups} onsaved={itemSaved} />
	<AddonSheet bind:this={addonSheet} {items} {categories} onsaved={groupSaved} />
	<CategorySheet bind:this={categorySheet} {categories} onsaved={categorySaved} />
	{#if canManage}<ImportSheet bind:this={importSheet} onimported={categorySaved} />{/if}
{/if}
