<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { roleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, problem, type Grid, type RoleRow } from './roles.ts';

	// A new role: a name and a role to copy (its modules can be changed right after).
	let {
		open = $bindable(false),
		roles,
		oncreated
	}: { open?: boolean; roles: RoleRow[]; oncreated: (grid: Grid, name: string) => void } = $props();

	let name = $state('');
	let copyFrom = $state('');
	let busy = $state(false);
	let error = $state('');
	let nameError = $state('');

	// The owner can't be copied (the server starts such a copy empty), so it isn't offered.
	const sources = $derived(roles.filter((r) => r.key !== 'owner'));

	$effect(() => {
		if (!open) return;
		name = '';
		error = nameError = '';
		copyFrom = sources.find((r) => r.key === 'team_member')?.id ?? sources.at(-1)?.id ?? '';
	});

	async function create(event: SubmitEvent) {
		event.preventDefault();
		const clean = name.trim();
		if (!clean) {
			nameError = t('roles.new.name_needed');
			return;
		}
		busy = true;
		error = nameError = '';
		const res = await call(api.POST('/api/roles/modules/', { body: { name: clean, ...(copyFrom ? { copy_from: copyFrom } : {}) } }));
		busy = false;
		if (!res.data) {
			error = problem(res);
			return;
		}
		oncreated(res.data as unknown as Grid, clean);
		open = false;
	}
</script>

<Sheet bind:open title={t('roles.new')}>
	<form class="flex flex-col gap-5" onsubmit={create}>
		<Field label={t('roles.new.name')} id="new-role-name" error={nameError}>
			<input id="new-role-name" class="input min-h-11" maxlength="60" placeholder={t('roles.new.name_ph')} bind:value={name} aria-invalid={!!nameError} />
		</Field>
		<Field label={t('roles.new.copy')} id="new-role-copy" hint={t('roles.new.hint')}>
			<select id="new-role-copy" class="input min-h-11" bind:value={copyFrom}>
				{#each sources as r (r.id)}<option value={r.id}>{roleLabel(r, app.template)}</option>{/each}
				<option value="">{t('roles.new.blank')}</option>
			</select>
		</Field>
		{#if error}<Notice kind="danger">{error}</Notice>{/if}
		<Button type="submit" class="min-h-12 w-full text-base" loading={busy}>{t('roles.new.create')}</Button>
	</form>
</Sheet>
