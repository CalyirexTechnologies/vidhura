<script lang="ts">
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import { ASK_INPUT_ID, ASK_PATH, askHref, command, isOn } from '#lib/ai/command.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	// "Ask Vidhura": a red pill in the header from tablet width up, a round floating button on phones. Both open the
	// Ask page, which keeps the screen the person was on (?from=) for its suggestions.
	let { floating = false, lift = '1rem' }: { floating?: boolean; lift?: string } = $props();

	const onAsk = $derived(isOn(page.url.pathname, ASK_PATH));
	const href = $derived(onAsk ? `${page.url.pathname}${page.url.search}` : askHref(page.url.pathname));

	/** Already on the Ask page: go to the question box. */
	function onclick(event: MouseEvent) {
		if (!onAsk) return;
		event.preventDefault();
		document.getElementById(ASK_INPUT_ID)?.focus();
	}

	let keys = $state('Ctrl K');
	onMount(() => {
		if (/Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent)) keys = '⌘K';
	});
</script>

{#snippet icon(size: string)}
	<!-- A microphone with a spark: talk to the AI. -->
	<svg viewBox="0 0 24 24" class={size} fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
		<rect x="5.5" y="3.5" width="7" height="11" rx="3.5" />
		<path d="M2.75 11.5a6.25 6.25 0 0 0 12.5 0M9 18v3" />
		<path d="M19 1.5l.95 2.05L22 4.5l-2.05.95L19 7.5l-.95-2.05L16 4.5l2.05-.95L19 1.5Z" fill="currentColor" stroke="none" />
	</svg>
{/snippet}

{#snippet unreadDot(place: string)}
	{#if command.unread}
		<span class="absolute {place} size-3 rounded-full bg-ink ring-2 ring-paper" aria-hidden="true"></span>
		<span class="sr-only">({t('cmd.unread')})</span>
	{/if}
{/snippet}

{#if floating}
	<a
		{href}
		class="fixed z-30 grid size-14 place-items-center rounded-full bg-accent text-paper shadow-[0_2px_4px_rgb(28_25_23/0.12),0_12px_28px_-8px_rgb(227_46_18/0.6)] ring-4 ring-paper transition hover:bg-accent-600 active:scale-95 sm:hidden"
		style="right: calc(1rem + env(safe-area-inset-right)); bottom: calc({lift} + env(safe-area-inset-bottom))"
		aria-label={t('cmd.open')}
		{onclick}
	>
		{@render icon('size-7')}
		{@render unreadDot('top-0.5 right-0.5')}
	</a>
{:else}
	<a
		{href}
		class="relative hidden h-9 items-center gap-2 rounded-full bg-accent pr-3.5 pl-3 text-sm font-semibold whitespace-nowrap text-paper shadow-[0_1px_2px_rgb(28_25_23/0.12),0_6px_16px_-6px_rgb(227_46_18/0.55)] ring-1 ring-white/10 ring-inset transition hover:bg-accent-600 active:scale-[0.98] sm:inline-flex lg:pr-1.5"
		aria-current={onAsk ? 'page' : undefined}
		aria-keyshortcuts="Control+K Meta+K"
		title={t('cmd.shortcut', { keys })}
		{onclick}
	>
		{@render icon('size-[1.125rem]')}
		{t('cmd.open')}
		<kbd class="ml-0.5 hidden rounded-full bg-white/15 px-2 py-0.5 font-sans text-[0.6875rem] font-medium ring-1 ring-white/20 ring-inset lg:inline" aria-hidden="true">{keys}</kbd>
		{@render unreadDot('-top-0.5 -right-0.5')}
	</a>
{/if}
