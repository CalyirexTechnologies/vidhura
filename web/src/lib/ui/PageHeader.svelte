<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		eyebrow = '',
		title,
		intro = '',
		actions
	}: { eyebrow?: string; title: string; intro?: string; actions?: Snippet } = $props();
</script>

<header class="mb-8 flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
	<div class="max-w-2xl min-w-0">
		{#if eyebrow}<p class="eyebrow mb-2.5">{eyebrow}</p>{/if}
		<h1 class="text-3xl sm:text-4xl">{title}</h1>
		{#if intro}<p class="mt-2.5 max-w-xl leading-relaxed text-slate">{intro}</p>{/if}
	</div>
	{#if actions}<div class="flex flex-wrap items-center gap-2">{@render actions()}</div>{/if}
</header>
