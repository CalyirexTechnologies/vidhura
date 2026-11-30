<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { tn, type CardState, type DraftsCard } from '../types.ts';
	import Decide from './Decide.svelte';
	import Frame from './Frame.svelte';

	// Things the person told Vidhura to record, as drafts: save them all with a yes, or check them first.
	let {
		card,
		state,
		ondecide,
		onopen,
		onclose
	}: { card: DraftsCard; state: CardState; ondecide: (answer: 'yes' | 'no') => void; onopen: (href: string) => void; onclose?: () => void } = $props();

	const kindLabel = (kind: string) => tFirst([`add.kind.${kind}`], kind.replace(/_/g, ' '));
	const done = $derived(
		card.status === 'saved'
			? t('focus.drafts.saved', { count: formatNumber(card.saved) })
			: card.status === 'discarded'
				? t('focus.drafts.discarded')
				: card.status === 'partial'
					? t('focus.drafts.partial', { saved: formatNumber(card.saved), failed: formatNumber(card.failed) })
					: ''
	);
</script>

<Frame title={t('focus.v.drafts')} note={tn('focus.drafts.count', card.drafts.length)} {onclose} urgent={card.status === 'pending'}>
	<ul class="-mt-1 divide-y divide-white/[0.06]">
		{#each card.drafts.slice(0, 6) as d (d.id)}
			<li class="flex items-baseline justify-between gap-3 py-2.5">
				<span class="min-w-0 truncate text-[0.9375rem] text-white">{d.title}</span>
				<span class="shrink-0 rounded-full bg-white/[0.07] px-2 py-0.5 text-[0.6875rem] text-[var(--focus-ink-2)] ring-1 ring-white/10">{kindLabel(d.kind)}</span>
			</li>
		{/each}
	</ul>
	{#if card.drafts.length > 6}<p class="text-xs text-[var(--focus-mute)]">{t('focus.att.more', { count: card.drafts.length - 6 })}</p>{/if}
	{#if card.status === 'pending'}
		<Decide {state} {ondecide} yes={t('focus.drafts.yes')} no={t('focus.drafts.no')} />
	{:else}
		<p class="mt-3 text-sm font-medium {card.status === 'discarded' ? 'text-[var(--focus-mute)]' : 'text-[var(--focus-amber)]'}">{done}</p>
		{#if state.error}<p class="mt-2 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{state.error}</p>{/if}
	{/if}
	{#if card.review && card.status !== 'saved' && card.status !== 'discarded'}
		<button class="focus-link mt-3" onclick={() => onopen(card.review)}>{t('focus.drafts.review')}</button>
	{/if}
</Frame>
