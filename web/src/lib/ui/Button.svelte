<script lang="ts">
	import type { Snippet } from 'svelte';

	type Variant = 'primary' | 'secondary' | 'ghost' | 'accent' | 'danger';
	let {
		variant = 'primary',
		type = 'button',
		disabled = false,
		loading = false,
		href,
		onclick,
		class: extra = '',
		children
	}: {
		variant?: Variant;
		type?: 'button' | 'submit';
		disabled?: boolean;
		loading?: boolean;
		href?: string;
		onclick?: (event: MouseEvent) => void;
		class?: string;
		children: Snippet;
	} = $props();

	const variants: Record<Variant, string> = {
		primary: 'bg-ink text-paper shadow-[0_1px_2px_rgb(28_25_23/0.18),inset_0_1px_0_rgb(255_255_255/0.08)] hover:bg-ink-2',
		secondary:
			'bg-paper text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2),0_1px_2px_rgb(28_25_23/0.05)] hover:bg-wash hover:shadow-[inset_0_0_0_1px_#b3ab9f,0_1px_2px_rgb(28_25_23/0.06)]',
		ghost: 'text-ink-2 hover:bg-surface hover:text-ink',
		accent: 'bg-accent text-paper shadow-[0_1px_2px_rgb(28_25_23/0.12),0_6px_16px_-8px_rgb(227_46_18/0.6)] hover:bg-accent-600',
		danger: 'bg-paper text-danger shadow-[inset_0_0_0_1px_var(--color-danger)] hover:bg-danger-100'
	};
	// Calm by default: a gentle 170 ms transition and a small press. Disabled buttons do not move.
	const base =
		'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold whitespace-nowrap transition select-none active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100';
</script>

{#if href}
	<a {href} class="{base} {variants[variant]} {extra}">{@render children()}</a>
{:else}
	<button {type} {onclick} disabled={disabled || loading} class="{base} {variants[variant]} {extra}">
		{#if loading}
			<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"
			></span>
		{/if}
		{@render children()}
	</button>
{/if}
