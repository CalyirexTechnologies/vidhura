<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { audienceLabel, type Audience } from './cameras.ts';

	// Who sees this camera and its alerts, as a small badge with a lock for owner-only cameras.
	let { audience }: { audience: Audience } = $props();
</script>

<span class="inline-flex shrink-0 items-center gap-1 rounded-full bg-surface px-2 py-0.5 text-xs font-bold whitespace-nowrap text-ink-2" title={t('cam.audience.who')}>
	<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true">
		{#if audience === 'owner'}
			<path d="M10 2a4 4 0 0 0-4 4v2H5a1 1 0 0 0-1 1v7a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V9a1 1 0 0 0-1-1h-1V6a4 4 0 0 0-4-4Zm2.5 6h-5V6a2.5 2.5 0 0 1 5 0v2Z" />
		{:else if audience === 'team'}
			<path d="M7 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm6.5 0a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM1.5 16c.6-3 2.8-5 5.5-5s4.9 2 5.5 5a1 1 0 0 1-1 1.2H2.5a1 1 0 0 1-1-1.2Zm12.4 1.2c.07-.38.08-.78.02-1.2-.27-1.73-1-3.28-2.04-4.43.5-.17 1.04-.27 1.62-.27 2.3 0 4.2 1.7 4.7 4.3a1 1 0 0 1-1 1.2h-3.3Z" />
		{:else}
			<path d="M10 9a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Zm-6.5 8.2C4.2 13.7 6.8 11.5 10 11.5s5.8 2.2 6.5 5.7a1 1 0 0 1-1 1.3h-11a1 1 0 0 1-1-1.3Z" />
		{/if}
	</svg>
	{audienceLabel(audience)}
</span>
