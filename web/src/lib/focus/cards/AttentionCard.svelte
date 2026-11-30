<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { severityTone, tn, type Attention } from '../types.ts';
	import Frame from './Frame.svelte';

	// "What's pending?": what needs the person now, most urgent first. Items from the app's feed link to their screen.
	let { items, title, onclose, onopen }: { items: Attention[]; title: string; onclose?: () => void; onopen?: (href: string) => void } = $props();

	const RANK: Record<string, number> = { high: 0, medium: 1, low: 2 };
	const sorted = $derived([...items].sort((a, b) => (RANK[a.severity] ?? 3) - (RANK[b.severity] ?? 3)));
	const shown = $derived(sorted.slice(0, 5));
	const severityLabel = (s: string) => t(s === 'high' ? 'focus.att.high' : s === 'medium' ? 'focus.att.medium' : 'focus.att.low');
</script>

<Frame {title} note={items.length ? tn('focus.att.count', items.length) : ''} {onclose} urgent={items.some((i) => i.severity === 'high')}>
	{#if !items.length}
		<p class="text-sm text-[var(--focus-ink-2)]">{t('focus.att.none')}</p>
	{:else}
		<ul class="-mt-1 divide-y divide-white/[0.06]">
			{#each shown as item, i (i)}
				<li class="flex items-start gap-3 py-3">
					<span class="mt-1.5 size-2.5 shrink-0 rounded-full" style="background: {severityTone(item.severity)}; box-shadow: 0 0 12px {severityTone(item.severity)}" aria-hidden="true"></span>
					<div class="min-w-0 flex-1">
						<p class="text-[0.9375rem] leading-snug font-medium text-white">
							<span class="sr-only">{severityLabel(item.severity)}: </span>{item.title}
						</p>
						{#if item.detail}<p class="mt-0.5 text-[0.8125rem] leading-snug text-[var(--focus-mute)]">{item.detail}</p>{/if}
					</div>
					{#if item.href && onopen}
						<button class="focus-link shrink-0" onclick={() => onopen(item.href!)}>{t('focus.open')}</button>
					{/if}
				</li>
			{/each}
		</ul>
		{#if sorted.length > shown.length}<p class="pt-1 text-xs text-[var(--focus-mute)]">{t('focus.att.more', { count: sorted.length - shown.length })}</p>{/if}
	{/if}
</Frame>
