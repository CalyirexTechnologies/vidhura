<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';

	// A test feed (demo footage): its checks and alerts stay on this screen and never reach Home, to-dos or reports.
	let { small = false }: { small?: boolean } = $props();
</script>

<span
	class="inline-flex shrink-0 items-center gap-1 rounded-full bg-ink font-bold whitespace-nowrap text-on-dark {small ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-1 text-xs'}"
	title={t('cam.test.badge_hint')}
>
	<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true"><path d="M7.5 2a.75.75 0 0 0 0 1.5h.25v4.1L3.6 14.8A2.1 2.1 0 0 0 5.4 18h9.2a2.1 2.1 0 0 0 1.8-3.2l-4.15-7.2V3.5h.25a.75.75 0 0 0 0-1.5h-5Zm1.75 1.5h1.5v4.3c0 .13.03.26.1.37L12.4 11H7.6l1.55-2.83a.75.75 0 0 0 .1-.37V3.5Z" /></svg>
	{t('cam.test.badge')}
</span>
