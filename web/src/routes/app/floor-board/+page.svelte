<script lang="ts">
	// Tables: floors at the top, the tables on each floor, and the seats at each table. Tap a table to seat guests,
	// take the order, move or join tables, see them off and clean up. Salons see the same board without floors.
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import { readLocal, writeLocal } from '../home/types.ts';
	import FloorForm from './FloorForm.svelte';
	import { call, groupKey, guestsText, kindText, mainKind, problem, suggestName, type Board, type Group, type Person, type Resource, type Table } from './floor.ts';
	import TableCard from './TableCard.svelte';
	import TableForm from './TableForm.svelte';
	import TableSheet from './TableSheet.svelte';

	const LOCATION_KEY = 'eq.floor.location';
	const POLL_MS = 25_000;

	const canView = $derived(app.can('resources.status.view'));
	const canMark = $derived(app.can('resources.turnover.mark'));
	const canOverride = $derived(app.can('resources.turnover.override'));
	const canSetup = $derived(app.can('resources.setup.manage'));
	const canSell = $derived(app.can('sales.checkout.use'));
	const title = $derived(
		navLabel(app.session?.nav.flatMap((g) => g.items).find((i) => i.key === 'floor_board') ?? { key: 'floor_board', label: '' }, app.template)
	);

	// One place at a time; the till's place is the natural first choice.
	const locations = $derived(app.session?.locations ?? []);
	let location = $state(savedLocation());

	function savedLocation(): string {
		const list = app.session?.locations ?? [];
		const saved = readLocal(LOCATION_KEY) ?? readLocal('eq.sell.location');
		return list.find((l) => l.id === saved)?.id ?? list[0]?.id ?? '';
	}

	function changeLocation(id: string) {
		location = id;
		writeLocal(LOCATION_KEY, id);
		board = null;
		chosen = '';
		load();
		loadStaff();
		if (setup) loadResources();
	}

	// ---- the board -------------------------------------------------------------------------------------------------
	let board = $state<Board | null>(null);
	let loadError = $state('');
	let stale = $state(false);
	let loadedAt = $state(Date.now());
	let now = $state(Date.now());
	const drift = $derived(Math.max(0, Math.floor((now - loadedAt) / 1000)));

	const groups = $derived(board?.floors ?? []);
	const floors = $derived(groups.filter((g) => g.id));
	const allTables = $derived(groups.flatMap((g) => g.tables));
	const kind = $derived(mainKind(allTables));

	let loading = false;
	async function load() {
		const loc = location;
		if (!loc || loading) return;
		loading = true;
		const res = await call(api.GET('/api/resources/board/', { params: { query: { location: loc } } }));
		loading = false;
		if (loc !== location) return;
		if (!res.data) {
			// A missed refresh while the board is up is only a quiet note; the next one usually works.
			if (board && (!res.status || res.status >= 500)) stale = true;
			else loadError = problem(res);
			return;
		}
		board = res.data;
		loadError = '';
		stale = false;
		loadedAt = now = Date.now();
	}

	/** After an action: wait for any refresh already running, then load again so the screen shows the result. */
	async function reload() {
		while (loading) await new Promise((r) => setTimeout(r, 50));
		await load();
		if (setup) await loadResources();
	}

	// Who can be picked as the waiter (needs the till permission; without it the picker is simply not shown).
	let staff = $state<Person[]>([]);
	async function loadStaff() {
		const loc = location;
		if (!loc || !canSell || !canMark) return;
		const res = await call(api.GET('/api/sales/staff/', { params: { query: { location: loc } } }));
		if (loc === location) staff = res.data ?? [];
	}

	onMount(() => {
		load();
		loadStaff();
		const poll = setInterval(() => {
			if (!document.hidden) load();
		}, POLL_MS);
		const clock = setInterval(() => (now = Date.now()), 15_000);
		const onVisible = () => {
			if (!document.hidden) load();
		};
		document.addEventListener('visibilitychange', onVisible);
		return () => {
			clearInterval(poll);
			clearInterval(clock);
			document.removeEventListener('visibilitychange', onVisible);
		};
	});

	// ---- floors: one tab each, remembered in ?floor= ---------------------------------------------------------------
	let setup = $state(false); // set-up mode: tap a table to change it, add tables and floors
	// page.url keeps the address from before a shallow update, so read the shallow one when there is one.
	const here = () => page.shallow?.url ?? page.url;
	let chosen = $state(here().searchParams.get('floor') ?? '');
	const current = $derived<Group | undefined>(groups.find((g) => groupKey(g) === chosen) ?? groups[0]);
	const showTabs = $derived(floors.length > 0 || (setup && groups.length > 0));

	function labelOf(g: Group): string {
		if (g.id) return g.name;
		return groups.length <= 1 ? title : kindText('floor.other', kind);
	}

	function summary(g: Group): string {
		if (!g.tables.length) return t('floor.no_tables_yet');
		// "3 of 6 tables free" when they are all tables; plain "3 of 6 free" for a mix of chairs, stations and rooms.
		const kinds = new Set(g.tables.map((x) => x.kind));
		const counts = { free: formatNumber(g.free), total: formatNumber(g.tables.length) };
		const parts = [kinds.size === 1 ? kindText('floor.free_of', g.tables[0].kind, counts) : t('floor.free_of', counts)];
		if (g.guests) parts.push(guestsText(g.guests));
		if (g.open_bills_paise) parts.push(t('floor.running', { amount: rupees(g.open_bills_paise) }));
		return parts.join(' · ');
	}

	function choose(key: string) {
		chosen = key;
		const url = new URL(here().href);
		url.searchParams.set('floor', key);
		goto(url, { replace: true, shallow: true });
	}

	function onTabKey(event: KeyboardEvent) {
		if (!current) return;
		const keys = groups.map(groupKey);
		const i = keys.indexOf(groupKey(current));
		const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		event.preventDefault();
		const next = keys[(i + step + keys.length) % keys.length];
		choose(next);
		const el = document.getElementById(`floor-tab-${next}`);
		el?.focus();
		el?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	}

	// ---- a table's sheet -------------------------------------------------------------------------------------------
	let openId = $state<string | null>(null);
	let tableOpen = $state(false);
	const openTable = $derived<Table | null>(openId ? (allTables.find((x) => x.id === openId) ?? null) : null);

	function tap(table: Table) {
		if (setup) return editTable(table);
		openId = table.id;
		tableOpen = true;
	}

	// ---- set up: tables and floors ---------------------------------------------------------------------------------
	let resources = $state<Resource[]>([]);
	let formOpen = $state(false);
	let editing = $state<Resource | null>(null);
	let floorOpen = $state(false);
	let floorEditing = $state<Group | null>(null);
	let setupError = $state('');

	async function loadResources() {
		const loc = location;
		const res = await call(api.GET('/api/resources/', { params: { query: { location: loc } } }));
		if (loc !== location) return;
		if (res.data) resources = res.data;
		else setupError = problem(res);
	}

	function toggleSetup() {
		setup = !setup;
		setupError = '';
		if (setup) loadResources();
	}

	async function editTable(table: Table) {
		setupError = '';
		if (!resources.some((r) => r.id === table.id)) await loadResources();
		editing = resources.find((r) => r.id === table.id) ?? null;
		if (editing) formOpen = true;
	}

	function addTable() {
		editing = null;
		formOpen = true;
	}

	function addFloor() {
		floorEditing = null;
		floorOpen = true;
	}

	function editFloor(g: Group) {
		floorEditing = g;
		floorOpen = true;
	}

	async function floorSaved(id: string) {
		await reload();
		choose(id);
	}

	async function floorRemoved() {
		await reload();
		choose(groups[0] ? groupKey(groups[0]) : '');
	}

	const nextPosition = $derived(resources.reduce((max, r) => Math.max(max, r.position ?? 0), allTables.length) + 1);
	const suggested = $derived(suggestName(kind, allTables.map((x) => x.name)));

	const tab = (on: boolean) =>
		`inline-flex min-h-11 items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-bold whitespace-nowrap transition ${on ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}`;
