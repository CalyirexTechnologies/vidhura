<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';

	let { message, onretry }: { message: string; onretry?: () => void } = $props();
</script>

<div class="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-paper p-5 ring-1 ring-rule" role="alert">
	<p class="flex min-w-0 items-start gap-2 font-semibold text-danger">
		<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
			><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg
		>
		<span class="[overflow-wrap:anywhere]">{message || t('common.error')}</span>
	</p>
	{#if onretry}<Button variant="secondary" onclick={onretry}>{t('common.retry')}</Button>{/if}
</div>
