<script lang="ts">
	// The Vidhura mark: a four-point star in two shades of orange (lit from the top right).
	// `wordmark` adds the name beside it, as in the brand lock-up.
	let { size = 32, wordmark = false }: { size?: number; wordmark?: boolean } = $props();
</script>

{#snippet star()}
	<svg width={size} height={size} viewBox="0 0 100 100" role="img" aria-label="Vidhura" class="shrink-0">
		<!-- light facets face up or right; dark facets face down or left -->
		<polygon points="50,3 59,41 50,50" fill="#EE6A2C" />
		<polygon points="50,3 41,41 50,50" fill="#C2381B" />
		<polygon points="97,50 59,41 50,50" fill="#EE6A2C" />
		<polygon points="97,50 59,59 50,50" fill="#C2381B" />
		<polygon points="50,97 59,59 50,50" fill="#EE6A2C" />
		<polygon points="50,97 41,59 50,50" fill="#C2381B" />
		<polygon points="3,50 41,41 50,50" fill="#EE6A2C" />
		<polygon points="3,50 41,59 50,50" fill="#C2381B" />
	</svg>
{/snippet}

{#if wordmark}
	<span class="inline-flex items-center gap-2">
		{@render star()}
		<span class="font-bold tracking-tight text-ink" style="font-size: {Math.round(size * 0.72)}px; line-height: 1">Vidhura</span>
	</span>
{:else}
	{@render star()}
{/if}
