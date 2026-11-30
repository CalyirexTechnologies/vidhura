<script lang="ts">
	// How far a list has got: a ring that fills as items are ticked, with the count in the middle.
	let { done, total, finished = false, alert = false, size = 48 }: { done: number; total: number; finished?: boolean; alert?: boolean; size?: number } =
		$props();

	const r = $derived(size / 2 - 3);
	const length = $derived(2 * Math.PI * r);
	const share = $derived(finished ? 1 : total ? Math.min(1, done / total) : 0);
	const tone = $derived(finished ? 'text-success' : alert ? 'text-danger' : 'text-ink');
</script>

<span class="relative grid shrink-0 place-items-center {tone}" style="width:{size}px;height:{size}px" aria-hidden="true">
	<svg viewBox="0 0 {size} {size}" class="absolute inset-0 -rotate-90">
		<circle cx={size / 2} cy={size / 2} {r} fill="none" stroke="var(--color-surface)" stroke-width="4" />
		{#if share > 0}
			<circle
				cx={size / 2}
				cy={size / 2}
				{r}
				fill="none"
				stroke="currentColor"
				stroke-width="4"
				stroke-linecap="round"
				stroke-dasharray={length}
				stroke-dashoffset={length * (1 - share)}
				class="transition-[stroke-dashoffset] duration-300"
			/>
		{/if}
	</svg>
	{#if finished}
		<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"
			><path d="m5 10.5 3.2 3.2L15 7" /></svg
		>
	{:else}
		<span class="text-xs font-extrabold text-ink tabular">{done}/{total}</span>
	{/if}
</span>
