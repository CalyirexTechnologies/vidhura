<script lang="ts">
	// Marketing: what campaigns and creators brought in, WhatsApp and email campaigns to people who said yes, the email
	// list (with the menu codes guests scan to join it), Instagram posts written and pictured by the AI, collaborations
	// with local creators, and the offer codes that measure them all.
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import CampaignsTab from './CampaignsTab.svelte';
	import { MarketingData } from './data.svelte.ts';
	import EmailListTab from './EmailListTab.svelte';
	import InfluencersTab from './InfluencersTab.svelte';
	import { AUDIENCES, EMAIL_AUDIENCES, type AudienceKey, type Tab } from './marketing.ts';
	import OffersTab from './OffersTab.svelte';
	import OverviewTab from './OverviewTab.svelte';
	import StudioTab from './StudioTab.svelte';

	const canManage = $derived(app.can('marketing.campaigns.manage'));
	const canOffers = $derived(canManage || app.can('marketing.coupons.manage'));

	const tabs = $derived<Tab[]>(
		(
			[
				['overview', canManage],
				['campaigns', canManage],
				['email', canManage],
				['studio', canManage],
				['influencers', canManage],
				['offers', canOffers]
			] as [Tab, boolean][]
		)
			.filter(([, allowed]) => allowed)
			.map(([key]) => key)
	);
	let chosen = $state<string>(page.url.searchParams.get('tab') ?? '');
	const tab = $derived<Tab | undefined>((tabs as string[]).includes(chosen) ? (chosen as Tab) : tabs[0]);

	const title = $derived(
		navLabel(app.session?.nav.flatMap((g) => g.items).find((i) => i.key === 'marketing') ?? { key: 'marketing', label: t('nav.marketing') }, app.template)
	);

	const data = new MarketingData();

	// A link such as ?tab=campaigns&audience=slipping opens the campaign builder on that group.
	const linked = page.url.searchParams.get('audience');
	let compose = $state<AudienceKey | null>([...AUDIENCES, ...EMAIL_AUDIENCES].includes(linked as AudienceKey) ? (linked as AudienceKey) : null);

	function choose(next: Tab) {
		chosen = next;
		const url = new URL(page.url.href);
		url.searchParams.set('tab', next);
		url.searchParams.delete('audience');
		goto(url, { replace: true, shallow: true });
	}

	/** From the Overview or the Email list: open the campaign builder on a group of people. */
	function startCampaign(audience: AudienceKey) {
		compose = audience;
		choose('campaigns');
	}

	function onTabKey(event: KeyboardEvent) {
		if (!tab) return;
		const i = tabs.indexOf(tab);
		const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		event.preventDefault();
		const next = tabs[(i + step + tabs.length) % tabs.length];
		choose(next);
		const el = document.getElementById(`mkt-tab-${next}`);
		el?.focus();
		el?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	}

	$effect(() => {
		const key = tab;
		if (key) document.getElementById(`mkt-tab-${key}`)?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	});
</script>

<PageHeader eyebrow={app.session?.tenant.name} {title} intro={t('mkt.intro')} />

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !tab}
	<Notice kind="warning">{t('mkt.no_access')}</Notice>
{:else}
	{#if tabs.length > 1}
		<!-- Six tabs do not fit a phone: the strip scrolls sideways on its own, the page never does. -->
		<div class="-mx-4 mb-6 flex scroll-px-4 overflow-x-auto px-4 [scrollbar-width:thin] sm:mx-0 sm:scroll-px-0 sm:px-0">
			<div class="flex shrink-0 gap-1 rounded-xl bg-surface p-1" role="tablist" aria-label={title}>
				{#each tabs as key (key)}
					<button
						id="mkt-tab-{key}"
						type="button"
						role="tab"
						aria-selected={tab === key}
						aria-controls="mkt-panel-{key}"
						tabindex={tab === key ? 0 : -1}
						onclick={() => choose(key)}
						onkeydown={onTabKey}
						class="min-h-11 rounded-lg px-3.5 py-2 text-sm font-bold whitespace-nowrap transition {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
					>{t(`mkt.tab.${key}`)}</button>
				{/each}
			</div>
		</div>
	{/if}

	<!-- Room at the bottom on phones so the last buttons can scroll clear of the floating "Ask Vidhura" button. -->
	<div id="mkt-panel-{tab}" class="pb-20 sm:pb-0" role="tabpanel" aria-labelledby={tabs.length > 1 ? `mkt-tab-${tab}` : undefined}>
		{#if tab === 'overview'}
			<OverviewTab {data} onopen={choose} onstart={startCampaign} />
		{:else if tab === 'campaigns'}
			<CampaignsTab {data} bind:compose onemaillist={() => choose('email')} />
		{:else if tab === 'email'}
			<EmailListTab {data} onstart={startCampaign} />
		{:else if tab === 'studio'}
			<StudioTab {data} />
		{:else if tab === 'influencers'}
			<InfluencersTab {data} />
		{:else}
			<OffersTab {data} />
		{/if}
	</div>
{/if}
