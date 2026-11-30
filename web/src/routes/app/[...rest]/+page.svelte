<script lang="ts">
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import PageHeader from '#lib/ui/PageHeader.svelte';

	// Modules whose screens are not built yet. The menu shows them so owners see the product taking shape.
	const item = $derived(
		app.session?.nav.flatMap((g) => g.items).find((i) => page.url.pathname.startsWith(i.href) && i.href !== '/app')
	);
	const name = $derived(item ? navLabel(item, app.template) : '');
</script>

<PageHeader eyebrow={t('common.soon')} title={t('coming.title', { name })} intro={t('coming.body')} />
<div class="grid h-64 place-items-center rounded-2xl border-2 border-dashed border-rule-2 text-slate">
	<svg viewBox="0 0 100 100" class="size-20 opacity-40" aria-hidden="true">
		<g stroke="currentColor" stroke-width="5" stroke-linecap="round"
			><line x1="50" y1="50" x2="50" y2="20" /><line x1="50" y1="50" x2="76" y2="35" /><line x1="50" y1="50" x2="76" y2="65" /><line
				x1="50"
				y1="50"
				x2="50"
				y2="80"
			/><line x1="50" y1="50" x2="24" y2="65" /><line x1="50" y1="50" x2="24" y2="35" /></g
		><g fill="currentColor"><circle cx="50" cy="50" r="10" /></g>
	</svg>
</div>
