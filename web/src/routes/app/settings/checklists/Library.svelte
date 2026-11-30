<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { call, problemText } from '../../todo/todo.ts';
	import { whenLabel, type Checklist, type Template } from './checklists.ts';

	// Ready-made lists (food safety, fridge log, machine care...) to add in one tap and then change.
	let { templates, onadded }: { templates: Template[]; onadded: (c: Checklist) => void } = $props();

	let adding = $state('');
	let error = $state('');

	async function add(key: string) {
		adding = key;
		error = '';
		const res = await call(api.POST('/api/checklists/templates/', { body: { key } }));
		adding = '';
		if (res.data) onadded(res.data);
		else error = problemText(res);
	}
</script>

<section class="mt-10" aria-labelledby="library-title">
	<h2 id="library-title" class="text-xl font-bold">{t('cl.lib.title')}</h2>
	<p class="mt-1 mb-4 max-w-xl text-slate">{t('cl.lib.intro')}</p>
	{#if error}<div class="mb-3"><Notice kind="danger">{error}</Notice></div>{/if}
	<ul class="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
		{#each templates as tpl (tpl.key)}
			<li class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule">
				<div class="min-w-0 flex-1">
					<p class="font-bold">{tpl.name}</p>
					<p class="mt-1 text-sm leading-relaxed text-ink-2">{tpl.about}</p>
					<p class="mt-2 text-xs text-slate">
						{t('checklists.steps', { count: tpl.items })} · {whenLabel({ recurrence: tpl.recurrence, due_time: tpl.due_time })}
					</p>
				</div>
				<div class="flex items-center justify-end">
					{#if tpl.installed}
						<span class="inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold text-success">
							<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
								><path d="m5 10.5 3.2 3.2L15 7" /></svg
							>
							{t('cl.lib.added')}
						</span>
					{:else}
						<Button variant="secondary" class="min-h-11" loading={adding === tpl.key} disabled={!!adding && adding !== tpl.key} onclick={() => add(tpl.key)}>
							+ {t('common.add')}
						</Button>
					{/if}
				</div>
			</li>
		{/each}
	</ul>
</section>
