<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { roleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, problemText, wallClock } from '../../todo/todo.ts';
	import ChecklistEditor from './ChecklistEditor.svelte';
	import { whenLabel, type Checklist, type Person, type Role, type Template } from './checklists.ts';
	import Library from './Library.svelte';

	let lists = $state<Checklist[]>([]);
	let templates = $state<Template[]>([]);
	let roles = $state<Role[]>([]);
	let people = $state<Person[]>([]);
	let loading = $state(true);
	let loadError = $state('');
	let open = $state(false);
	let editing = $state<Checklist | null>(null);
	let session = $state(0); // a fresh editor every time the sheet opens
	let flash = $state('');

	const canManage = $derived(app.can('tasks.checklists.manage'));

	async function load() {
		const [l, tp] = await Promise.all([call(api.GET('/api/checklists/')), call(api.GET('/api/checklists/templates/'))]);
		loading = false;
		if (l.data) lists = l.data;
		else loadError = problemText(l);
		if (tp.data) templates = tp.data.filter(fits);
	}

	/** Roles and people for "who does it". Quietly left out when this person can't see the team. */
	async function loadTeam() {
		const [r, m] = await Promise.all([call(api.GET('/api/roles/')), call(api.GET('/api/members/'))]);
		roles = (r.data ?? []).filter((x) => x.key !== 'ai_manager');
		people = (m.data ?? [])
			.filter((x) => x.status !== 'suspended')
			.map((x) => ({ id: x.id, name: String((x.user as { name?: string }).name ?? ''), roleKey: String((x.role as { key?: string }).key ?? '') }))
			.filter((p) => p.name)
			.sort((a, b) => a.name.localeCompare(b.name));
	}

	// The library is shared by every kind of business; leave out lists that plainly don't fit this one.
	const ONLY_FOR: Record<string, string[]> = { salon_hygiene: ['salon'], coffee_machine: ['cafe'], fssai_daily: ['cafe', 'bakery'] };
	const fits = (tpl: Template) => tpl.installed || !ONLY_FOR[tpl.key] || ONLY_FOR[tpl.key].includes(app.template);

	function start(c: Checklist | null) {
		editing = c;
		session++;
		open = true;
	}

	function say(text: string) {
		flash = text;
		setTimeout(() => (flash = ''), 6000);
	}

	async function saved(c: Checklist) {
		open = false;
		say(t(editing ? 'cl.edit.saved' : 'cl.edit.created', { name: c.name }));
		await load();
	}

	async function added(c: Checklist) {
		say(t('cl.lib.added_flash', { name: c.name }));
		await load();
	}

	function whoLabel(c: Checklist): string {
		if (c.assignee_member) return people.find((p) => p.id === c.assignee_member)?.name ?? t('cl.edit.a_person');
		if (c.assignee_role) {
			const role = roles.find((r) => r.id === c.assignee_role);
			return role ? roleLabel(role, app.template) : t('cl.edit.a_role');
		}
		return t('cl.edit.anyone');
	}

	const extras = (c: Checklist) => ({
		readings: c.items.filter((i) => i.reading_label).length,
		photos: c.items.filter((i) => i.photo_required).length,
		critical: c.items.filter((i) => i.critical).length
	});

	$effect(() => {
		if (!app.session) return;
		untrack(() => {
			load();
			loadTeam();
		});
	});
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('checklists.title')} intro={t('cl.settings_intro')}>
	{#snippet actions()}{#if canManage}<Button onclick={() => start(null)}>{t('checklists.add')}</Button>{/if}{/snippet}
</PageHeader>

{#if app.session && !canManage}
	<Notice kind="warning">{t('cl.no_access')}</Notice>
{:else}
	{#if flash}
		<div class="pointer-events-none fixed inset-x-4 bottom-24 z-30 mx-auto flex max-w-md justify-center">
			<div class="pointer-events-auto w-full shadow-lg"><Notice kind="success">{flash}</Notice></div>
		</div>
	{/if}

	{#if loading}
		<p class="text-slate">{t('common.loading')}</p>
	{:else if loadError}
		<Notice kind="danger">{loadError}</Notice>
	{:else}
		<ul class="grid gap-3 md:grid-cols-2">
			{#each lists as c (c.id)}
				{@const x = extras(c)}
				<li>
					<button
						onclick={() => start(c)}
						class="flex h-full w-full items-start justify-between gap-3 rounded-2xl bg-paper p-4 text-left ring-1 ring-rule transition hover:ring-rule-2 sm:p-5 {c.is_active ? '' : 'opacity-60'}"
					>
						<span class="min-w-0">
							<span class="block font-extrabold">{c.name}</span>
							<span class="block text-sm text-slate">{whenLabel(c)}</span>
							<span class="block text-sm text-slate">{whoLabel(c)}{c.grace_minutes && c.recurrence !== 'on_demand' ? ` · ${t('cl.late_after', { n: c.grace_minutes })}` : ''}</span>
							<span class="mt-2 flex flex-wrap gap-1.5 text-xs font-semibold">
								<span class="rounded-full bg-surface px-2 py-0.5 text-ink-2">{t('checklists.steps', { count: c.item_count ?? c.items.length })}</span>
								{#if x.readings}<span class="rounded-full bg-info-100 px-2 py-0.5 text-info">{t('cl.n_readings', { count: x.readings })}</span>{/if}
								{#if x.photos}<span class="rounded-full bg-info-100 px-2 py-0.5 text-info">{t('cl.n_photos', { count: x.photos })}{c.proof_by ? ` · ${t('proof.photos_by', { time: wallClock(c.proof_by) })}` : ''}</span>{/if}
								{#if x.critical}<span class="rounded-full bg-danger-100 px-2 py-0.5 text-danger">{t('cl.n_critical', { count: x.critical })}</span>{/if}
								{#if c.needs_signoff}<span class="rounded-full bg-success-100 px-2 py-0.5 text-success">{t('cl.chip.signoff')}</span>{/if}
								{#if !c.is_active}<span class="rounded-full bg-surface px-2 py-0.5 text-slate">{t('cl.paused')}</span>{/if}
							</span>
						</span>
						<span class="shrink-0 text-sm font-bold text-accent-txt">{t('common.edit')}</span>
					</button>
				</li>
			{/each}
		</ul>

		{#if templates.length}<Library {templates} onadded={added} />{/if}
	{/if}
{/if}

<Sheet bind:open title={editing ? t('checklists.edit') : t('checklists.add')}>
	{#key session}
		<ChecklistEditor checklist={editing} {roles} {people} onsaved={saved} oncancel={() => (open = false)} />
	{/key}
</Sheet>
