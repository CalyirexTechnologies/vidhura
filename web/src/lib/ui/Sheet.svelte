<script lang="ts">
	import type { Snippet } from 'svelte';
	import { cubicOut } from 'svelte/easing';
	import { fade, fly } from 'svelte/transition';
	import { t } from '#lib/i18n/index.svelte.ts';

	// Secondary panels open as a side sheet (bottom sheet on phones), never as extra columns.
	let { open = $bindable(false), title, children }: { open?: boolean; title: string; children: Snippet } = $props();

	function onkeydown(event: KeyboardEvent) {
		if (event.key === 'Escape') open = false;
	}

	// Slides in from the right on wider screens and up from the bottom on phones; no motion when people ask for less.
	function motion() {
		const media = (q: string) => typeof window !== 'undefined' && window.matchMedia(q).matches;
		const wide = media('(min-width: 640px)');
		return { x: wide ? 32 : 0, y: wide ? 0 : 48, opacity: 0, duration: media('(prefers-reduced-motion: reduce)') ? 0 : 220, easing: cubicOut };
	}
</script>

<svelte:window {onkeydown} />

{#if open}
	<div class="fixed inset-0 z-40 bg-ink/30 backdrop-blur-[2px]" role="presentation" onclick={() => (open = false)} transition:fade={{ duration: 160 }}></div>
	<div
		class="fixed inset-x-0 bottom-0 z-50 max-h-[90dvh] overflow-y-auto rounded-t-3xl bg-paper p-5 shadow-2xl ring-1 ring-rule sm:inset-y-2 sm:right-2 sm:left-auto sm:max-h-none sm:w-[28rem] sm:rounded-2xl sm:p-6"
		role="dialog"
		aria-modal="true"
		aria-label={title}
		transition:fly={motion()}
	>
		<div class="mx-auto -mt-1.5 mb-3 h-1 w-10 rounded-full bg-rule-2 sm:hidden" aria-hidden="true"></div>
		<div class="mb-5 flex items-center justify-between gap-4">
			<h2 class="text-xl font-bold">{title}</h2>
			<button
				class="-mr-1.5 grid size-9 shrink-0 place-items-center rounded-full text-slate transition hover:bg-surface hover:text-ink"
				onclick={() => (open = false)}
				aria-label={t('common.close')}
			>
				<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"
					><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg
				>
			</button>
		</div>
		{@render children()}
	</div>
{/if}
