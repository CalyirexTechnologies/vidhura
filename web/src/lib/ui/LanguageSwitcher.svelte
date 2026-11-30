<script lang="ts">
	import { LANGS, i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';

	let { dark = false }: { dark?: boolean } = $props();
</script>

<label
	class="relative inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-full pr-2 pl-2.5 text-sm transition {dark
		? 'text-on-dark-2 hover:bg-white/10'
		: 'text-ink-2 hover:bg-surface'}"
>
	<svg
		viewBox="0 0 24 24"
		class="size-[1.125rem] shrink-0 {dark ? 'text-on-dark-mute' : 'text-slate'}"
		fill="none"
		stroke="currentColor"
		stroke-width="1.5"
		stroke-linecap="round"
		stroke-linejoin="round"
		aria-hidden="true"
		><circle cx="12" cy="12" r="8.25" /><path d="M3.75 12h16.5M12 3.75c2.1 2.25 3.15 5 3.15 8.25S14.1 18 12 20.25C9.9 18 8.85 15.25 8.85 12S9.9 6 12 3.75Z" /></svg
	>
	<span class="sr-only">{t('common.language')}</span>
	<select
		class="cursor-pointer appearance-none bg-transparent py-1 pr-4 font-medium {dark ? 'text-on-dark' : 'text-ink-2'}"
		value={i18n.lang}
		onchange={(e) => app.setLanguage((e.currentTarget as HTMLSelectElement).value)}
	>
		{#each LANGS as lang (lang.code)}
			<option value={lang.code} class="text-ink">{lang.label}</option>
		{/each}
	</select>
	<svg
		viewBox="0 0 20 20"
		class="pointer-events-none absolute right-2 size-3.5 {dark ? 'text-on-dark-mute' : 'text-slate'}"
		fill="none"
		stroke="currentColor"
		stroke-width="1.6"
		stroke-linecap="round"
		stroke-linejoin="round"
		aria-hidden="true"><path d="m6 8 4 4 4-4" /></svg
	>
</label>
