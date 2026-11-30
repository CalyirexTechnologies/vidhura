<script lang="ts">
	import TemplateIcon from './TemplateIcon.svelte';

	// A business at a glance: a tinted tile with the icon for its kind (café, salon, kirana, bakery, boutique, gym,
	// services, not listed).
	let { template, size = 'md' }: { template: string; size?: 'sm' | 'md' | 'lg' } = $props();

	const tints: Record<string, string> = {
		cafe: 'bg-warning-100 text-warning',
		salon: 'bg-accent-100 text-accent-txt',
		retail: 'bg-success-100 text-success',
		bakery: 'bg-danger-100 text-danger',
		boutique: 'bg-info-100 text-info',
		gym: 'bg-surface text-ink',
		services: 'bg-info-100 text-info',
		custom: 'bg-[color-mix(in_oklab,var(--color-nav-heading)_12%,white)] text-nav-heading'
	};
	const sizes = {
		sm: ['size-9 rounded-lg', 'size-[1.2rem]'],
		md: ['size-11 rounded-xl', 'size-6'],
		lg: ['size-14 rounded-2xl', 'size-7']
	};
</script>

<span class="grid shrink-0 place-items-center ring-1 ring-current/10 ring-inset {sizes[size][0]} {tints[template] ?? 'bg-surface text-ink-2'}" aria-hidden="true">
	<TemplateIcon {template} class={sizes[size][1]} />
</span>
