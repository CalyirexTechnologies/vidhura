<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { moduleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';

	type Module = components['schemas']['ModuleOut'];

	let modules = $state<Module[]>([]);
	let error = $state('');
	let pending = $state<string | null>(null);
	const canManage = $derived(app.can('business.modules.manage'));

	async function load() {
		const { data } = await api.GET('/api/modules/');
		modules = data ?? [];
	}

	async function toggle(m: Module) {
		pending = m.key;
		error = '';
		const { error: err } = await api.PATCH('/api/modules/{key}/', { params: { path: { key: m.key } }, body: { enabled: !m.enabled } });
		pending = null;
		if (err) {
			error = readError(err).message || t('common.error');
			return;
		}
		await Promise.all([load(), app.loadSession()]); // menus and permissions change with modules
	}

	onMount(load);
	// Staff who open this page by its address get a plain notice, not a broken page.
	const canSee = $derived(app.can('business.settings.view'));
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('modules.title')} intro={t('modules.intro')} />

{#if app.session && !canSee}
	<Notice kind="warning">{t('common.no_access')}</Notice>
{:else}
{#if error}<div class="mb-4"><Notice kind="danger">{error}</Notice></div>{/if}

<ul class="grid gap-3 md:grid-cols-2">
	{#each modules as m (m.key)}
		<li class="flex items-start justify-between gap-4 rounded-2xl bg-paper p-5 ring-1 ring-rule">
			<div>
				<p class="font-extrabold">{moduleLabel(m)} <span class="ml-1 text-xs font-semibold text-slate">{m.spec}</span></p>
				<p class="mt-0.5 text-sm text-slate">{m.description}</p>
				<p class="mt-2 text-xs font-bold uppercase {m.available ? 'text-success' : 'text-slate'}">{m.available ? t('modules.ready') : t('modules.soon')}</p>
			</div>
			{#if m.core}
				<span class="shrink-0 rounded-full bg-surface px-2.5 py-1 text-xs font-bold text-slate">{t('modules.core')}</span>
			{:else}
				<button
					role="switch"
					aria-checked={m.enabled}
					aria-label={moduleLabel(m)}
					disabled={!canManage || pending === m.key}
					onclick={() => toggle(m)}
					class="relative h-7 w-12 shrink-0 rounded-full transition disabled:opacity-50 {m.enabled ? 'bg-ink' : 'bg-rule-2'}"
				>
					<span class="absolute top-1 left-1 size-5 rounded-full bg-paper shadow transition {m.enabled ? 'translate-x-5' : ''}"></span>
				</button>
			{/if}
		</li>
	{/each}
</ul>
{/if}
