<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { roleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Sheet from '#lib/ui/Sheet.svelte';
	import LevelPicker from './LevelPicker.svelte';
	import { expandPatterns, membersLabel, optionsFor, whatItAllows, type Level, type ModuleInfo, type Perms, type RoleRow } from './roles.ts';

	// One role, module by module: a level for each with a line on what it lets them do. On phones this is the editor;
	// everywhere it also has the Advanced list of every permission underneath.
	let {
		open = $bindable(false),
		role,
		modules,
		perms,
		permsFailed = false,
		editable,
		note = '',
		saving = '',
		max,
		name,
		onpick,
		onretry
	}: {
		open?: boolean;
		role: RoleRow | null;
		modules: ModuleInfo[];
		/** Every role's permissions and the permission catalogue (GET /api/roles/, /api/permissions/), when loaded. */
		perms: Perms | null;
		permsFailed?: boolean;
		editable: boolean;
		note?: string;
		saving?: string;
		max: (moduleKey: string) => number;
		name: (m: ModuleInfo) => string;
		onpick: (role: RoleRow, moduleKey: string, level: Level) => void;
		onretry: () => void;
	} = $props();

	const granted = $derived.by(() => {
		const full = perms?.roles.find((r) => r.id === role?.id);
		if (!perms || !full) return null;
		return expandPatterns(full.permissions, perms.catalog.map((p) => p.code));
	});
	const byModule = $derived(
		modules.map((m) => ({ m, perms: (perms?.catalog ?? []).filter((p) => p.module === m.key) })).filter((g) => g.perms.length)
	);

	/** A fine-tuned module lists exactly what the role has there; otherwise what its level gives. */
	function what(m: ModuleInfo, level: Level, custom: boolean): string {
		if (!custom || !granted || !perms) return whatItAllows(m, level);
		const have = perms.catalog.filter((p) => p.module === m.key && granted.has(p.code)).map((p) => p.label);
		return have.length ? have.join(' · ') : t('roles.what.off');
	}

	const title = $derived(role ? roleLabel(role, app.template) : '');
</script>

<Sheet bind:open {title}>
	{#if role}
		<div class="flex flex-col gap-4">
			<div class="text-sm text-slate">
				{#if role.description}<p>{role.description}</p>{/if}
				<p class="font-semibold">{membersLabel(role.members)}</p>
			</div>
			{#if note}
				<p class="flex items-start gap-2 rounded-xl bg-wash px-3.5 py-3 text-sm text-ink-2">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
						><path fill-rule="evenodd" d="M10 1a4.5 4.5 0 0 0-4.5 4.5V9H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6a2 2 0 0 0-2-2h-.5V5.5A4.5 4.5 0 0 0 10 1Zm3 8V5.5a3 3 0 1 0-6 0V9h6Z" clip-rule="evenodd" /></svg
					>
					{note}
				</p>
			{/if}

			<ul class="divide-y divide-rule">
				{#each modules as m (m.key)}
					{@const cell = role.modules[m.key] ?? { level: 'off', custom: false }}
					<li class="py-3.5">
						<div class="flex items-start justify-between gap-3">
							<div class="min-w-0">
								<p class="font-bold">{name(m)}</p>
								{#if cell.custom}
									<p class="mt-0.5 flex items-center gap-1.5 text-xs font-semibold text-warning" title={t('roles.fine_tuned_tip')}>
										<span class="size-2 rounded-full bg-warning" aria-hidden="true"></span>{t('roles.fine_tuned')}
									</p>
								{/if}
							</div>
							{#if !editable}<LevelPicker readonly marker={false} value={cell.level} custom={cell.custom} options={optionsFor(m)} label={name(m)} />{/if}
						</div>
						{#if editable}
							<div class="mt-2">
								<LevelPicker
									wide
									marker={false}
									value={cell.level}
									custom={cell.custom}
									options={optionsFor(m)}
									label={`${title}: ${name(m)}`}
									busy={saving === `${role.id}:${m.key}`}
									max={max(m.key)}
									onpick={(level) => onpick(role, m.key, level)}
								/>
							</div>
						{/if}
						<p class="mt-2 text-sm leading-snug text-slate">{what(m, cell.level, cell.custom)}</p>
					</li>
				{/each}
			</ul>

			<details class="group rounded-xl bg-wash ring-1 ring-rule">
				<summary class="flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 px-4 py-2.5 font-bold">
					{t('roles.advanced')}
					<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition group-open:rotate-90" fill="currentColor" aria-hidden="true"
						><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
					>
				</summary>
				<div class="border-t border-rule px-4 py-3">
					<p class="mb-3 text-sm text-slate">{t('roles.advanced_hint')}</p>
					{#if permsFailed && !perms}
						<p class="text-sm text-danger">
							{t('roles.load_failed')}
							<button type="button" class="ml-1 min-h-11 font-bold underline underline-offset-2" onclick={onretry}>{t('common.retry')}</button>
						</p>
					{:else if !granted}
						<p class="text-sm text-slate">{t('common.loading')}</p>
					{:else}
						<div class="flex flex-col gap-4">
							{#each byModule as g (g.m.key)}
								<div>
									<p class="eyebrow mb-1">{name(g.m)}</p>
									<ul class="flex flex-col gap-0.5 text-sm">
										{#each g.perms as p (p.code)}
											{@const has = granted.has(p.code)}
											<li class="flex items-start gap-2 {has ? 'text-ink' : 'text-slate line-through decoration-rule-2'}">
												<span aria-hidden="true" class="mt-0.5 w-3 shrink-0 {has ? 'text-success' : 'text-rule-2'}">{has ? '✓' : '–'}</span>
												<span class="sr-only">{has ? t('common.yes') : t('common.no')}:</span>
												<span>{p.label}</span>
												{#if p.sensitive}<span class="rounded bg-warning-100 px-1.5 text-[0.65rem] font-bold text-warning uppercase no-underline">{t('roles.sensitive')}</span>{/if}
											</li>
										{/each}
									</ul>
								</div>
							{/each}
						</div>
					{/if}
				</div>
			</details>
		</div>
	{/if}
</Sheet>
