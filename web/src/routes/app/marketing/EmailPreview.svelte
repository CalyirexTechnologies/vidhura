<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import { personalise } from './marketing.ts';

	// The email as a guest opens it, drawn like the one the server sends (marketing/emailing.py): the subject, the
	// business name on an orange bar, the message, the offer code in a box, and the unsubscribe line at the foot.
	// {name} shows a sample first name.
	let { subject, message, code = '' }: { subject: string; message: string; code?: string } = $props();

	const business = $derived(app.session?.tenant.name ?? '');
	const sample = $derived(t('mkt.sample_name'));
	const title = $derived(personalise(subject, sample).trim());
	const paragraphs = $derived(
		personalise(message, sample)
			.split('\n')
			.filter((p) => p.trim())
	);
</script>

<figure class="mx-auto w-full max-w-md overflow-hidden rounded-2xl bg-paper shadow-sm ring-1 ring-rule" aria-label={t('mkt.email.preview.label')}>
	<!-- The inbox line: who it is from and the subject. -->
	<dl class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 border-b border-rule px-4 py-3 text-sm">
		<dt class="text-slate">{t('mkt.email.preview.from')}</dt>
		<dd class="truncate font-bold">{business}</dd>
		<dt class="text-slate">{t('mkt.email.preview.subject')}</dt>
		<dd class="font-bold [overflow-wrap:break-word] {title ? '' : 'text-slate'}">{title || t('mkt.email.preview.no_subject')}</dd>
	</dl>
	<div class="bg-wash p-3 sm:p-4">
		<div class="overflow-hidden rounded-xl bg-paper ring-1 ring-rule">
			<div class="truncate bg-accent px-4 py-3 text-base font-bold text-on-dark">{business}</div>
			<div class="flex flex-col gap-3 p-4 text-[0.95rem] leading-relaxed text-ink">
				{#if title}<p class="text-lg leading-snug font-extrabold [overflow-wrap:break-word]">{title}</p>{/if}
				{#each paragraphs as p, i (i)}<p class="[overflow-wrap:break-word]">{p}</p>{/each}
				{#if code}
					<p class="rounded-xl border border-dashed border-accent px-3 py-3 text-center text-base font-extrabold tracking-wider text-accent-txt sm:text-lg [overflow-wrap:anywhere]">{code}</p>
				{/if}
			</div>
			<p class="bg-wash px-4 py-3 text-xs text-slate">
				<span class="underline underline-offset-2">{t('mkt.email.preview.unsubscribe')}</span> · {t('mkt.email.preview.footer')}
			</p>
		</div>
	</div>
	<figcaption class="border-t border-rule px-4 py-2 text-xs text-slate">{t('mkt.email.preview.caption', { name: sample })}</figcaption>
</figure>
