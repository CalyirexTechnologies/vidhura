<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, percent } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import InfluencerSheet from './InfluencerSheet.svelte';
	import LoadFailed from './LoadFailed.svelte';
	import { compact, costLabel, metricsSource, roundRupees, run, sayProblem, timesBack, type CreatorResults, type Influencer } from './marketing.ts';

	// Collaborations with local creators: what each was paid, the code they shared, and what that code brought in.
	let { data }: { data: MarketingData } = $props();

	let list = $state<Influencer[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let sheetOpen = $state(false);
	let sheetId = $state<string | null>(null);

	async function load() {
		const res = await run(api.GET('/api/marketing/influencers/'));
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
		data.loadOffers();
	});

	const results = (i: Influencer) => i.results as unknown as CreatorResults;
	const fees = $derived(list.reduce((s, i) => s + (i.fee_paise ?? 0), 0));
	const revenue = $derived(list.reduce((s, i) => s + (results(i)?.revenue_paise ?? 0), 0));

	function open(id: string | null) {
		sheetId = id;
		sheetOpen = true;
	}

	function put(c: Influencer) {
		const i = list.findIndex((x) => x.id === c.id);
		if (i === -1) list = [c, ...list];
		else list[i] = c;
	}

	const badge = { planned: 'bg-info-100 text-info', posted: 'bg-warning-100 text-warning', done: 'bg-success-100 text-success' };
</script>

{#if status === 'loading' && !list.length}
	<ul class="flex flex-col gap-2" aria-hidden="true">
		{#each [0, 1, 2] as i (i)}<li class="h-28 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></li>{/each}
	</ul>
	<p class="sr-only" role="status">{t('common.loading')}</p>
{:else if status === 'error' && !list.length}
	<LoadFailed message={problem} onretry={() => ((status = 'loading'), load())} />
{:else}
	<div class="mb-4 flex flex-wrap items-end justify-between gap-3">
		<div class="flex flex-wrap gap-x-8 gap-y-2">
			<div>
				<p class="text-sm font-semibold text-slate">{t('mkt.inf.paid')}</p>
				<p class="text-2xl font-extrabold tabular">{roundRupees(fees)}</p>
			</div>
			<div>
				<p class="text-sm font-semibold text-slate">{t('mkt.tile.brought')}</p>
				<p class="text-2xl font-extrabold tabular">{roundRupees(revenue)}</p>
			</div>
			<div>
				<p class="text-sm font-semibold text-slate">{t('mkt.tile.return')}</p>
				<p class="text-2xl font-extrabold tabular">{timesBack(fees ? revenue / fees : null)}</p>
			</div>
		</div>
		<Button onclick={() => open(null)}>{t('mkt.inf.add')}</Button>
	</div>
	<div class="mb-5"><Notice kind="info">{t('mkt.inf.hint')}</Notice></div>

	{#if !list.length}
		<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
			<p class="text-slate">{t('mkt.inf.empty')}</p>
			<Button onclick={() => open(null)}>{t('mkt.inf.add_first')}</Button>
		</div>
	{:else}
		<!-- One creator per row: the reach strip needs the width to read across. -->
		<ul class="grid grid-cols-1 gap-3">
			{#each list as c (c.id)}
				{@const r = results(c)}
				<li>
					<button type="button" class="flex w-full flex-col gap-3 rounded-2xl bg-paper p-4 text-left ring-1 ring-rule transition hover:ring-rule-2" onclick={() => open(c.id)}>
						<span class="flex w-full items-start justify-between gap-3">
							<span class="min-w-0">
								<span class="block truncate font-extrabold">{c.name}</span>
								<span class="block text-sm text-slate">
									{[c.handle, t(`mkt.inf.platform.${c.platform ?? 'instagram'}`), c.followers ? t('mkt.inf.followers_n', { n: formatNumber(c.followers) }) : ''].filter(Boolean).join(' · ')}
								</span>
							</span>
							<span class="shrink-0 rounded-full px-2.5 py-0.5 text-xs font-bold {badge[c.status ?? 'planned']}">{t(`mkt.inf.status.${c.status ?? 'planned'}`)}</span>
						</span>
						<dl class="grid w-full grid-cols-2 gap-x-3 gap-y-2 rounded-xl bg-wash p-3 text-sm sm:grid-cols-4">
							<div>
								<dt class="text-xs text-slate">{t('mkt.inf.fee')}</dt>
								<dd class="font-extrabold tabular">{roundRupees(c.fee_paise)}</dd>
							</div>
							<div class="min-w-0">
								<dt class="text-xs text-slate">{t('mkt.inf.code')}</dt>
								<dd class="font-extrabold tracking-wider [overflow-wrap:anywhere]">{c.offer_code || '—'}</dd>
							</div>
							<div>
								<dt class="text-xs text-slate">{t('mkt.res.visits')}</dt>
								<dd class="font-extrabold tabular">{formatNumber(r?.visits ?? 0)}</dd>
							</div>
							<div>
								<dt class="text-xs text-slate">{t('mkt.res.brought')}</dt>
								<dd class="font-extrabold tabular">{roundRupees(r?.revenue_paise)}</dd>
							</div>
						</dl>
						<!-- What the post reached and what that cost: the numbers to compare creators by. -->
						<dl class="grid w-full grid-cols-3 gap-x-3 gap-y-2 rounded-xl px-3 py-2.5 text-sm ring-1 ring-rule sm:grid-cols-6" aria-label={t('mkt.m.strip')}>
							<div>
								<dt class="text-xs text-slate">{t('mkt.m.views')}</dt>
								<dd class="font-bold tabular">{compact(c.views ?? r?.views)}</dd>
							</div>
							<div>
								<dt class="text-xs text-slate">{t('mkt.m.reach')}</dt>
								<dd class="font-bold tabular">{compact(c.reach ?? r?.reach)}</dd>
							</div>
							<div>
								<dt class="text-xs text-slate">{t('mkt.m.engagement')}</dt>
								<dd class="font-bold tabular">{r?.engagement_pct != null ? percent(r.engagement_pct) : '—'}</dd>
							</div>
							<div>
								<dt class="text-xs text-slate">{t('mkt.m.per_1000')}</dt>
								<dd class="font-bold tabular">{costLabel(r?.cost_per_1000_views_paise)}</dd>
							</div>
							<div>
								<dt class="text-xs text-slate">{t('mkt.m.per_visit')}</dt>
								<dd class="font-bold tabular">{costLabel(r?.cost_per_visit_paise)}</dd>
							</div>
							<div>
								<dt class="text-xs text-slate">{t('mkt.res.return')}</dt>
								<dd class="font-bold tabular">{timesBack(r?.return_x)}</dd>
							</div>
						</dl>
						<span class="text-xs text-slate">
							{[
								metricsSource(c.metrics_source, c.metrics_at) || (c.status !== 'planned' ? t('mkt.m.none') : ''),
								c.offer_code ? '' : t('mkt.inf.no_code')
							]
								.filter(Boolean)
								.join(' ')}
						</span>
					</button>
				</li>
			{/each}
		</ul>
	{/if}
{/if}

<InfluencerSheet bind:open={sheetOpen} collab={sheetId ? (list.find((c) => c.id === sheetId) ?? null) : null} {data} onsaved={put} />
