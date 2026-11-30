<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import { personalise } from './marketing.ts';

	// The message as a customer sees it on WhatsApp, with {name} filled in with a sample first name. Drawn in the app's own
	// warm colours rather than WhatsApp's.
	let { message }: { message: string } = $props();

	const business = $derived(app.session?.tenant.name ?? '');
	const time = $derived(new Intl.DateTimeFormat('en-IN', { hour: 'numeric', minute: '2-digit' }).format(new Date()));
</script>

<figure class="mx-auto w-full max-w-sm overflow-hidden rounded-2xl shadow-sm ring-1 ring-rule" aria-label={t('mkt.preview.label')}>
	<div class="flex items-center gap-3 bg-band px-4 py-3 text-on-dark">
		<span class="grid size-9 shrink-0 place-items-center rounded-full bg-on-dark/20 font-extrabold" aria-hidden="true">{business.slice(0, 1).toUpperCase()}</span>
		<span class="min-w-0">
			<span class="block truncate font-bold">{business}</span>
			<span class="block text-xs text-on-dark-2">{t('mkt.preview.business')}</span>
		</span>
	</div>
	<div class="bg-surface p-3 pb-5">
		<div class="relative max-w-[88%] rounded-lg rounded-tl-none bg-paper px-3 pt-2 pb-5 text-[0.95rem] leading-snug text-ink shadow-sm">
			<p class="whitespace-pre-wrap [overflow-wrap:anywhere]">{personalise(message, t('mkt.sample_name'))}</p>
			<span class="absolute right-2 bottom-1 text-[0.7rem] text-slate">{time}</span>
		</div>
	</div>
	<figcaption class="bg-paper px-4 py-2 text-xs text-slate">{t('mkt.preview.caption', { name: t('mkt.sample_name') })}</figcaption>
</figure>
