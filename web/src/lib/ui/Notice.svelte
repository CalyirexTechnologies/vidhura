<script lang="ts">
	import type { Snippet } from 'svelte';

	// Status is never colour alone: every notice has an icon and words (spec §17.1).
	let { kind = 'info', children }: { kind?: 'info' | 'success' | 'warning' | 'danger'; children: Snippet } = $props();
	const styles = {
		info: 'bg-info-100 text-info',
		success: 'bg-success-100 text-success',
		warning: 'bg-warning-100 text-warning',
		danger: 'bg-danger-100 text-danger'
	};
	const icons = {
		info: 'M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm.75 11.5a.75.75 0 0 1-1.5 0v-4a.75.75 0 0 1 1.5 0v4ZM10 7.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z',
		success: 'M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z',
		warning: 'M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z',
		danger: 'M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z'
	};
</script>

<div class="flex items-start gap-2.5 rounded-xl px-4 py-3 text-sm leading-relaxed font-medium ring-1 ring-current/10 ring-inset {styles[kind]}" role={kind === 'danger' ? 'alert' : 'status'}>
	<svg viewBox="0 0 20 20" class="mt-[0.1875rem] size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d={icons[kind]} /></svg>
	<div>{@render children()}</div>
</div>
