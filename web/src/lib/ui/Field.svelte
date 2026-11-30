<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		label,
		hint = '',
		error = '',
		optional = '',
		id,
		children
	}: { label: string; hint?: string; error?: string; optional?: string; id: string; children: Snippet } = $props();
</script>

<div class="flex flex-col gap-1.5">
	<label for={id} class="text-sm font-semibold text-ink-2">
		{label}
		{#if optional}<span class="font-normal text-slate">({optional})</span>{/if}
	</label>
	{@render children()}
	{#if error}
		<p class="flex items-start gap-1.5 text-sm text-danger" role="alert">
			<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
				><path
					d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z"
				/></svg
			>
			{error}
		</p>
	{:else if hint}
		<p class="text-sm text-slate">{hint}</p>
	{/if}
</div>
