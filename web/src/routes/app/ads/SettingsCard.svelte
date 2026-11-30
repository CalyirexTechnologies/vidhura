<script lang="ts">
	// Ad settings: ads on or off, partner brands allowed or not, and categories that never show. Each change saves.
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import { CATEGORIES, categoryLabel, run, sayProblem, type Category, type Overview, type Settings } from './ads.ts';

	let { settings, canEdit, onsaved }: { settings: Settings; canEdit: boolean; onsaved: (overview: Overview) => void } = $props();

	let saving = $state(false);
	let saved = $state(false);
	let problem = $state('');
	/** What is on screen while a change saves (the server's copy comes back through onsaved). */
	let local = $state<Settings | null>(null);
	const view = $derived(local ?? settings);
	let savedTimer: ReturnType<typeof setTimeout> | undefined;

	async function save(next: Settings) {
		if (!canEdit) return;
		local = next;
		saving = true;
		saved = false;
		problem = '';
		const res = await run(api.PUT('/api/ads/', { body: next }));
		saving = false;
		local = null;
		if (!res.data) {
			problem = sayProblem(res.problem);
			return;
		}
		onsaved(res.data as unknown as Overview);
		saved = true;
		clearTimeout(savedTimer);
		savedTimer = setTimeout(() => (saved = false), 2500);
	}

	const toggleBlocked = (c: Category) =>
		save({ ...view, blocked: view.blocked.includes(c) ? view.blocked.filter((x) => x !== c) : CATEGORIES.filter((x) => x === c || view.blocked.includes(x)) });
</script>

{#snippet toggle(id: string, on: boolean, label: string, hint: string, disabled: boolean, change: (on: boolean) => void)}
	<div class="flex items-start justify-between gap-4 py-4 first:pt-0">
		<div class="min-w-0">
			<p id="{id}-label" class="font-semibold">{label}</p>
			<p id="{id}-hint" class="text-sm text-slate">{hint}</p>
		</div>
		<button
			type="button"
			role="switch"
			aria-checked={on}
			aria-labelledby="{id}-label"
			aria-describedby="{id}-hint"
			{disabled}
			onclick={() => change(!on)}
			class="relative inline-flex h-11 w-16 shrink-0 items-center rounded-full p-1 transition disabled:cursor-not-allowed disabled:opacity-50"
		>
			<span class="absolute inset-x-1 inset-y-2 rounded-full transition {on ? 'bg-ink' : 'bg-rule-2'}" aria-hidden="true"></span>
			<span class="relative size-6 rounded-full bg-paper shadow-sm transition-transform {on ? 'translate-x-7' : 'translate-x-1'}" aria-hidden="true"></span>
		</button>
	</div>
{/snippet}

<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6" aria-labelledby="ads-settings" aria-busy={saving}>
	<div class="mb-4 flex items-center justify-between gap-3">
		<h2 id="ads-settings" class="text-xl font-bold">{t('ads.settings.title')}</h2>
		<p class="text-sm font-semibold text-slate" role="status">{saving ? t('common.saving') : saved ? t('common.saved') : ''}</p>
	</div>
	{#if problem}<div class="mb-4"><Notice kind="danger">{problem}</Notice></div>{/if}
	<div class="divide-y divide-rule">
		{@render toggle('ads-enabled', view.enabled, t('ads.settings.enabled'), t('ads.settings.enabled_hint'), !canEdit || saving, (on) => save({ ...view, enabled: on }))}
		{@render toggle('ads-partners', view.partners, t('ads.settings.partners'), t('ads.settings.partners_hint'), !canEdit || saving || !view.enabled, (on) => save({ ...view, partners: on }))}
		<div class="pt-4">
			<p id="ads-blocked-label" class="font-semibold">{t('ads.settings.blocked')}</p>
			<p class="mb-3 text-sm text-slate">{t('ads.settings.blocked_hint')}</p>
			<ul class="flex flex-wrap gap-2" aria-labelledby="ads-blocked-label">
				{#each CATEGORIES as c (c)}
					{@const off = view.blocked.includes(c)}
					<li>
						<button
							type="button"
							aria-pressed={off}
							disabled={!canEdit || saving}
							onclick={() => toggleBlocked(c)}
							class="inline-flex min-h-11 items-center gap-1.5 rounded-full px-4 text-sm font-semibold whitespace-nowrap ring-1 transition disabled:cursor-not-allowed disabled:opacity-60 {off
								? 'bg-ink text-paper ring-ink'
								: 'bg-paper text-ink-2 ring-rule-2 hover:bg-wash'}"
						>
							{#if off}
								<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="10" cy="10" r="6.5" /><path d="m5.5 14.5 9-9" /></svg>
							{/if}
							{categoryLabel(c)}
						</button>
					</li>
				{/each}
			</ul>
		</div>
	</div>
</section>
