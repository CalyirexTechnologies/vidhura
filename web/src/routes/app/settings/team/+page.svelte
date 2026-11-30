<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { roleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	type Member = components['schemas']['Member'];
	type Role = components['schemas']['Role'];
	type MemberView = Member & {
		user: { id: string; name: string; phone: string; pin_only: boolean };
		role: { id: string; key: string; name: string; rank: number };
	};

	let members = $state<MemberView[]>([]);
	let roles = $state<Role[]>([]);
	let loading = $state(true);
	let loadError = $state('');
	let noAccess = $state(false);
	let notice = $state('');

	let open = $state(false);
	let editing = $state<MemberView | null>(null);
	let form = $state({ pin_only: false, pin: '', name: '', phone: '', role_id: '', title: '', all_locations: false, location_ids: [] as string[], status: 'active' });
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let busy = $state(false);

	let pinOpen = $state(false);
	let pinFor = $state<MemberView | null>(null);
	let pin = $state('');
	let pinError = $state('');

	const canManage = $derived(app.can('people.members.manage'));
	const locations = $derived(app.session?.locations ?? []);
	const assignable = $derived(roles.filter((r) => r.assignable));
	// Owner, Manager and Team member first; everything else under "More roles".
	const MAIN_ROLES = ['owner', 'location_manager', 'team_member'];
	const mainRoles = $derived(MAIN_ROLES.map((k) => assignable.find((r) => r.key === k)).filter((r) => r !== undefined));
	const moreRoles = $derived(assignable.filter((r) => !MAIN_ROLES.includes(r.key)));
	const myId = $derived(app.session?.membership.id);

	async function load() {
		loading = true;
		const [m, r] = await Promise.all([api.GET('/api/members/'), api.GET('/api/roles/')]);
		loading = false;
		noAccess = m.response.status === 403;
		if (!m.response.ok && !noAccess) loadError = t('common.error');
		members = (m.data ?? []) as MemberView[];
		roles = r.data ?? [];
	}

	function start(member: MemberView | null) {
		editing = member;
		form = member
			? { pin_only: member.user.pin_only, pin: '', name: member.user.name, phone: member.user.phone, role_id: member.role.id, title: member.title ?? '', all_locations: member.all_locations ?? false, location_ids: [...member.location_ids], status: member.status ?? 'active' }
			: { pin_only: false, pin: '', name: '', phone: '', role_id: assignable.find((r) => r.key === 'team_member')?.id ?? assignable.find((r) => r.default_scope === 'assigned')?.id ?? '', title: '', all_locations: false, location_ids: locations.length === 1 ? [locations[0].id] : [], status: 'active' };
		fields = {};
		formError = '';
		open = true;
	}

	function toggleLocation(id: string) {
		form.location_ids = form.location_ids.includes(id) ? form.location_ids.filter((x) => x !== id) : [...form.location_ids, id];
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		const scope = { all_locations: form.all_locations, location_ids: form.all_locations ? [] : form.location_ids };
		const { error } = editing
			? await api.PATCH('/api/members/{id}/', {
					params: { path: { id: editing.id } },
					body: { role_id: form.role_id, title: form.title, status: form.status as 'active' | 'suspended', ...scope }
				})
			: await api.POST('/api/members/', { body: { name: form.name, phone: form.pin_only ? null : form.phone, pin: form.pin_only ? form.pin : '', role_id: form.role_id, title: form.title, ...scope } });
		busy = false;
		if (error) {
			const parsed = readError(error);
			fields = parsed.fields;
			formError = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		notice = editing ? t('common.saved') : t('team.added', { name: form.name });
		open = false;
		await load();
	}

	function startPin(member: MemberView) {
		pinFor = member;
		pin = '';
		pinError = '';
		pinOpen = true;
	}

	async function savePin(event: SubmitEvent) {
		event.preventDefault();
		if (!pinFor) return;
		busy = true;
		const { error } = await api.POST('/api/members/{id}/pin/', { params: { path: { id: pinFor.id } }, body: { pin } });
		busy = false;
		if (error) {
			const parsed = readError(error);
			pinError = parsed.fields.pin || parsed.message || t('common.error');
			return;
		}
		pinOpen = false;
		notice = t('common.saved');
		await load();
	}

	const where = (m: MemberView) =>
		m.all_locations ? t('common.all_locations') : locations.filter((l) => m.location_ids.includes(l.id)).map((l) => l.name).join(', ') || '…';

	onMount(load);
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('team.title')} intro={t('team.intro')}>
	{#snippet actions()}
		{#if canManage}<Button onclick={() => start(null)}>{t('team.invite')}</Button>{/if}
	{/snippet}
</PageHeader>

{#if notice}<div class="mb-4"><Notice kind="success">{notice}</Notice></div>{/if}

{#if loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if noAccess}
	<Notice kind="warning">{t('team.no_access')}</Notice>
{:else if loadError}
	<Notice kind="danger">{loadError}</Notice>
{:else}
	<div class="overflow-hidden rounded-2xl bg-paper ring-1 ring-rule">
		<table class="w-full text-left text-sm">
			<thead class="bg-surface/60 text-xs text-slate uppercase">
				<tr>
					<th class="px-4 py-3">{t('team.name')}</th>
					<th class="hidden px-4 py-3 md:table-cell">{t('team.role')}</th>
					<th class="hidden px-4 py-3 lg:table-cell">{t('team.where')}</th>
					<th class="px-4 py-3"></th>
				</tr>
			</thead>
			<tbody class="divide-y divide-rule">
				{#each members as m (m.id)}
					<tr class={m.status === 'suspended' ? 'opacity-60' : ''}>
						<td class="px-4 py-3">
							<p class="font-bold">
								{m.user.name || m.user.phone}
								{#if m.id === myId}<span class="ml-1 text-xs font-semibold text-accent-txt">({t('team.you')})</span>{/if}
							</p>
							<p class="text-slate tabular">{m.user.pin_only ? t('team.pin_only_badge') : m.user.phone}{m.title ? ` · ${m.title}` : ''}</p>
							<p class="text-slate md:hidden">{roleLabel(m.role, app.template)}</p>
						</td>
						<td class="hidden px-4 py-3 font-semibold md:table-cell">
							{roleLabel(m.role, app.template)}
							{#if m.status === 'suspended'}<span class="ml-1 rounded bg-surface px-1.5 text-xs">{t('team.status.suspended')}</span>{/if}
							{#if m.status === 'invited'}<span class="ml-1 rounded bg-info-100 px-1.5 text-xs text-info">{t('team.status.invited')}</span>{/if}
						</td>
						<td class="hidden px-4 py-3 text-slate lg:table-cell">{where(m)}</td>
						<td class="space-y-1 px-4 py-3 text-right md:space-y-0 md:whitespace-nowrap">
							{#if m.has_pin}<span class="mr-2 text-xs font-semibold text-success">✓ {t('team.has_pin')}</span>{/if}
							{#if canManage || m.id === myId}
								<Button variant="ghost" onclick={() => startPin(m)}>{t('team.set_pin')}</Button>
							{/if}
							{#if canManage && m.id !== myId}
								<Button variant="secondary" onclick={() => start(m)}>{t('common.edit')}</Button>
							{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
		{#if members.length <= 1}<p class="border-t border-rule px-4 py-6 text-center text-slate">{t('team.empty')}</p>{/if}
	</div>
{/if}

<Sheet bind:open title={editing ? t('team.edit') : t('team.invite')}>
	<form class="flex flex-col gap-4" onsubmit={save}>
		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
		{#if !editing}
			<Field id="mname" label={t('team.name')} error={fields.name}>
				<input id="mname" class="input" bind:value={form.name} required />
			</Field>
			<label class="flex items-center gap-2 text-sm font-semibold"><input type="checkbox" class="size-4 accent-ink" bind:checked={form.pin_only} /> {t('team.pin_only')}</label>
			{#if form.pin_only}
				<Field id="mpin" label={t('team.pin')} hint={t('team.pin_hint')} error={fields.pin}>
					<input id="mpin" class="input tabular" type="password" inputmode="numeric" maxlength="6" bind:value={form.pin} required />
				</Field>
			{:else}
				<Field id="mphone" label={t('team.phone')} error={fields.phone}>
					<input id="mphone" class="input tabular" type="tel" bind:value={form.phone} placeholder="98765 43210" required />
				</Field>
			{/if}
		{:else}
			<p class="font-bold">{editing.user.name} <span class="font-normal text-slate tabular">{editing.user.phone}</span></p>
		{/if}
		<Field id="mrole" label={t('team.role')} error={fields.role_id}>
			<select id="mrole" class="input" bind:value={form.role_id} required>
				<optgroup label={t('team.main_roles')}>
					{#each mainRoles as r (r.id)}<option value={r.id}>{roleLabel(r, app.template)}</option>{/each}
				</optgroup>
				{#if moreRoles.length}
					<optgroup label={t('team.more_roles')}>
						{#each moreRoles as r (r.id)}<option value={r.id}>{roleLabel(r, app.template)}</option>{/each}
					</optgroup>
				{/if}
			</select>
		</Field>
		<Field id="mtitle" label={t('team.job_title')} optional={t('common.optional')}>
			<input id="mtitle" class="input" bind:value={form.title} />
		</Field>
		<fieldset class="flex flex-col gap-2">
			<legend class="mb-1 text-sm font-semibold text-ink-2">{t('team.where')}</legend>
			<label class="flex items-center gap-2 text-sm"><input type="checkbox" class="size-4 accent-ink" bind:checked={form.all_locations} /> {t('common.all_locations')}</label>
			{#if !form.all_locations}
				{#each locations as loc (loc.id)}
					<label class="flex items-center gap-2 pl-6 text-sm">
						<input type="checkbox" class="size-4 accent-ink" checked={form.location_ids.includes(loc.id)} onchange={() => toggleLocation(loc.id)} />
						{loc.name}
					</label>
				{/each}
			{/if}
			{#if fields.location_ids}<p class="text-sm text-danger">{fields.location_ids}</p>{/if}
		</fieldset>
		{#if editing}
			<label class="flex items-center gap-2 text-sm font-semibold">
				<input type="checkbox" class="size-4 accent-ink" checked={form.status === 'suspended'} onchange={(e) => (form.status = (e.currentTarget as HTMLInputElement).checked ? 'suspended' : 'active')} />
				{t('team.suspend')}
			</label>
		{/if}
		<div class="mt-2 flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{t('common.save')}</Button>
		</div>
	</form>
</Sheet>

<Sheet bind:open={pinOpen} title={t('team.set_pin')}>
	<form class="flex flex-col gap-4" onsubmit={savePin}>
		<p class="font-bold">{pinFor?.user.name}</p>
		<Field id="pin" label={t('team.pin')} hint={t('team.pin_hint')} error={pinError}>
			<input id="pin" class="input text-center text-2xl font-bold tracking-[0.4em] tabular" type="password" inputmode="numeric" maxlength="6" bind:value={pin} required />
		</Field>
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (pinOpen = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{t('common.save')}</Button>
		</div>
	</form>
</Sheet>
