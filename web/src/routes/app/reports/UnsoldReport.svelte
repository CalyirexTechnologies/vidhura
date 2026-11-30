<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { daysAgo, fetchReport, type UnsoldItem, type UnsoldReport } from './report.ts';

	let { location }: { location: string } = $props();

	const PERIODS = [7, 30, 60, 90];
	let days = $state(30);
	let report = $state<UnsoldReport | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(d: number, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await fetchReport<UnsoldReport>('unsold', { days: d, location: loc });
		if (mine !== seq) return;
		loading = false;
		error = res.data ? '' : res.error || t('common.error');
		if (res.data) report = res.data;
	}

	$effect(() => {
		load(days, location);
	});

	// Longest-idle first (never sold at all, then the oldest last sale); new items go last, they have had less time.
	const items = $derived.by(() => {
		const age = (i: UnsoldItem) => (i.last_sold_at ? new Date(i.last_sold_at).getTime() : 0);
		return [...(report?.items ?? [])].sort((a, b) => Number(a.added_recently) - Number(b.added_recently) || age(a) - age(b));
	});

	function lastSold(item: UnsoldItem): string {
		if (!item.last_sold_at) return item.added_recently ? t('reports.unsold.not_yet') : t('reports.unsold.never');
		const n = daysAgo(item.last_sold_at);
		const rtf = new Intl.RelativeTimeFormat(i18n.locale, { numeric: 'auto' });
		return t('reports.unsold.last_sold', { when: n > 75 ? rtf.format(-Math.round(n / 30), 'month') : rtf.format(-n, 'day') });
	}

	const canCatalog = $derived(app.can('catalog.items.view'));
</script>

<div class="mb-5 flex flex-wrap items-center gap-2" role="group" aria-label={t('reports.range.period')}>
	{#each PERIODS as d (d)}
		<button
			type="button"
			aria-pressed={days === d}
			onclick={() => (days = d)}
			class="min-h-10 rounded-full px-3.5 py-1.5 text-sm font-bold ring-1 {days === d ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
		>{t('reports.profit.last_days', { days: d })}</button>
	{/each}
</div>

{#if error}
	<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
{/if}

{#if !report && loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if report}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		{#if !items.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">
				{report.active_items ? t('reports.unsold.all_sold', { days: report.days }) : t('reports.unsold.no_items')}
			</p>
		{:else}
			<section class="rounded-2xl bg-paper ring-1 ring-rule">
				<div class="flex flex-wrap items-start justify-between gap-3 p-5 pb-3">
					<div class="min-w-0">
						<h2 class="text-lg font-extrabold">
							{t('reports.unsold.count', { count: formatNumber(items.length), all: formatNumber(report.active_items), days: report.days })}
						</h2>
						<p class="mt-1 text-sm text-slate">{t('reports.unsold.intro')}</p>
					</div>
					{#if canCatalog}
						<Button variant="secondary" href="/app/catalog">{t('reports.unsold.open_catalog')}</Button>
					{/if}
				</div>
				<ul class="divide-y divide-rule border-t border-rule">
					{#each items as item (item.item_id)}
						<li class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-5 py-3">
							<div class="min-w-0">
								<p class="font-semibold">
									{item.name}
									{#if item.added_recently}
										<span class="ml-1 rounded bg-info-100 px-1.5 py-0.5 text-xs font-bold text-info">{t('reports.unsold.new')}</span>
									{/if}
								</p>
								<p class="text-sm text-slate">
									{#if item.category}{item.category} · {/if}<span class="tabular">{rupees(item.price_paise)}</span>
								</p>
							</div>
							<p class="shrink-0 text-sm {item.last_sold_at ? 'text-ink-2' : 'font-semibold text-ink'}">{lastSold(item)}</p>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	</div>
{/if}