</script>

<PageHeader eyebrow={app.session?.tenant.name} {title} intro={t('floor.intro')}>
	{#snippet actions()}
		{#if locations.length > 1}
			<label class="sr-only" for="floor-location">{t('floor.location')}</label>
			<select id="floor-location" class="input min-h-11 w-auto max-w-[14rem] py-2 text-sm font-semibold" value={location} onchange={(e) => changeLocation(e.currentTarget.value)}>
				{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
			</select>
		{/if}
		{#if canSetup && canView}
			<Button variant={setup ? 'primary' : 'secondary'} class="min-h-11" onclick={toggleSetup}>
				{#if !setup}
					<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M13.6 3.2a2 2 0 0 1 2.8 2.8l-.8.8-2.8-2.8.8-.8Zm-1.9 1.9 2.8 2.8-7.7 7.7-3.3.6.6-3.3 7.6-7.8Z" /></svg>
				{/if}
				{setup ? t('floor.setup_done') : t('floor.set_up')}
			</Button>
		{/if}
	{/snippet}
</PageHeader>

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !canView}
	<Notice kind="warning">{t('floor.no_access')}</Notice>
{:else if !location}
	<Notice kind="warning">{t('floor.no_location')}</Notice>
{:else}
	{#if loadError}
		<div class="mb-4 flex flex-col gap-2">
			<Notice kind="danger">{loadError}</Notice>
			<div><Button variant="secondary" class="min-h-11" onclick={load}>{t('common.retry')}</Button></div>
		</div>
	{/if}
	{#if setupError}<div class="mb-4"><Notice kind="danger">{setupError}</Notice></div>{/if}

	{#if !board}
		{#if !loadError}
			<ul class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4" aria-label={t('common.loading')}>
				{#each Array.from({ length: 6 }, (_, i) => i) as i (i)}<li class="h-40 animate-pulse rounded-2xl bg-surface"></li>{/each}
			</ul>
		{/if}
	{:else}
		{#if showTabs || (setup && canSetup)}
			<!-- Many floors do not fit a phone: the strip scrolls sideways on its own, the page never does. -->
			<div class="-mx-4 mb-4 flex items-center gap-2 overflow-x-auto px-4 [scrollbar-width:thin] sm:mx-0 sm:px-0">
				{#if groups.length}
					<div class="flex shrink-0 gap-1 rounded-xl bg-surface p-1" role="tablist" aria-label={t('floor.floors')}>
						{#each groups as g (groupKey(g))}
							{@const on = current && groupKey(current) === groupKey(g)}
							<button
								id="floor-tab-{groupKey(g)}"
								type="button"
								role="tab"
								aria-selected={on}
								aria-controls="floor-panel"
								tabindex={on ? 0 : -1}
								class={tab(!!on)}
								onclick={() => choose(groupKey(g))}
								onkeydown={onTabKey}
							>
								{labelOf(g)}
								<span class="rounded-full px-1.5 text-xs leading-5 font-extrabold tabular {g.free ? 'bg-success-100 text-success' : 'bg-rule text-slate'}"
									>{t('floor.free_count', { count: formatNumber(g.free) })}</span
								>
							</button>
						{/each}
					</div>
				{/if}
				{#if canSetup}
					<button
						type="button"
						class="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-xl border border-dashed border-rule-2 px-3.5 text-sm font-bold text-ink-2 transition hover:bg-paper hover:text-ink"
						onclick={addFloor}
					>
						<span aria-hidden="true" class="text-base leading-none">+</span>{t('floor.add_floor')}
					</button>
				{/if}
			</div>
		{/if}

		{#if current}
			<div id="floor-panel" role={showTabs ? 'tabpanel' : undefined} aria-labelledby={showTabs ? `floor-tab-${groupKey(current)}` : undefined}>
				<div class="mb-4 flex min-h-11 flex-wrap items-center justify-between gap-x-4 gap-y-2">
					<p class="text-sm font-semibold text-ink-2 tabular" aria-live="polite">
						{summary(current)}
						{#if stale}<span class="ml-2 font-semibold text-warning">{t('floor.retrying')}</span>{/if}
					</p>
					{#if canSetup && current.id}
						<Button variant="ghost" class="min-h-11" onclick={() => current && editFloor(current)}>
							<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M13.6 3.2a2 2 0 0 1 2.8 2.8l-.8.8-2.8-2.8.8-.8Zm-1.9 1.9 2.8 2.8-7.7 7.7-3.3.6.6-3.3 7.6-7.8Z" /></svg>
							{t('floor.edit_floor_named', { name: current.name })}
						</Button>
					{/if}
				</div>

				{#if setup}<div class="mb-4"><Notice kind="info">{t('floor.setup_hint')}</Notice></div>{/if}

				{#if current.tables.length || setup}
					<ul class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
						{#each current.tables as table (table.id)}
							<li>
								<TableCard {table} {drift} {setup} onclick={canMark || setup ? () => tap(table) : undefined} />
							</li>
						{/each}
						{#if setup}
							<li>
								<button
									type="button"
									class="flex h-full min-h-40 w-full flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-rule-2 p-4 text-sm font-bold text-ink-2 transition hover:border-ink-2 hover:bg-paper hover:text-ink active:scale-[0.98]"
									onclick={addTable}
								>
									<span class="grid size-10 place-items-center rounded-full bg-surface text-2xl leading-none" aria-hidden="true">+</span>
									{kindText('floor.add_kind', kind)}
								</button>
							</li>
						{/if}
					</ul>
				{:else}
					<div class="rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
						<p class="text-slate">{t('floor.empty_floor', { name: labelOf(current) })}</p>
						{#if canSetup}<div class="mt-4"><Button variant="secondary" onclick={addTable}>{kindText('floor.add_kind', kind)}</Button></div>{/if}
					</div>
				{/if}
			</div>
		{:else}
			<div class="rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
				<p class="text-slate">{t('floor.empty')}</p>
				{#if canSetup}<div class="mt-4"><Button onclick={addTable}>{kindText('floor.add_kind', kind)}</Button></div>{/if}
			</div>
		{/if}
	{/if}
{/if}

<TableSheet
	bind:open={tableOpen}
	table={openTable}
	{groups}
	{staff}
	{canOverride}
	{canSell}
	{drift}
	{labelOf}
	onchanged={reload}
	onopen={(id) => (openId = id)}
	{location}
/>

<TableForm
	bind:open={formOpen}
	resource={editing}
	{location}
	{floors}
	floor={current?.id ?? null}
	{kind}
	{suggested}
	position={nextPosition}
	onsaved={reload}
/>

<FloorForm bind:open={floorOpen} floor={floorEditing} {location} position={floors.length + 1} onsaved={floorSaved} onremoved={floorRemoved} />
