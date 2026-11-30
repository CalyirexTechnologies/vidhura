<script lang="ts">
	// Set up: add a floor (Ground floor, Terrace), rename one, or remove it. Removing keeps its tables, without a floor.
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, problem, type Group } from './floor.ts';

	let {
		open = $bindable(false),
		floor,
		location,
		position,
		onsaved,
		onremoved
	}: {
		open?: boolean;
		/** The floor to rename or remove, or null to add one. */
		floor: Group | null;
		location: string;
		position: number;
		onsaved: (id: string) => Promise<void>;
		onremoved: () => Promise<void>;
	} = $props();

	let name = $state('');
	let fields = $state<FieldErrors>({});
	let error = $state('');
	let busy = $state('');
	let confirmRemove = $state(false);

	let shown = '';
	$effect(() => {
		const key = open ? (floor?.id ?? 'new') : '';
		if (key === shown) return;
		shown = key;
		if (key)
			untrack(() => {
				name = floor?.name ?? '';
				fields = {};
				error = '';
				confirmRemove = false;
			});
	});

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		busy = 'save';
		fields = {};
		error = '';
		const id = floor?.id;
		const res = id
			? await call(api.PATCH('/api/floors/{id}/', { params: { path: { id } }, body: { name: name.trim(), is_active: true } }))
			: await call(api.POST('/api/floors/', { body: { location, name: name.trim(), position, is_active: true } }));
		busy = '';
		if (!res.ok || !res.data) {
			const read = readError(res.error);
			fields = read.fields;
			error = read.message || (Object.keys(read.fields).length ? '' : problem(res));
			return;
		}
		await onsaved(res.data.id);
		open = false;
	}

	async function remove() {
		const id = floor?.id;
		if (!id || busy) return;
		busy = 'remove';
		error = '';
		const res = await call(api.DELETE('/api/floors/{id}/', { params: { path: { id } } }));
		busy = '';
		if (!res.ok) {
			error = problem(res);
			return;
		}
		await onremoved();
		open = false;
	}
</script>

<Sheet bind:open title={floor ? t('floor.edit_floor_named', { name: floor.name }) : t('floor.add_floor_title')}>
	<form class="flex flex-col gap-4" onsubmit={save}>
		{#if error}<Notice kind="danger">{error}</Notice>{/if}
		<Field id="ff-name" label={t('floor.floor_name')} error={fields.name} hint={floor ? '' : t('floor.floor_hint')}>
			<input id="ff-name" class="input" bind:value={name} placeholder={t('floor.floor_placeholder')} required maxlength="60" aria-invalid={!!fields.name} />
		</Field>
		<div class="flex justify-end gap-2">
			<Button variant="ghost" class="min-h-11" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" class="min-h-11" loading={busy === 'save'}>{floor ? t('common.save') : t('common.add')}</Button>
		</div>
	</form>

	{#if floor?.id}
		<div class="mt-8 border-t border-rule pt-5">
			{#if confirmRemove}
				<p class="mb-3 text-sm text-ink-2">
					{floor.tables.length === 0
						? t('floor.remove_floor_empty', { name: floor.name })
						: floor.tables.length === 1
							? t('floor.remove_floor_confirm_one', { name: floor.name })
							: t('floor.remove_floor_confirm', { name: floor.name, count: formatNumber(floor.tables.length) })}
				</p>
				<div class="flex justify-end gap-2">
					<Button variant="ghost" class="min-h-11" onclick={() => (confirmRemove = false)}>{t('common.cancel')}</Button>
					<Button variant="danger" class="min-h-11" loading={busy === 'remove'} onclick={remove}>{t('floor.remove_yes')}</Button>
				</div>
			{:else}
				<Button variant="danger" class="min-h-11" onclick={() => (confirmRemove = true)}>{t('floor.remove_floor')}</Button>
			{/if}
		</div>
	{/if}
</Sheet>
