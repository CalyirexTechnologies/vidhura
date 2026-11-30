<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import CampaignBuilder from './CampaignBuilder.svelte';
	import CampaignCard from './CampaignCard.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import LoadFailed from './LoadFailed.svelte';
	import { run, sayProblem, type AudienceKey, type Campaign } from './marketing.ts';

	// WhatsApp and email campaigns: drafts waiting to go, and what sent ones brought back. `compose` (from the Overview,
	// the Email list or a link) opens the builder on a group of people.
	let {
		data,
		compose = $bindable(null),
		onemaillist
	}: { data: MarketingData; compose?: AudienceKey | null; onemaillist?: () => void } = $props();

	let list = $state<Campaign[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let building = $state<{ key: number; audience: AudienceKey | null } | null>(null);
	let seq = 0;

	async function load() {
		const res = await run(api.GET('/api/marketing/campaigns/'));
		if (res.data) {
			list = res.data;
			status = 'ready';
		} else {
			problem = sayProblem(res.problem);
			status = 'error';
		}
	}

	onMount(() => {
		load();
		data.loadAudiences();
		data.loadContacts();
	});

	$effect(() => {
		const start = compose;
		if (!start) return;
		untrack(() => {
			building = { key: ++seq, audience: start };
			compose = null;
		});
	});

	function put(c: Campaign) {
		const i = list.findIndex((x) => x.id === c.id);
		if (i === -1) list = [c, ...list];
		else list[i] = c;
	}

	function close() {
		building = null;
		data.loadAudiences(true);
		data.loadContacts(true);
	}
</script>

{#if building}
	{#key building.key}
		<CampaignBuilder {data} start={building.audience} onclose={close} onchanged={put} {onemaillist} />
	{/key}
{:else if status === 'loading' && !list.length}
	<ul class="flex flex-col gap-2" aria-hidden="true">
		{#each [0, 1, 2] as i (i)}<li class="h-32 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></li>{/each}
	</ul>
	<p class="sr-only" role="status">{t('common.loading')}</p>
{:else if status === 'error' && !list.length}
	<LoadFailed message={problem} onretry={() => ((status = 'loading'), load())} />
{:else}
	<div class="mb-5 flex flex-wrap items-end justify-between gap-3">
		<p class="max-w-xl text-sm text-slate">{t('mkt.camp.intro')}</p>
		<Button class="min-h-11" onclick={() => (building = { key: ++seq, audience: null })}>{t('mkt.camp.new')}</Button>
	</div>

	{#if !list.length}
		<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
			<p class="text-slate">{t('mkt.camp.empty')}</p>
			<Button class="min-h-11" onclick={() => (building = { key: ++seq, audience: 'slipping' })}>{t('mkt.ai.bring_back')}</Button>
		</div>
	{:else}
		<!-- Newest first, in one list, so a card stays put (with its "Sent" note) when its status changes. Cards side by
		side share a height. -->
		<div class="grid grid-cols-1 gap-3 lg:grid-cols-2 2xl:grid-cols-3">
			{#each list as c (c.id)}<CampaignCard campaign={c} price={data.price} emailReady={data.emailReady} onchanged={put} />{/each}
		</div>
	{/if}
{/if}
