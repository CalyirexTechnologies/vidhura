<script lang="ts">
	import '../app.css';
	import '@fontsource-variable/archivo';
	import '@fontsource-variable/noto-sans-devanagari';
	import '@fontsource-variable/noto-sans-kannada';
	import '@fontsource-variable/noto-sans-telugu';
	import type { Snippet } from 'svelte';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';

	let { children }: { children: Snippet } = $props();
	i18n.init();
</script>

<svelte:head>
	<title>{t('app.name')}</title>
	<meta name="description" content={t('app.descriptor')} />
</svelte:head>

{@render children()}
