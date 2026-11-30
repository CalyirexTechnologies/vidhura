<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatDateTime, rupees } from '#lib/format.ts';
	import { has, t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import type { PriceChange } from './catalog.ts';

	// Read-only list of price (and, for roles that see costs, cost) changes, newest first.
	let { itemId }: { itemId: string } = $props();

	const FIRST = 8;
	const SOURCE_STYLE: Record<string, string> = {
		ai_proposal: 'bg-accent-100 text-accent-txt',
		undo: 'bg-info-100 text-info',
		import: 'bg-surface text-slate',
		recipe: 'bg-surface text-slate'
	};

	let rows = $state<PriceChange[]>([]);
	let loading = $state(true);
	let failed = $state(false);
	let showAll = $state(false);
	const shown = $derived(showAll ? rows : rows.slice(0, FIRST));

	async function load() {
		loading = true;
		failed = false;
		const res = await api.GET('/api/catalog/item-extras/{id}/history/', { params: { path: { id: itemId } } }).catch(() => null);
		loading = false;
		if (!res?.data) failed = true;
		else rows = res.data;
	}

	onMount(load);

	const amount = (paise: number | null | undefined) => (paise === null || paise === undefined ? '—' : rupees(paise));
</script>

{#if loading}
	<p class="text-sm text-slate">{t('common.loading')}</p>
{:else if failed}
	<div class="flex flex-wrap items-center gap-2">
		<p class="text-sm text-danger">{t('common.error')}</p>
		<Button variant="ghost" onclick={load}>{t('common.retry')}</Button>
	</div>
{:else if !rows.length}
	<p class="text-sm text-slate">{t('catalog.hist.empty')}</p>
{:else}
	<ul class="divide-y divide-rule">
		{#each shown as r (r.id)}
			<li class="flex flex-col gap-0.5 py-2.5 first:pt-0">
				<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
					<span class="text-sm font-semibold">
						{r.field === 'cost' ? t('catalog.hist.cost') : t('catalog.hist.price')}{r.variant_name ? ` · ${r.variant_name}` : ''}
					</span>
					{#if r.source && r.source !== 'manual' && has(`catalog.hist.src.${r.source}`)}
						<span class="rounded-full px-2 py-0.5 text-xs font-bold {SOURCE_STYLE[r.source] ?? 'bg-surface text-slate'}">{t(`catalog.hist.src.${r.source}`)}</span>
					{/if}
				</div>
				<p class="text-sm tabular">
					<span class="text-slate">{amount(r.old_paise)}</span>
					<span aria-hidden="true"> → </span><span class="sr-only">{t('catalog.bulk.becomes')}</span>
					<span class="font-bold">{amount(r.new_paise)}</span>
				</p>
				<p class="text-xs text-slate">{formatDateTime(r.created_at)}</p>
			</li>
		{/each}
	</ul>
	{#if rows.length > FIRST && !showAll}
		<div><Button variant="ghost" onclick={() => (showAll = true)}>{t('catalog.hist.show_all', { n: rows.length })}</Button></div>
	{/if}
{/if}
