<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { roleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import LevelPicker from './LevelPicker.svelte';
	import NewRoleSheet from './NewRoleSheet.svelte';
	import RoleSheet from './RoleSheet.svelte';
	import {
		call,
		LEVEL_DOT,
		LEVEL_STYLE,
		LEVELS,
		levelLabel,
		membersLabel,
		moduleName,
		optionsFor,
		problem,
		type Grid,
		type Level,
		type ModuleInfo,
		type Perms,
		type RoleRow
	} from './roles.ts';

	// Roles as modules: each role is a row of modules with a level each (Off, View, Use, Manage) instead of a long
	// permission list. A matrix on wide screens; on phones a list of roles that opens one role's modules.
	let grid = $state<Grid | null>(null);
	let loadError = $state('');
	let error = $state('');
	let saving = $state('');
	let toast = $state<{ text: string; undo?: () => void } | null>(null);
	let confirm = $state<{ role: RoleRow; key: string; level: Level } | null>(null);
	let openId = $state('');
	let roleOpen = $state(false);
	let newOpen = $state(false);
	let perms = $state<Perms | null>(null);
	let permsFailed = $state(false);

	const canManage = $derived(app.can('people.roles.manage'));
	const myKey = $derived(app.session?.membership.role.key ?? '');
	const iAmOwner = $derived(myKey === 'owner');
	const myRow = $derived(grid?.roles.find((r) => r.key === myKey));
	const vocab = $derived(app.session?.tenant.vocabulary ?? {});
	const openRole = $derived(grid?.roles.find((r) => r.id === openId) ?? null);

	const name = (m: ModuleInfo) => moduleName(m, app.template, vocab);

	/** Owners change any role but their own; others only roles at or below theirs (the server checks again). */
	function editable(r: RoleRow): boolean {
		if (!canManage || !r.editable) return false;
		return iAmOwner || (!!myRow && r.rank >= myRow.rank);
	}

	function noteFor(r: RoleRow): string {
		if (r.key === 'owner') return t('roles.owner_locked');
		if (!canManage) return t('roles.read_only');
		if (!editable(r)) return t('roles.above_you');
		return '';
	}

	/** The highest level someone can give in a module: what their own role has there (the owner: anything). */
	function max(key: string): number {
		if (iAmOwner || !myRow) return LEVELS.length - 1;
		return LEVELS.indexOf(myRow.modules[key]?.level ?? 'off');
	}

	async function load() {
		const res = await call(api.GET('/api/roles/modules/'));
		if (res.data) {
			grid = res.data as unknown as Grid;
			loadError = '';
		} else loadError = problem(res);
	}

	/** Each role's permissions (they change with every level) and the catalogue (loaded once). */
	async function loadPerms() {
		permsFailed = false;
		const [r, p] = await Promise.all([call(api.GET('/api/roles/')), perms ? Promise.resolve({ data: perms.catalog }) : call(api.GET('/api/permissions/'))]);
		if (r.data && p.data) perms = { roles: r.data, catalog: p.data };
		else permsFailed = true;
	}

	onMount(() => {
		load();
		loadPerms();
	});

	async function setLevel(role: RoleRow, key: string, level: Level, confirmed = false, isUndo = false) {
		const cell = role.modules[key];
		if (!cell || (cell.level === level && !cell.custom)) return;
		// A fine-tuned module loses its fine-tuning when a level is picked: ask first.
		if (cell.custom && !confirmed) {
			toast = null;
			confirm = { role, key, level };
			return;
		}
		confirm = null;
		toast = null;
		error = '';
		const before = { ...cell };
		const id = role.id;
		saving = `${id}:${key}`;
		const res = await call(api.PUT('/api/roles/{id}/modules/', { params: { path: { id } }, body: { levels: { [key]: level } } }));
		saving = '';
		if (!res.data) {
			error = problem(res);
			return;
		}
		grid = res.data as unknown as Grid;
		loadPerms();
		const m = grid.modules.find((x) => x.key === key);
		toast = {
			text: t('roles.saved', { role: roleLabel(role, app.template), module: m ? name(m) : key, level: levelLabel(level) }),
			// Undo puts the old level back; a fine-tuned one can't be put back exactly, so it has no undo.
			undo:
				isUndo || before.custom
					? undefined
					: () => {
							const again = grid?.roles.find((x) => x.id === id);
							if (again) setLevel(again, key, before.level, true, true);
						}
		};
	}

	// The note at the bottom goes away by itself after a while.
	$effect(() => {
		if (!toast) return;
		const shown = toast;
		const id = setTimeout(() => toast === shown && (toast = null), 8000);
		return () => clearTimeout(id);
	});

	function openRoleSheet(r: RoleRow) {
		openId = r.id;
		roleOpen = true;
	}

	function created(next: Grid, roleName: string) {
		const before = new Set(grid?.roles.map((r) => r.id) ?? []);
		grid = next;
		loadPerms();
		const added = next.roles.find((r) => !before.has(r.id) && r.name === roleName) ?? next.roles.find((r) => !before.has(r.id));
		if (added) {
			toast = { text: t('roles.new.created', { role: roleLabel(added, app.template) }) };
			openRoleSheet(added);
		}
	}

	const activeCount = (r: RoleRow) => Object.values(r.modules).filter((c) => c.level !== 'off').length;
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('roles.title')} intro={t('roles.modules_intro')}>
	{#snippet actions()}
		{#if canManage && grid}
			<Button class="min-h-11" onclick={() => (newOpen = true)}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M10.75 4.75a.75.75 0 0 0-1.5 0v4.5h-4.5a.75.75 0 0 0 0 1.5h4.5v4.5a.75.75 0 0 0 1.5 0v-4.5h4.5a.75.75 0 0 0 0-1.5h-4.5v-4.5Z" /></svg>
				{t('roles.new')}
			</Button>
		{/if}
	{/snippet}
</PageHeader>

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if loadError && !grid}
	<Notice kind="danger">
		{loadError}
		<button type="button" class="ml-1 min-h-11 font-bold underline underline-offset-2" onclick={load}>{t('common.retry')}</button>
	</Notice>
{:else if !grid}
	<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
		{#each [0, 1, 2, 3] as i (i)}<div class="h-16 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
{:else}
	<div class="pb-24 sm:pb-0">
		{#if !canManage}<div class="mb-4"><Notice kind="info">{t('roles.read_only')}</Notice></div>{/if}
		{#if error}<div class="mb-4"><Notice kind="danger">{error}</Notice></div>{/if}

		<section class="mb-5" aria-labelledby="roles-levels">
			<h2 id="roles-levels" class="sr-only">{t('roles.levels_title')}</h2>
			<ul class="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:flex sm:flex-wrap sm:gap-x-6">
				{#each LEVELS as l (l)}
					<li class="flex items-center gap-2">
						<span class="inline-flex min-h-6 items-center rounded-md px-2 text-xs font-bold {LEVEL_STYLE[l]}">{levelLabel(l)}</span>
						<span class="text-slate">{t(`roles.level_hint.${l}`)}</span>
					</li>
				{/each}
				<li class="col-span-2 flex items-center gap-2 sm:col-span-1">
					<span class="size-2.5 rounded-full bg-warning" aria-hidden="true"></span>
					<span class="text-slate">{t('roles.fine_tuned')}</span>
				</li>
			</ul>
		</section>

		<!-- Wide screens: every role against every module. The table scrolls sideways inside its card, never the page. -->
		<div class="hidden overflow-x-auto rounded-2xl bg-paper ring-1 ring-rule [scrollbar-width:thin] md:block">
			<table class="min-w-full border-separate border-spacing-0 text-sm">
				<thead>
					<tr>
						<th scope="col" class="sticky left-0 z-10 min-w-[11.5rem] border-r border-b border-rule bg-paper px-4 py-3 text-left align-bottom">
							<span class="eyebrow">{t('roles.role')}</span>
						</th>
						{#each grid.modules as m (m.key)}
							<th scope="col" class="border-b border-rule px-2.5 py-3 text-left align-bottom font-bold whitespace-nowrap" title={m.description}>{name(m)}</th>
						{/each}
					</tr>
				</thead>
				<tbody>
					{#each grid.roles as r (r.id)}
						{@const canEdit = editable(r)}
						<tr class="group">
							<th scope="row" class="sticky left-0 z-10 border-r border-b border-rule bg-paper px-2 py-1.5 text-left font-normal group-last:border-b-0 group-hover:bg-wash">
								<button
									type="button"
									class="flex min-h-11 w-full items-center gap-2 rounded-lg px-2 text-left hover:bg-surface"
									onclick={() => openRoleSheet(r)}
									aria-label={t('roles.open', { role: roleLabel(r, app.template) })}
								>
									<span class="min-w-0 flex-1">
										<span class="block truncate font-extrabold">{roleLabel(r, app.template)}</span>
										<span class="block text-xs text-slate">{membersLabel(r.members)}</span>
									</span>
									{#if r.key === 'owner' || (canManage && !canEdit)}
										<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
											><path fill-rule="evenodd" d="M10 1a4.5 4.5 0 0 0-4.5 4.5V9H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6a2 2 0 0 0-2-2h-.5V5.5A4.5 4.5 0 0 0 10 1Zm3 8V5.5a3 3 0 1 0-6 0V9h6Z" clip-rule="evenodd" /></svg
										>
									{/if}
								</button>
							</th>
							{#each grid.modules as m (m.key)}
								{@const cell = r.modules[m.key] ?? { level: 'off', custom: false }}
								<td class="border-b border-rule px-2 py-1.5 group-last:border-b-0 group-hover:bg-wash">
									<LevelPicker
										value={cell.level}
										custom={cell.custom}
										options={optionsFor(m)}
										label={`${roleLabel(r, app.template)}: ${name(m)}`}
										readonly={!canEdit}
										busy={saving === `${r.id}:${m.key}`}
										max={max(m.key)}
										onpick={(level) => setLevel(r, m.key, level)}
									/>
								</td>
							{/each}
						</tr>
					{/each}
				</tbody>
			</table>
		</div>

		<!-- Phones: one card per role; tapping it opens that role's modules. -->
		<ul class="flex flex-col gap-2 md:hidden">
			{#each grid.roles as r (r.id)}
				<li>
					<button type="button" class="flex min-h-16 w-full items-center gap-3 rounded-2xl bg-paper p-4 text-left ring-1 ring-rule transition hover:ring-rule-2" onclick={() => openRoleSheet(r)}>
						<span class="min-w-0 flex-1">
							<span class="flex items-center gap-1.5 font-extrabold">
								<span class="truncate">{roleLabel(r, app.template)}</span>
								{#if r.key === 'owner'}
									<svg viewBox="0 0 20 20" class="size-3.5 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
										><path fill-rule="evenodd" d="M10 1a4.5 4.5 0 0 0-4.5 4.5V9H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6a2 2 0 0 0-2-2h-.5V5.5A4.5 4.5 0 0 0 10 1Zm3 8V5.5a3 3 0 1 0-6 0V9h6Z" clip-rule="evenodd" /></svg
									>
								{/if}
							</span>
							<span class="block text-sm text-slate">
								{membersLabel(r.members)} · {t('roles.n_modules', { n: formatNumber(activeCount(r)), total: formatNumber(grid.modules.length) })}
							</span>
							<span class="mt-2 flex flex-wrap gap-1" aria-hidden="true">
								{#each grid.modules as m (m.key)}
									{@const cell = r.modules[m.key]}
									<span class="size-2.5 rounded-sm {LEVEL_DOT[cell?.level ?? 'off']}"></span>
								{/each}
							</span>
						</span>
						<svg viewBox="0 0 20 20" class="size-5 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
							><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
						>
					</button>
				</li>
			{/each}
		</ul>
	</div>
{/if}

{#if confirm || toast}
	<div class="pointer-events-none fixed inset-x-0 bottom-20 z-[60] flex justify-center px-4 sm:bottom-6" role="status" aria-live="polite">
		<div class="pointer-events-auto flex max-w-xl flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl bg-ink px-4 py-3 text-sm text-paper shadow-2xl ring-1 ring-white/10">
			{#if confirm}
				{@const c = confirm}
				{@const m = grid?.modules.find((x) => x.key === c.key)}
				<p class="min-w-0 flex-1 basis-60">{t('roles.confirm', { module: m ? name(m) : c.key, role: roleLabel(c.role, app.template), level: levelLabel(c.level) })}</p>
				<div class="flex gap-2">
					<button type="button" class="min-h-11 rounded-lg px-3 font-bold text-on-dark-2 hover:bg-white/10" onclick={() => (confirm = null)}>{t('roles.confirm_no')}</button>
					<button type="button" class="min-h-11 rounded-lg bg-paper px-3 font-bold text-ink hover:bg-surface" onclick={() => setLevel(c.role, c.key, c.level, true)}>
						{t('roles.confirm_yes', { level: levelLabel(c.level) })}
					</button>
				</div>
			{:else if toast}
				<p class="flex min-w-0 flex-1 items-center gap-2">
					<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-success-100" fill="currentColor" aria-hidden="true"
						><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
					>
					{toast.text}
				</p>
				{#if toast.undo}
					<button type="button" class="min-h-11 rounded-lg px-3 font-bold text-paper underline underline-offset-4 hover:bg-white/10" onclick={() => toast?.undo?.()}>{t('roles.undo')}</button>
				{/if}
			{/if}
		</div>
	</div>
{/if}

<RoleSheet
	bind:open={roleOpen}
	role={openRole}
	modules={grid?.modules ?? []}
	{perms}
	{permsFailed}
	onretry={loadPerms}
	editable={openRole ? editable(openRole) : false}
	note={openRole ? noteFor(openRole) : ''}
	{saving}
	{max}
	{name}
	onpick={setLevel}
/>
<NewRoleSheet bind:open={newOpen} roles={grid?.roles ?? []} oncreated={created} />
