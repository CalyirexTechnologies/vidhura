<script lang="ts">
	import type { Snippet } from 'svelte';
	import { t } from '#lib/i18n/index.svelte.ts';

	// A Focus card: frosted glass on the dark stage, a small heading, and a way to put it away.
	let {
		title,
		note = '',
		onclose,
		urgent = false,
		children
	}: { title: string; note?: string; onclose?: () => void; urgent?: boolean; children: Snippet } = $props();
</script>

<article class="fcard {urgent ? 'fcard-urgent' : ''}" aria-label={title}>
	<header class="flex items-start gap-3 pr-1 pb-3 pl-5 {onclose ? 'pt-2' : 'pt-4'}">
		<div class="min-w-0 flex-1 pt-2">
			<h2 class="fcard-eyebrow">{title}</h2>
			{#if note}<p class="mt-1 text-[0.8125rem] leading-snug text-[var(--focus-mute)]">{note}</p>{/if}
		</div>
		{#if onclose}
			<button class="focus-icon-btn -mr-0.5 shrink-0" onclick={onclose} aria-label={t('focus.card.close')} title={t('focus.card.close')}>
				<svg viewBox="0 0 24 24" class="size-[1.05rem]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
					><path d="M7 7l10 10M17 7 7 17" /></svg
				>
			</button>
		{/if}
	</header>
	<div class="px-5 pb-5">{@render children()}</div>
</article>
