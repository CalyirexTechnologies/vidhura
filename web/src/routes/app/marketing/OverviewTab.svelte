<script lang="ts">
	import { onMount } from 'svelte';
	import MarkWatermark from '#lib/ui/MarkWatermark.svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import LoadFailed from './LoadFailed.svelte';
	import {
		audienceHint,
		audienceLabel,
		cameBack,
		compact,
		costLabel,
		countingLabel,
		dateLabel,
		peopleLabel,
		roundRupees,
		run,
		sayProblem,
		timesBack,
		visitsLabel,
		type AudienceKey,
		type Overview,
		type Tab
	} from './marketing.ts';

	// What marketing brought in, in plain words and in the AI's red (spec §17.3), written from the overview numbers on
	// the device: no AI call. Under it, spend, revenue and return, recent campaigns and creators, and who can be messaged.
	let { data, onopen, onstart }: { data: MarketingData; onopen: (tab: Tab) => void; onstart: (audience: AudienceKey) => void } = $props();

	let view = $state<Overview | null>(null);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');

	async function load() {
		status = 'loading';
		const res = await run(api.GET('/api/marketing/overview/'));
		if (res.data) {
			view = res.data as unknown as Overview;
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

	const slipping = $derived(view?.audiences.find((a) => a.key === 'slipping')?.count ?? 0);
	const optedIn = $derived(view?.audiences[0]?.opted_in ?? 0);
	const customers = $derived(view?.audiences[0]?.customers ?? 0);

	/** What matters, best news first, in short sentences. */
	const summary = $derived.by(() => {
		if (!view) return [] as string[];
		const out: string[] = [];
		const sent = view.campaigns;
		if (sent.length) {
			// Only the people who got a message count; the cost is messages plus the discount the code gave.
			const came = sent.reduce((s, c) => s + (c.came_back ?? 0), 0);
			const revenue = sent.reduce((s, c) => s + c.revenue_paise, 0);
			const cost = sent.reduce((s, c) => s + (c.total_cost_paise ?? c.cost_paise), 0);
			const people = sent.reduce((s, c) => s + c.sent, 0);
			if (came) {
				out.push(t('mkt.ai.came_back', { came: formatNumber(came), people: peopleLabel(people), revenue: roundRupees(revenue), cost: rupees(cost) }));
				// A multiplier on a few paise means nothing; like the server, say it only from ₹100 spent.
				if (cost >= 10_000) out.push(t('mkt.ai.came_back_x', { x: timesBack(revenue / cost) }));
			} else {
				out.push(t('mkt.ai.campaigns_none', { people: peopleLabel(people) }));
			}
		}
		const best = [...view.influencers].filter((i) => i.revenue_paise > 0).sort((a, b) => b.revenue_paise - a.revenue_paise)[0];
		if (best) {
			const who = best.handle || best.name;
			out.push(
				best.fee_paise
					? t('mkt.ai.creator', { who, revenue: roundRupees(best.revenue_paise), fee: roundRupees(best.fee_paise) })
					: t('mkt.ai.creator_free', { who, revenue: roundRupees(best.revenue_paise) })
			);
		} else if (view.influencers.length) {
			out.push(t('mkt.ai.creator_none'));
		}
		const priced = view.influencers
			.flatMap((i) => (i.cost_per_1000_views_paise == null ? [] : [{ who: i.handle || i.name, cost: i.cost_per_1000_views_paise }]))
			.sort((a, b) => a.cost - b.cost);
		if (priced.length) {
			const args = { who: priced[0].who, amount: roundRupees(priced[0].cost) };
			out.push(priced.length > 1 ? t('mkt.ai.cheapest', args) : t('mkt.ai.per_1000', args));
		}
		if (slipping) out.push(slipping === 1 ? t('mkt.ai.slipping_one') : t('mkt.ai.slipping', { n: formatNumber(slipping) }));
		if (!out.length) out.push(optedIn ? t('mkt.ai.start') : t('mkt.ai.no_optins'));
		return out;
	});

	// Creators side by side: cheapest per 1,000 views or per visit first, or the best return first.
	type Creator = Overview['influencers'][number];
	type Sort = 'per_1000' | 'per_visit' | 'return';
	const SORTS: Sort[] = ['per_1000', 'per_visit', 'return'];
	let sort = $state<Sort>('per_1000');

	function metric(c: Creator, s: Sort): number | null {
		if (s === 'per_1000') return c.cost_per_1000_views_paise ?? null;
		if (s === 'per_visit') return c.cost_per_visit_paise ?? null;
		return c.return_x ?? null;
	}

	const creators = $derived.by(() => {
		const list = [...(view?.influencers ?? [])];
		const dir = sort === 'return' ? -1 : 1;
		return list.sort((a, b) => {
			const x = metric(a, sort);
			const y = metric(b, sort);
			if (x === null || y === null) return x === null ? (y === null ? 0 : 1) : -1;
			return (x - y) * dir;
		});
	});
	/** Worth a "Best value" badge only when at least two creators can be compared on this. */
	const best = $derived(creators.filter((c) => metric(c, sort) !== null).length > 1);

	const tile = 'flex min-h-24 flex-col justify-between gap-2 rounded-2xl bg-paper p-4 text-left ring-1 ring-rule transition hover:ring-rule-2';
</script>

{#snippet chevron()}
	<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
		><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
	>
{/snippet}

{#if status === 'error' && !view}
	<LoadFailed message={problem} onretry={load} />
{:else}
	<section class="mb-6 overflow-hidden rounded-2xl bg-paper ring-1 ring-accent-200" aria-labelledby="mkt-ai" aria-busy={status === 'loading'}>
		<div class="relative overflow-hidden bg-accent p-5 text-on-dark sm:p-7">
			<div class="relative max-w-2xl">
				<h2 id="mkt-ai" class="eyebrow mb-3 !text-on-dark-2">{t('mkt.ai.eyebrow')}</h2>
				{#if !view}
					<p class="flex items-center gap-2 text-lg font-semibold text-on-dark-2" role="status">
						<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
						{t('mkt.ai.loading')}
					</p>
				{:else}
					<p class="text-lg leading-snug font-extrabold sm:text-xl">
						{#each summary as sentence, i (i)}<span class={i === 0 ? '' : 'font-bold text-on-dark-2'}>{sentence}</span>{' '}{/each}
					</p>
					{#if optedIn}
						<div class="mt-5 flex flex-wrap gap-2">
							<button
								type="button"
								class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 py-2.5 text-sm font-bold text-accent-txt transition hover:bg-accent-100"
								onclick={() => onstart(slipping ? 'slipping' : 'all')}
							>
								<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"
									><path d="M3.4 2.6a.75.75 0 0 1 .82-.14l13 6.5a.75.75 0 0 1 0 1.34l-13 6.5a.75.75 0 0 1-1.05-.87L4.9 10 3.17 4.07a.75.75 0 0 1 .23-.8Zm2.83 8.15-1.22 4.17L14.6 10 5.01 5.08l1.22 4.17H10a.75.75 0 0 1 0 1.5H6.23Z" /></svg
								>
								{t('mkt.ai.bring_back')}
							</button>
						</div>
					{/if}
				{/if}
			</div>
			<MarkWatermark class="pointer-events-none absolute -right-6 -bottom-8 size-40 text-on-dark opacity-20" />
		</div>
	</section>

	{#if !view}
		<div class="grid grid-cols-2 gap-3 lg:grid-cols-5" aria-hidden="true">
			{#each [0, 1, 2, 3, 4] as i (i)}<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule {i === 4 ? 'col-span-2 lg:col-span-1' : ''}"></div>{/each}
		</div>
	{:else}
		<!-- Five tiles: two by two on phones and tablets with the email list across the bottom, one row on wide screens. -->
		<div class="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-5 {status === 'loading' ? 'opacity-60' : ''}">
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('mkt.tile.spent')}</span>
				<span class="text-2xl font-extrabold tabular">{roundRupees(view.spend_paise)}</span>
			</div>
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('mkt.tile.brought')}</span>
				<span class="text-2xl font-extrabold tabular">{roundRupees(view.revenue_paise)}</span>
			</div>
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('mkt.tile.return')}</span>
				<span>
					<span class="block text-2xl font-extrabold tabular">{timesBack(view.return_x)}</span>
					{#if view.return_x !== null}<span class="block text-xs text-slate">{t('mkt.tile.return_hint', { x: formatNumber(view.return_x, 1) })}</span>{/if}
				</span>
			</div>
			<button type="button" class={tile} onclick={() => onopen('studio')}>
				<span class="text-sm font-semibold text-slate">{t('mkt.tile.posts')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(view.posts)}</span>
			</button>
			<button type="button" class="{tile} col-span-2 lg:col-span-1" onclick={() => onopen('email')}>
				<span class="text-sm font-semibold text-slate">{t('mkt.tile.email')}</span>
				<span>
					<span class="block text-2xl font-extrabold tabular">{data.contacts ? formatNumber(data.subscribed) : '—'}</span>
					{#if data.contacts?.from_table_scan}
						<span class="block text-xs text-slate">{t('mkt.tile.email_hint', { n: formatNumber(data.contacts.from_table_scan) })}</span>
					{/if}
				</span>
			</button>
		</div>

		<div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
			<section class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="mkt-ov-campaigns">
				<h2 id="mkt-ov-campaigns" class="mb-3 text-lg font-extrabold">{t('mkt.ov.campaigns')}</h2>
				{#if view.campaigns.length}
					<ul class="divide-y divide-rule">
						{#each view.campaigns.slice(0, 5) as c, i (i)}
							<li>
								<button type="button" class="flex w-full items-center justify-between gap-3 py-2.5 text-left" onclick={() => onopen('campaigns')}>
									<span class="min-w-0">
										<span class="block truncate font-bold">{c.name}</span>
										<span class="block text-sm text-slate">{[dateLabel(c.sent_at), cameBack(c, c.sent)].filter(Boolean).join(' · ')}</span>
										{#if countingLabel(c, c.sent_at)}<span class="block text-xs font-semibold {c.still_counting ? 'text-info' : 'text-slate'}">{countingLabel(c, c.sent_at)}</span>{/if}
									</span>
									<span class="flex shrink-0 items-center gap-2">
										<span class="text-right">
											<span class="block font-extrabold tabular">{roundRupees(c.revenue_paise)}</span>
											<span class="block text-xs font-semibold text-slate tabular">
												{c.return_x !== null && c.return_x !== undefined ? timesBack(c.return_x) : t('mkt.res.for', { cost: rupees(c.total_cost_paise ?? c.cost_paise) })}
											</span>
										</span>
										{@render chevron()}
									</span>
								</button>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="text-sm text-slate">{t('mkt.ov.no_campaigns')}</p>
				{/if}
			</section>

			<section class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="mkt-ov-creators">
				<div class="mb-1 flex flex-wrap items-center justify-between gap-2">
					<h2 id="mkt-ov-creators" class="text-lg font-extrabold">{t('mkt.ov.creators')}</h2>
					{#if view.influencers.length > 1}
						<div class="grid grid-cols-3 gap-1 rounded-xl bg-wash p-1" role="group" aria-label={t('mkt.ov.sort')}>
							{#each SORTS as s (s)}
								<button
									type="button"
									aria-pressed={sort === s}
									onclick={() => (sort = s)}
									class="min-h-9 rounded-lg px-2.5 text-xs font-bold whitespace-nowrap transition {sort === s ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}"
								>{t(`mkt.ov.sort.${s}`)}</button>
							{/each}
						</div>
					{/if}
				</div>
				{#if view.influencers.length}
					<p class="mb-2 text-sm text-slate">{t('mkt.ov.compare_hint')}</p>
					<ul class="divide-y divide-rule">
						{#each creators.slice(0, 6) as c, i (i)}
							<li>
								<button type="button" class="flex w-full flex-col gap-2 py-3 text-left" onclick={() => onopen('influencers')}>
									<span class="flex w-full items-start justify-between gap-3">
										<span class="min-w-0">
											<span class="flex flex-wrap items-center gap-x-2 gap-y-1">
												<span class="font-bold [overflow-wrap:anywhere]">{c.handle || c.name}</span>
												{#if i === 0 && best}<span class="rounded-full bg-success-100 px-2 py-0.5 text-xs font-bold text-success">{t('mkt.ov.best')}</span>{/if}
											</span>
											<span class="block text-sm text-slate">
												{[
													t('mkt.inf.fee_short', { amount: roundRupees(c.fee_paise) }),
													c.views ? t('mkt.ov.views_n', { n: compact(c.views) }) : '',
													visitsLabel(c.visits)
												]
													.filter(Boolean)
													.join(' · ')}
											</span>
										</span>
										<span class="flex shrink-0 items-center gap-2">
											<span class="text-right">
												<span class="block font-extrabold tabular">{roundRupees(c.revenue_paise)}</span>
												<span class="block text-xs text-slate">{t('mkt.res.brought')}</span>
											</span>
											{@render chevron()}
										</span>
									</span>
									<span class="grid w-full grid-cols-3 gap-1.5 text-sm">
										{#each SORTS as s (s)}
											<span class="rounded-lg px-2 py-1 {sort === s ? 'bg-accent-100 text-accent-txt' : 'bg-wash'}">
												<span class="block text-xs {sort === s ? '' : 'text-slate'}">{t(`mkt.ov.sort.${s}`)}</span>
												<span class="block font-bold tabular">{s === 'return' ? timesBack(c.return_x) : costLabel(metric(c, s))}</span>
											</span>
										{/each}
									</span>
								</button>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="text-sm text-slate">{t('mkt.ov.no_creators')}</p>
					<div class="mt-3"><Button variant="secondary" onclick={() => onopen('influencers')}>{t('mkt.inf.add')}</Button></div>
				{/if}
			</section>

			<section class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5 lg:col-span-2" aria-labelledby="mkt-ov-audiences">
				<h2 id="mkt-ov-audiences" class="mb-1 text-lg font-extrabold">{t('mkt.ov.audiences')}</h2>
				<p class="mb-3 text-sm text-slate">{t('mkt.optin_count', { n: formatNumber(optedIn), total: formatNumber(customers) })}</p>
				<!-- Rules between rows in one or two columns: each row draws its top rule, the first row's is clipped. -->
				<ul class="grid grid-cols-1 gap-x-6 overflow-hidden sm:grid-cols-2">
					{#each view.audiences as a (a.key)}
						<li class="-mt-px border-t border-rule">
							<button
								type="button"
								class="flex w-full items-center justify-between gap-3 py-2.5 text-left disabled:cursor-default"
								disabled={!a.count}
								onclick={() => onstart(a.key)}
							>
								<span class="min-w-0">
									<span class="block font-bold {a.count ? '' : 'text-slate'}">{audienceLabel(a.key, a.label)}</span>
									<span class="block text-sm text-slate">{audienceHint(a.key)}</span>
								</span>
								<span class="flex shrink-0 items-center gap-2 font-extrabold tabular {a.count ? '' : 'text-slate'}">
									{formatNumber(a.count)}
									{#if a.count}{@render chevron()}{:else}<span class="size-4" aria-hidden="true"></span>{/if}
								</span>
							</button>
						</li>
					{/each}
				</ul>
				{#if !optedIn}<p class="mt-3 rounded-xl bg-wash p-3 text-sm text-ink-2">{t('mkt.no_optins_hint')}</p>{/if}
			</section>
		</div>
	{/if}
{/if}
