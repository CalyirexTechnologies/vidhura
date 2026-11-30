<script lang="ts">
	import { LANGS, t } from '#lib/i18n/index.svelte.ts';
	import { businessKindLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import PageHeader from '#lib/ui/PageHeader.svelte';

	const tenant = $derived(app.session!.tenant);
	const rows = $derived([
		[t('business.name'), tenant.name],
		[t('business.type'), businessKindLabel(tenant.template, tenant.business_kind)],
		[t('business.currency'), tenant.currency],
		[t('business.timezone'), tenant.timezone],
		[t('business.language'), LANGS.find((l) => l.code === tenant.default_language)?.label ?? tenant.default_language]
	]);
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('business.title')} />

<dl class="mb-8 divide-y divide-rule rounded-2xl bg-paper ring-1 ring-rule">
	{#each rows as [label, value] (label)}
		<div class="grid gap-1 px-5 py-3.5 sm:grid-cols-[14rem_1fr]">
			<dt class="text-sm font-semibold text-slate">{label}</dt>
			<dd class="font-semibold">{value}</dd>
		</div>
	{/each}
</dl>

<h2 class="mb-3 text-xl font-extrabold">{t('business.wording')}</h2>
<div class="flex flex-wrap gap-2">
	{#each Object.entries(tenant.vocabulary) as [key, word] (key)}
		<span class="rounded-full bg-paper px-3 py-1.5 text-sm ring-1 ring-rule"><span class="text-slate">{key}:</span> <b>{word}</b></span>
	{/each}
</div>
