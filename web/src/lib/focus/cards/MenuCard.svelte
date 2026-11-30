<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { inr, list, num, str, tn, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// Menu engineering: every item placed by how popular and how profitable it is. Stars (both) top right, puzzles
	// (profitable, rarely ordered) top left, plowhorses (popular, thin margin) bottom right, dogs (neither) bottom left.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const items = $derived(list(data.items));
	const days = $derived(num(data.days) ?? 30);
	const noCost = $derived(list(data.without_cost).length);
	const QUADRANTS = ['puzzle', 'star', 'dog', 'plowhorse'] as const;
	const byClass = $derived(
		Object.fromEntries(
			QUADRANTS.map((c) => [c, items.filter((i) => str(i.class) === c).sort((a, b) => (num(b.margin_rupees) ?? 0) - (num(a.margin_rupees) ?? 0))])
		) as Record<(typeof QUADRANTS)[number], Data[]>
	);
	const TONE: Record<string, string> = {
		star: 'var(--focus-amber)',
		puzzle: 'var(--focus-gold)',
		plowhorse: 'rgba(255,255,255,0.55)',
		dog: 'var(--focus-hot)'
	};
</script>

<Frame title={t('focus.v.item_profit')} note={t('focus.menu.days', { days: formatNumber(days) })} {onclose}>
	<div class="relative">
		<p class="mb-1.5 text-right text-[0.6875rem] text-[var(--focus-mute)]">{t('focus.menu.profitable')}</p>
		<div class="grid grid-cols-2 gap-2">
			{#each QUADRANTS as c (c)}
				{@const rows = byClass[c]}
				<section class="min-w-0 rounded-2xl p-3 ring-1 ring-white/[0.08] ring-inset {c === 'star' ? 'bg-[rgba(255,160,76,0.12)]' : 'bg-white/[0.04]'}">
					<h3 class="flex items-center gap-1.5 text-[0.8125rem] font-semibold text-white">
						<span class="size-2 rounded-full" style="background: {TONE[c]}" aria-hidden="true"></span>
						{t(`focus.menu.${c}`)}
						<span class="font-normal text-[var(--focus-mute)]">{formatNumber(rows.length)}</span>
					</h3>
					<p class="mt-0.5 text-[0.6875rem] leading-tight text-[var(--focus-mute)]">{t(`focus.menu.${c}_hint`)}</p>
					<ul class="mt-2 space-y-1.5">
						{#each rows.slice(0, 3) as item, i (i)}
							<li class="leading-tight" title="{str(item.name)}: {inr(num(item.margin_rupees))}, {formatNumber(num(item.margin_pct) ?? 0, 1)}%">
								<p class="truncate text-[0.8125rem] text-white">{str(item.name)}</p>
								<p class="truncate text-[0.6875rem] text-[var(--focus-mute)] tabular-nums">
									{t('focus.menu.sold', { qty: formatNumber(num(item.qty) ?? 0) })} · {formatNumber(num(item.margin_pct) ?? 0)}%
								</p>
							</li>
						{:else}
							<li class="text-[0.75rem] text-[var(--focus-faint)]">—</li>
						{/each}
					</ul>
				</section>
			{/each}
		</div>
		<p class="mt-1.5 text-[0.6875rem] text-[var(--focus-mute)]">{t('focus.menu.popular')}</p>
	</div>
	{#if noCost}<p class="mt-3 text-[0.8125rem] text-[var(--focus-gold)]">{tn('focus.menu.no_cost', noCost)}</p>{/if}
</Frame>
