<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { Dashboard } from './types.ts';

	// What sold best today: the top items and the top categories, two short ranked lists.
	let { items, categories }: { items: Dashboard['today']['top_items']; categories: Dashboard['top_categories'] } = $props();
</script>

{#snippet list(rows: { name: string; qty: number; revenue_paise: number }[], showQty: boolean)}
	<ol class="divide-y divide-rule text-sm">
		{#each rows as row, i (`${i}-${row.name}`)}
			<li class="flex items-baseline justify-between gap-3 py-2">
				<span class="min-w-0">
					<span class="mr-1.5 text-slate tabular">{i + 1}.</span><span class="font-semibold [overflow-wrap:anywhere]">{row.name}</span>
					{#if showQty}<span class="whitespace-nowrap text-slate">× {formatNumber(row.qty, 2)}</span>{/if}
				</span>
				<span class="shrink-0 font-bold tabular">{rupees(row.revenue_paise)}</span>
			</li>
		{/each}
	</ol>
{/snippet}

<h2 class="mb-3 text-lg font-extrabold">{t('home.top.title')}</h2>
{#if !items.length && !categories.length}
	<p class="text-sm text-slate">{t('home.top.none')}</p>
{:else}
	<div class="grid gap-5 sm:grid-cols-2 lg:grid-cols-1">
		{#if items.length}
			<div class="min-w-0">
				<h3 class="eyebrow mb-1">{t('home.top.items')}</h3>
				{@render list(items, true)}
			</div>
		{/if}
		{#if categories.length}
			<div class="min-w-0">
				<h3 class="eyebrow mb-1">{t('home.top.categories')}</h3>
				{@render list(categories, false)}
			</div>
		{/if}
	</div>
{/if}
