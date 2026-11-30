<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { LevelState } from './inventory.ts';

	// Out and low are never colour alone: the badge says it in words, with an icon.
	let { state }: { state: LevelState } = $props();

	const tone: Record<LevelState, string> = {
		out: 'bg-danger-100 text-danger',
		low: 'bg-warning-100 text-warning',
		ok: 'bg-success-100 text-success',
		unset: 'bg-surface text-slate'
	};
</script>

<span class="inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold whitespace-nowrap {tone[state] ?? tone.unset}">
	{#if state === 'out' || state === 'low'}
		<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true">
			{#if state === 'out'}
				<path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" />
			{:else}
				<path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" />
			{/if}
		</svg>
	{/if}
	{t(`inv.state.${state}`)}
</span>
