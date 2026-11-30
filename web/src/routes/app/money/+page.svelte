<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import ApprovalsTab from './ApprovalsTab.svelte';
	import ClaimsTab from './ClaimsTab.svelte';
	import ExpensesTab from './ExpensesTab.svelte';
	import PettyTab from './PettyTab.svelte';
	import ProfitTab from './ProfitTab.svelte';
	import RecurringTab from './RecurringTab.svelte';
	import { call, thisMonth } from './money.ts';

	type Tab = 'expenses' | 'claims' | 'approvals' | 'petty' | 'recurring' | 'profit';

	const canView = $derived(app.can('money.expenses.view'));
	const canManage = $derived(app.can('money.expenses.manage'));
	const canApprove = $derived(app.can('money.expenses.approve'));
	const canClaim = $derived(app.can('money.claims.submit'));
	const canProfit = $derived(app.can('money.profit.view'));

	const tabs = $derived(
		(
			[
				['expenses', canView],
				// people who only claim see their own claims; everyone else finds claims under Expenses
				['claims', canClaim && !canView],
				['approvals', canApprove],
				['petty', canManage],
				['recurring', canView],
				['profit', canProfit]
			] as [Tab, boolean][]
		)
			.filter(([, allowed]) => allowed)
			.map(([key]) => key)
	);

	let chosen = $state<string>(page.url.searchParams.get('tab') ?? '');
	const tab = $derived<Tab | undefined>((tabs as string[]).includes(chosen) ? (chosen as Tab) : tabs[0]);

	const locations = $derived(app.session?.locations ?? []);
	let location = $state('');
	let month = $state(thisMonth()); // shared by Expenses and Profit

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
		document.getElementById(`money-tab-${next}`)?.focus();
	}

	// How many expenses wait for a yes or no, shown on the Approvals tab.
	let waiting = $state(0);
	async function countWaiting() {
		if (!canApprove) return;
		const res = await call(api.GET('/api/money/expenses/', { params: { query: { status: 'pending' } } }));
		if (res.data) waiting = res.data.length;
	}
	$effect(() => {
		if (app.session) countWaiting();
	});
</script>

<PageHeader eyebrow={app.session?.tenant.name} title={t('money.title')} intro={tab === 'claims' ? t('money.claims.intro') : t('money.intro')}>
	{#snippet actions()}
		{#if tab && tab !== 'claims' && locations.length > 1}
			<label class="sr-only" for="money-location">{t('money.location')}</label>
			<select id="money-location" class="input w-auto max-w-[14rem] py-2 text-sm font-semibold" bind:value={location}>
				<option value="">{t('common.all_locations')}</option>
				{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
			</select>
		{/if}
	{/snippet}
</PageHeader>

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !tab}
	<Notice kind="warning">{t('money.no_access')}</Notice>
{:else}
	{#if tabs.length > 1}
		<div class="mb-6">
			<div class="flex flex-wrap gap-1 rounded-xl bg-surface p-1 sm:inline-flex" role="tablist" aria-label={t('money.title')}>
				{#each tabs as key (key)}
					<button
						id="money-tab-{key}"
						type="button"
						role="tab"
						aria-selected={tab === key}
						aria-controls="money-panel-{key}"
						tabindex={tab === key ? 0 : -1}
						onclick={() => choose(key)}
						onkeydown={onTabKey}
						class="inline-flex min-h-10 flex-auto items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-sm font-bold whitespace-nowrap transition sm:flex-none sm:px-4 {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
					>
						{t(`money.tab.${key}`)}
						{#if key === 'approvals' && waiting}
							<span class="rounded-full bg-accent px-1.5 text-xs leading-5 font-extrabold text-paper tabular" aria-label={t('money.waiting_n', { count: waiting })}>{formatNumber(waiting)}</span>
						{/if}
					</button>
				{/each}
			</div>
		</div>
	{/if}

	<div id="money-panel-{tab}" role="tabpanel" aria-labelledby={tabs.length > 1 ? `money-tab-${tab}` : undefined}>
		{#if tab === 'expenses'}
			<ExpensesTab {location} bind:month onchange={countWaiting} />
		{:else if tab === 'claims'}
			<ClaimsTab {location} />
		{:else if tab === 'approvals'}
			<ApprovalsTab {location} onchange={countWaiting} />
		{:else if tab === 'petty'}
			<PettyTab {location} onchange={countWaiting} />
		{:else if tab === 'recurring'}
			<RecurringTab {location} onchange={countWaiting} />
		{:else}
			<ProfitTab {location} bind:month ongo={choose} />
		{/if}
	</div>
{/if}
