<script lang="ts">
	// The button in an offer email opens this: the tap is counted once (backend marketing/views.py PublicClickView),
	// then the guest goes straight on to the business's menu or services page. Public: no sign-in, no app shell.
	// Counting happens on a POST from this page, so link scanners that only fetch the page don't count as clicks.
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import { t } from '#lib/i18n/index.svelte.ts';

	let bad = $state(false);

	onMount(async () => {
		try {
			const r = await fetch(`/api/public/click/${encodeURIComponent(page.params.token ?? '')}/`, {
				method: 'POST',
				credentials: 'omit',
				headers: { Accept: 'application/json', 'X-App-CSRF': '1' }
			});
			const body = (await r.json().catch(() => null)) as { url?: string } | null;
			if (r.ok && body?.url) location.replace(body.url);
			else bad = true;
		} catch {
			bad = true;
		}
	});
</script>

<svelte:head>
	<meta name="robots" content="noindex" />
</svelte:head>

<div class="grid min-h-dvh place-items-center bg-wash px-4">
	{#if bad}
		<p class="max-w-sm rounded-3xl bg-paper px-6 py-8 text-center text-ink-2 ring-1 ring-rule" role="alert">{t('guest.click.bad')}</p>
	{:else}
		<p class="flex items-center gap-3 text-slate" role="status">
			<span class="size-5 animate-spin rounded-full border-2 border-slate border-r-transparent" aria-hidden="true"></span>
			{t('guest.click.opening')}
		</p>
	{/if}
</div>
