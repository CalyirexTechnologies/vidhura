<script lang="ts">
	// The seats at a table, seen from above: chairs along both long sides, filled where someone sits.
	// More people than chairs pull up round stools at the ends. Words for screen readers, never colour alone.
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { Seat } from './floor.ts';

	type Tone = 'success' | 'info' | 'warning' | 'danger';
	let { seats, tone = 'info', size = 'sm' }: { seats: Seat[]; tone?: Tone; size?: 'sm' | 'lg' } = $props();

	// Static class names so Tailwind sees every one.
	const tones: Record<Tone, { taken: string; free: string; top: string; text: string }> = {
		success: { taken: 'bg-success', free: 'bg-paper ring-success/45', top: 'bg-success/10 ring-success/30', text: 'text-success' },
		info: { taken: 'bg-info', free: 'bg-paper ring-info/40', top: 'bg-info/15 ring-info/30', text: 'text-info' },
		warning: { taken: 'bg-warning', free: 'bg-paper ring-warning/45', top: 'bg-warning/15 ring-warning/30', text: 'text-warning' },
		danger: { taken: 'bg-danger', free: 'bg-paper ring-danger/45', top: 'bg-danger/10 ring-danger/30', text: 'text-danger' }
	};
	const MAX_STOOLS = 4; // per end; more show as "+n"

	const chairs = $derived(seats.filter((s) => !s.extra));
	const extras = $derived(seats.filter((s) => s.extra));
	// Seat 1 faces seat 2 across the table, so two people sit opposite each other.
	const top = $derived(chairs.filter((_, i) => i % 2 === 0));
	const bottom = $derived(chairs.filter((_, i) => i % 2 === 1));
	const right = $derived(extras.filter((_, i) => i % 2 === 0));
	const left = $derived(extras.filter((_, i) => i % 2 === 1));
	const hidden = $derived(Math.max(0, right.length - MAX_STOOLS) + Math.max(0, left.length - MAX_STOOLS));
	const taken = $derived(chairs.filter((s) => s.taken).length);
	const dense = $derived(size === 'sm' && top.length > 6);

	const label = $derived(
		t('floor.seats_aria', { taken: formatNumber(taken), total: formatNumber(chairs.length) }) +
			(extras.length ? t('floor.seats_aria_extra', { count: formatNumber(extras.length) }) : '')
	);

	const c = $derived(tones[tone]);
	const chair = $derived(size === 'lg' ? 'h-4 w-7' : dense ? 'h-2 w-2.5 sm:h-2.5 sm:w-3' : 'h-3 w-[1.125rem] sm:h-3.5 sm:w-6');
	const stool = $derived(size === 'lg' ? 'size-5' : 'size-3 sm:size-3.5');
	const gap = $derived(size === 'lg' ? 'gap-2.5 px-3' : dense ? 'gap-1 px-1.5' : 'gap-1.5 px-2 sm:gap-2 sm:px-2.5');
</script>

{#snippet row(list: Seat[], side: 'top' | 'bottom')}
	<div class="flex flex-wrap justify-center {gap}">
		{#each list as s (s.n)}
			<span
				class="{chair} {side === 'top' ? 'rounded-t-[0.4rem] rounded-b-[0.15rem]' : 'rounded-t-[0.15rem] rounded-b-[0.4rem]'} transition-colors duration-200 {s.taken
					? c.taken
					: `ring-1 ring-inset ${c.free}`}"
			></span>
		{/each}
	</div>
{/snippet}

{#snippet stools(list: Seat[])}
	{#if list.length}
		<div class="flex flex-col items-center {size === 'lg' ? 'gap-1.5' : 'gap-1'}">
			{#each list.slice(0, MAX_STOOLS) as s (s.n)}
				<span class="{stool} rounded-full bg-accent ring-2 ring-paper"></span>
			{/each}
		</div>
	{/if}
{/snippet}

<!-- Three columns, the outer two always equal, so the table stays centred when stools are pulled up on one side. -->
<div class="inline-grid grid-cols-[1fr_auto_1fr] items-center gap-x-1 {size === 'lg' ? 'gap-y-2' : 'gap-y-1 sm:gap-y-1.5'}" role="img" aria-label={label}>
	<span></span>
	{@render row(top, 'top')}
	<span></span>
	<div class="flex justify-end">{@render stools(left)}</div>
	<div
		class="grid place-items-center ring-1 {c.top} {size === 'lg' ? 'h-14 min-w-28 rounded-xl' : dense ? 'h-5 min-w-12 rounded-md' : 'h-7 min-w-14 rounded-lg sm:h-9 sm:min-w-20'}"
	>
		{#if size === 'lg'}
			<span class="text-lg font-extrabold tabular {c.text}">{formatNumber(taken + extras.length)}<span class="font-bold text-slate">/{formatNumber(chairs.length)}</span></span>
		{/if}
	</div>
	<div class="flex items-center gap-1">
		{@render stools(right)}
		{#if hidden}<span class="text-xs font-extrabold text-accent-txt tabular">+{formatNumber(hidden)}</span>{/if}
	</div>
	{#if bottom.length}
		<span></span>
		{@render row(bottom, 'bottom')}
		<span></span>
	{/if}
</div>
