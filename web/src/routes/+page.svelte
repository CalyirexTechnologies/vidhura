<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';

	onMount(async () => {
		const me = await app.loadMe();
		if (!me) return goto('/login', { replace: true });
		if (!me.businesses.length) return goto('/onboarding', { replace: true });
		return goto('/app', { replace: true });
	});
</script>

<div class="grid min-h-dvh place-items-center text-slate">{t('common.loading')}</div>
