<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import type { Category, Item } from './catalog.ts';

	let {
		categories,
		items,
		onadd,
		onedit
	}: { categories: Category[]; items: Item[]; onadd: () => void; onedit: (category: Category) => void } = $props();

	const canManage = $derived(app.can('catalog.items.manage'));
	const canCost = $derived(app.can('catalog.cost.view'));

	const counts = $derived.by(() => {
		const out: Record<string, number> = {};
		for (const i of items) if (i.category) out[i.category] = (out[i.category] ?? 0) + 1;
		return out;
	});

	function details(c: Category): string {
		return [
			c.tax_inclusive !== false ? t('catalog.cat.gst_in') : t('catalog.cat.gst_extra'),
			t('catalog.cat.items', { n: counts[c.id] ?? 0 }),
			canCost && c.cost_target_pct !== null && c.cost_target_pct !== undefined ? t('catalog.cat.target_short', { pct: c.cost_target_pct }) : '',
			c.is_active === false ? t('catalog.cat.hidden') : ''
		]
			.filter(Boolean)
			.join(' · ');
	}
</script>

{#snippet row(c: Category)}
	<span class="size-4 shrink-0 rounded-full ring-1 ring-rule-2" style:background-color={c.color || 'transparent'}></span>
	<span class="min-w-0 flex-1">
		<span class="block font-bold break-words">{c.name}</span>
		<span class="block text-sm text-slate">{details(c)}</span>
	</span>
{/snippet}

{#if !categories.length}
	<div class="flex flex-col items-center gap-4 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{t('catalog.cat.empty')}</p>
		{#if canManage}<Button onclick={onadd}>{t('catalog.cat.add')}</Button>{/if}
	</div>
{:else}
	{#if canCost}<p class="mb-4 text-sm text-slate">{t('catalog.cat.target_intro')}</p>{/if}
	<ul class="grid gap-2 sm:grid-cols-2">
		{#each categories as c (c.id)}
			<li>
				{#if canManage}
					<button
						type="button"
						onclick={() => onedit(c)}
						class="flex w-full items-center gap-3 rounded-xl bg-paper p-4 text-left ring-1 ring-rule transition hover:bg-surface {c.is_active === false ? 'opacity-70' : ''}"
					>
						{@render row(c)}
						<span class="text-sm font-bold text-accent-txt">{t('common.edit')}</span>
					</button>
				{:else}
					<div class="flex items-center gap-3 rounded-xl bg-paper p-4 ring-1 ring-rule {c.is_active === false ? 'opacity-70' : ''}">{@render row(c)}</div>
				{/if}
			</li>
		{/each}
	</ul>
{/if}
