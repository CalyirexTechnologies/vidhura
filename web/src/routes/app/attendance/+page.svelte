<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import LeaveTab from './LeaveTab.svelte';
	import MeTab from './MeTab.svelte';
	import PayTab from './PayTab.svelte';
	import RotaTab from './RotaTab.svelte';
	import TodayTab from './TodayTab.svelte';

	type Tab = 'me' | 'today' | 'rota' | 'leave' | 'pay';

	const tabs = $derived(
		(
			[
				['me', app.can('people.attendance.clock')],
				['today', app.can('people.attendance.view')],
				['rota', app.can('people.shifts.view') || app.can('people.shifts.manage')],
				['leave', app.can('people.leave.request') || app.can('people.leave.approve')],
				['pay', app.can('people.pay.view')]
			] as [Tab, boolean][]
		)
			.filter(([, allowed]) => allowed)
			.map(([key]) => key)
	);
	// Managers land on the team board; everyone else on their own clock.
	const fallback = $derived<Tab | undefined>(tabs.includes('today') ? 'today' : tabs.includes('me') ? 'me' : tabs[0]);

	let chosen = $state<string>(page.url.searchParams.get('tab') ?? '');
	const tab = $derived<Tab | undefined>((tabs as string[]).includes(chosen) ? (chosen as Tab) : fallback);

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
		document.getElementById(`att-tab-${next}`)?.focus();
	}
</script>

<PageHeader eyebrow={app.session?.tenant.name} title={t('att.title')} intro={t('att.intro')} />

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !tab}
	<Notice kind="warning">{t('att.no_access')}</Notice>
{:else}
	{#if tabs.length > 1}
		<div class="mb-6">
			<div class="grid grid-flow-col gap-1 rounded-xl bg-surface p-1 sm:inline-grid" role="tablist" aria-label={t('att.title')}>
				{#each tabs as key (key)}
					<button
						id="att-tab-{key}"
						type="button"
						role="tab"
						aria-selected={tab === key}
						aria-controls="att-panel-{key}"
						tabindex={tab === key ? 0 : -1}
						onclick={() => choose(key)}
						onkeydown={onTabKey}
						class="min-h-10 rounded-lg px-3 py-2 text-sm font-bold whitespace-nowrap transition sm:px-5 {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
					>{t(`att.tab.${key}`)}</button>
				{/each}
			</div>
		</div>
	{/if}

	<div id="att-panel-{tab}" role="tabpanel" aria-labelledby={tabs.length > 1 ? `att-tab-${tab}` : undefined}>
		{#if tab === 'me'}
			<MeTab />
		{:else if tab === 'today'}
			<TodayTab />
		{:else if tab === 'rota'}
			<RotaTab />
		{:else if tab === 'leave'}
			<LeaveTab />
		{:else}
			<PayTab />
		{/if}
	</div>
{/if}
