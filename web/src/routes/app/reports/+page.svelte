<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import CaPack from './CaPack.svelte';
	import DayReport from './DayReport.svelte';
	import GstReport from './GstReport.svelte';
	import MoneyReport from './MoneyReport.svelte';
	import HoursReport from './HoursReport.svelte';
	import ProfitReport from './ProfitReport.svelte';
	import RangeReport from './RangeReport.svelte';
	import StaffReport from './StaffReport.svelte';
	import TablesReport from './TablesReport.svelte';
	import UnsoldReport from './UnsoldReport.svelte';
	import { shiftDate, today } from './report.ts';

	type Tab = 'day' | 'range' | 'hours' | 'profit' | 'unsold' | 'staff' | 'tables' | 'gst' | 'ca' | 'money';

	const canView = $derived(app.can('reports.sales.view'));
	// Selling first (today, over time, when), then what sells and who sells it, then tax, the CA's pack and money checks.
	const canCa = $derived(app.can('reports.data.export') || app.can('money.profit.view'));
	const tabs = $derived<Tab[]>(
		(['day', 'range', 'hours', 'profit', 'unsold', 'staff', 'tables', 'gst', 'ca', 'money'] as Tab[]).filter(
			(k) =>
				(k !== 'profit' || app.can('money.profit.view')) && (k !== 'ca' || canCa) && (k !== 'tables' || app.can('tables.floor.use'))
		)
	);
	const locations = $derived(app.session?.locations ?? []);

	let chosen = $state<string>(page.url.searchParams.get('tab') ?? 'day');
	const tab = $derived<Tab>((tabs as string[]).includes(chosen) ? (chosen as Tab) : 'day');
	let location = $state('');
	let date = $state(today()); // shared by Today and Money check
	let start = $state(shiftDate(today(), -29)); // shared by Sales by day and Team sales: the last 30 days
	let end = $state(today());

	function choose(next: Tab) {
		chosen = next;
		const url = new URL(page.url.href);
		url.searchParams.set('tab', next);
		goto(url, { replace: true, shallow: true });
	}

	function onTabKey(event: KeyboardEvent) {
		const i = tabs.indexOf(tab);
		const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		event.preventDefault();
		const next = tabs[(i + step + tabs.length) % tabs.length];
		choose(next);
		document.getElementById(`tab-${next}`)?.focus();
	}
</script>

<PageHeader eyebrow={app.session?.tenant.name} title={t('reports.title')} intro={t('reports.intro')}>
	{#snippet actions()}
		{#if canView && locations.length > 1}
			<label class="sr-only" for="report-location">{t('reports.location')}</label>
			<select id="report-location" class="input w-auto py-2 text-sm font-semibold" bind:value={location}>
				<option value="">{t('common.all_locations')}</option>
				{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
			</select>
		{/if}
	{/snippet}
</PageHeader>

{#if !canView}
	<Notice kind="warning">{t('reports.no_access')}</Notice>
{:else}
	<div class="mb-6 overflow-x-auto">
		<div class="inline-flex gap-1 rounded-xl bg-surface p-1" role="tablist" aria-label={t('reports.title')}>
			{#each tabs as key (key)}
				<button
					id="tab-{key}"
					type="button"
					role="tab"
					aria-selected={tab === key}
					aria-controls="panel-{key}"
					tabindex={tab === key ? 0 : -1}
					onclick={() => choose(key)}
					onkeydown={onTabKey}
					class="rounded-lg px-3.5 py-2 text-sm font-bold whitespace-nowrap transition {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
				>{t(`reports.tab.${key}`)}</button>
			{/each}
		</div>
	</div>

	<div id="panel-{tab}" role="tabpanel" aria-labelledby="tab-{tab}">
		{#if tab === 'day'}
			<DayReport bind:date {location} />
		{:else if tab === 'profit'}
			<ProfitReport {location} />
		{:else if tab === 'range'}
			<RangeReport bind:start bind:end {location} />
		{:else if tab === 'hours'}
			<HoursReport {location} />
		{:else if tab === 'unsold'}
			<UnsoldReport {location} />
		{:else if tab === 'staff'}
			<StaffReport bind:start bind:end {location} />
		{:else if tab === 'tables'}
			<TablesReport bind:start bind:end {location} />
		{:else if tab === 'gst'}
			<GstReport {location} />
		{:else if tab === 'ca'}
			<CaPack {location} />
		{:else}
			<MoneyReport bind:date {location} />
		{/if}
	</div>
{/if}
