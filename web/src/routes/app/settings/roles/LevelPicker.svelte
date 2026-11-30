<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { LEVELS, LEVEL_STYLE, levelLabel, type Level } from './roles.ts';

	// Off / View / Use / Manage for one module of one role. Read only, it is a plain label in the level's colour.
	// Levels above what the person's own role has are shown but can't be picked.
	let {
		value,
		options,
		label,
		readonly = false,
		busy = false,
		custom = false,
		max = 3,
		wide = false,
		marker = true,
		onpick
	}: {
		value: Level;
		options: Level[];
		label: string;
		readonly?: boolean;
		busy?: boolean;
		custom?: boolean;
		max?: number;
		wide?: boolean;
		/** The fine-tuned dot; off where "Fine-tuned" is already written next to it. */
		marker?: boolean;
		onpick?: (level: Level) => void;
	} = $props();

	const dot = $derived(custom && marker);
</script>

{#if readonly}
	<span class="relative inline-flex min-h-8 items-center rounded-md px-2.5 text-xs font-bold {LEVEL_STYLE[value]}" title={dot ? t('roles.fine_tuned_tip') : undefined}>
		{levelLabel(value)}
		{#if dot}<span class="absolute -top-1 -right-1 size-2.5 rounded-full bg-warning ring-2 ring-paper" aria-hidden="true"></span><span class="sr-only"> ({t('roles.fine_tuned')})</span>{/if}
	</span>
{:else}
	<div
		class="relative gap-0.5 rounded-lg bg-surface p-0.5 {wide ? 'flex w-full' : 'inline-flex'} {busy ? 'opacity-60' : ''}"
		role="group"
		aria-label={label}
		aria-busy={busy}
		title={dot ? t('roles.fine_tuned_tip') : undefined}
	>
		{#each options as level (level)}
			{@const chosen = value === level}
			<!-- A fine-tuned level can be picked again: that sets it to exactly this level. -->
			<button
				type="button"
				aria-pressed={chosen}
				disabled={busy || LEVELS.indexOf(level) > max}
				onclick={() => (chosen && !custom ? null : onpick?.(level))}
				class="min-h-11 rounded-md px-2.5 text-xs font-bold whitespace-nowrap transition disabled:cursor-not-allowed {wide ? 'flex-1' : ''} {chosen
					? LEVEL_STYLE[level]
					: 'text-ink-2 enabled:hover:bg-paper/70 disabled:opacity-40'}"
			>
				{levelLabel(level)}
			</button>
		{/each}
		{#if dot}<span class="absolute -top-1 -right-1 size-2.5 rounded-full bg-warning ring-2 ring-paper" aria-hidden="true"></span><span class="sr-only">{t('roles.fine_tuned')}</span>{/if}
	</div>
{/if}
