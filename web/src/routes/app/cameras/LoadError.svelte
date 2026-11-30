<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';

	// A list that couldn't load: say why and offer to try again (instead of an empty state that isn't true).
	let { message, onretry }: { message: string; onretry: () => void } = $props();
</script>

<Notice kind="danger">
	{message}
	<button type="button" class="ml-1 min-h-8 font-bold underline underline-offset-2" onclick={onretry}>{t('common.retry')}</button>
</Notice>
