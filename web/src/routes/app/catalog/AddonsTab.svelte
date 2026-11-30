<script lang="ts">
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import { extraText, requiredText, ruleText, type AddonGroup } from './catalog.ts';

	// Add-on groups ("Milk", "Extras"): how many a customer may pick, the options with their prices, and which items offer them.
	let {
		groups,
		loading,
		onadd,
		onedit
	}: { groups: AddonGroup[]; loading: boolean; onadd: () => void; onedit: (group: AddonGroup) => void } = $props();

	const NAMES_SHOWN = 4;
	const canManage = $derived(app.can('catalog.items.manage'));
	const canCost = $derived(app.can('catalog.cost.view'));
	const sorted = $derived([...groups.filter((g) => g.is_active !== false), ...groups.filter((g) => g.is_active === false)]);

	function usedOn(group: AddonGroup): string {
		if (!group.items.length) return t('catalog.addon.unused');
		const names = group.items.slice(0, NAMES_SHOWN).map((i) => i.name);
		const more = group.items.length - names.length;
		return t('catalog.addon.used_on', { names: more ? `${names.join(', ')} ${t('catalog.addon.and_more', { n: more })}` : names.join(', ') });
	}
</script>

{#if loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !groups.length}
	<div class="flex flex-col items-center gap-4 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="max-w-md text-slate">{t('catalog.addon.empty')}</p>
		{#if canManage}<Button onclick={onadd}>{t('catalog.addon.add')}</Button>{/if}
	</div>
{:else}
	<p class="mb-4 text-sm text-slate">{t('catalog.addon.intro')}</p>
	<ul class="grid gap-3 md:grid-cols-2">
		{#each sorted as g (g.id)}
			{@const options = (g.modifiers ?? []).filter((m) => m.is_active !== false)}
			{@const required = requiredText(g.min_select)}
			{@const off = g.is_active === false}
			<li class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule {off ? 'bg-wash/70' : ''}">
				<div class="flex items-start justify-between gap-3">
					<div class="min-w-0">
						<h3 class="text-lg font-extrabold break-words {off ? 'text-slate' : ''}">{g.name}</h3>
						<p class="mt-1 flex flex-wrap items-center gap-2 text-sm text-slate">
							<span>{ruleText(g.max_select)}</span>
							{#if required}<span class="rounded-full bg-accent-100 px-2 py-0.5 text-xs font-bold text-accent-txt">{required}</span>{/if}
							{#if off}<span class="rounded-full bg-surface px-2 py-0.5 text-xs font-bold text-slate">{t('catalog.addon.off')}</span>{/if}
						</p>
					</div>
					{#if canManage}<div class="-mt-1 -mr-2"><Button variant="ghost" onclick={() => onedit(g)}>{t('common.edit')}</Button></div>{/if}
				</div>
				{#if options.length}
					<ul class="flex flex-wrap gap-1.5" aria-label={t('catalog.addon.options')}>
						{#each options as m, i (m.id ?? i)}
							<li class="rounded-lg bg-wash px-2.5 py-1 text-sm">
								<span class="font-semibold">{m.name}</span>
								<span class="tabular text-slate">{extraText(m.price_delta_paise)}</span>
								{#if canCost && m.cost_paise !== null && m.cost_paise !== undefined}
									<span class="sr-only">,</span><span class="text-xs text-slate"> ({t('catalog.addon.cost_short', { amount: rupees(m.cost_paise) })})</span>
								{/if}
							</li>
						{/each}
					</ul>
				{:else}
					<p class="text-sm text-slate">{t('catalog.addon.no_options')}</p>
				{/if}
				<p class="text-sm text-ink-2">{usedOn(g)}</p>
			</li>
		{/each}
	</ul>
{/if}
