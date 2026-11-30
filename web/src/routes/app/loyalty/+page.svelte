<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import FeedbackTab from './FeedbackTab.svelte';
	import OverviewTab from './OverviewTab.svelte';
	import ReviewsTab from './ReviewsTab.svelte';
	import RulesTab from './RulesTab.svelte';
	import type { Tab } from './loyalty.ts';

	// Loyalty points (what regulars earn and use), the rules, the shop's Google rating and reviews, and what
	// customers said through the "Rate your visit" link on every bill.
	const canManage = $derived(app.can('loyalty.programs.manage'));
	const canSales = $derived(app.can('reports.sales.view'));
	const canCustomers = $derived(app.can('customers.records.view'));

	const tabs = $derived(
		(
			[
				['overview', canManage || canSales],
				['rules', canManage],
				['reviews', canSales || canCustomers],
				['feedback', canSales || canCustomers]
			] as [Tab, boolean][]
		)
			.filter(([, allowed]) => allowed)
			.map(([key]) => key)
	);

	let chosen = $state<string>(page.url.searchParams.get('tab') ?? '');
	const tab = $derived<Tab | undefined>((tabs as string[]).includes(chosen) ? (chosen as Tab) : tabs[0]);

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
		document.getElementById(`loy-tab-${next}`)?.focus();
	}
</script>

<PageHeader eyebrow={app.session?.tenant.name} title={t('loy.title')} intro={t('loy.intro')} />

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !tab}
	<Notice kind="warning">{t('loy.no_access')}</Notice>
{:else}
	{#if tabs.length > 1}
		<div class="mb-6">
			<div class="flex flex-wrap gap-1 rounded-xl bg-surface p-1 sm:inline-flex" role="tablist" aria-label={t('loy.title')}>
				{#each tabs as key (key)}
					<button
						id="loy-tab-{key}"
						type="button"
						role="tab"
						aria-selected={tab === key}
						aria-controls="loy-panel-{key}"
						tabindex={tab === key ? 0 : -1}
						onclick={() => choose(key)}
						onkeydown={onTabKey}
						class="min-h-10 flex-auto rounded-lg px-3 py-2 text-sm font-bold whitespace-nowrap transition sm:flex-none sm:px-5 {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
					>{t(`loy.tab.${key}`)}</button>
				{/each}
			</div>
		</div>
	{/if}

	<div id="loy-panel-{tab}" role="tabpanel" aria-labelledby={tabs.length > 1 ? `loy-tab-${tab}` : undefined}>
		{#if tab === 'overview'}
			<OverviewTab ongo={choose} />
		{:else if tab === 'rules'}
			<RulesTab />
		{:else if tab === 'reviews'}
			<ReviewsTab />
		{:else}
			<FeedbackTab />
		{/if}
	</div>
{/if}
