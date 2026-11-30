<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { factsFor } from '../facts.ts';
	import type { Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// Key figures and a short list, for the tools without a card of their own.
	let { type, data, title, onclose }: { type: string; data: Data; title: string; onclose?: () => void } = $props();

	const facts = $derived(factsFor(type, data));
	const toneVar = (tone?: string) => (tone === 'hot' ? 'var(--focus-hot)' : tone === 'gold' ? 'var(--focus-gold)' : '');
</script>

<Frame {title} {onclose}>
	{#if facts.figures.length}
		<dl class="grid grid-cols-2 gap-x-4 gap-y-3 {facts.figures.length > 2 ? 'sm:grid-cols-4' : ''}">
			{#each facts.figures as f, i (i)}
				<div class="min-w-0">
					<dt class="truncate text-[0.75rem] text-[var(--focus-mute)]">{f.label}</dt>
					<dd class="mt-0.5 truncate text-xl font-semibold tracking-tight text-white tabular-nums" style:color={toneVar(f.tone) || null}>{f.value}</dd>
				</div>
			{/each}
		</dl>
	{/if}
	{#if facts.rows.length}
		{#if facts.rowsTitle}<h3 class="focus-sub {facts.figures.length ? 'mt-5' : ''}">{facts.rowsTitle}</h3>{/if}
		<ul class="mt-1 divide-y divide-white/[0.06]">
			{#each facts.rows.slice(0, 5) as row, i (i)}
				<li class="flex items-start gap-3 py-2.5">
					{#if row.tone}<span class="mt-1.5 size-2 shrink-0 rounded-full" style="background: {toneVar(row.tone)}" aria-hidden="true"></span>{/if}
					<div class="min-w-0 flex-1">
						<p class="line-clamp-2 text-sm leading-snug text-white">{row.label}</p>
						{#if row.note}<p class="mt-0.5 line-clamp-2 text-xs text-[var(--focus-mute)]">{row.note}</p>{/if}
					</div>
					{#if row.value}<span class="shrink-0 text-right text-[0.8125rem] text-[var(--focus-ink-2)] tabular-nums">{row.value}</span>{/if}
				</li>
			{/each}
		</ul>
		{#if facts.rows.length > 5}<p class="pt-1 text-xs text-[var(--focus-mute)]">{t('focus.att.more', { count: facts.rows.length - 5 })}</p>{/if}
	{:else if !facts.figures.length}
		<p class="text-sm text-[var(--focus-mute)]">{t('focus.f.nothing')}</p>
	{/if}
</Frame>
