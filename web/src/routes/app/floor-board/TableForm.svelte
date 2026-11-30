<script lang="ts">
	// Set up: add a table to a floor, or change its name, seats, kind, floor and cleaning time.
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, KINDS, kindLabel, kindText, problem, seatsFor, type Group, type Kind, type Resource } from './floor.ts';
	import Seats from './Seats.svelte';

	let {
		open = $bindable(false),
		resource,
		location,
		floors,
		floor,
		kind,
		suggested,
		position,
		onsaved
	}: {
		open?: boolean;
		/** The table to change, or null to add one. */
		resource: Resource | null;
		location: string;
		/** The real floors at this location. */
		floors: Group[];
		/** The floor a new table goes on (the one on screen). */
		floor: string | null;
		kind: Kind;
		suggested: string;
		position: number;
		onsaved: () => Promise<void>;
	} = $props();

	let form = $state({ name: '', kind: 'table' as Kind, capacity: 4, cleanup_minutes: 5, floor: '' });
	let fields = $state<FieldErrors>({});
	let error = $state('');
	let saving = $state(false);

	let shown = '';
	$effect(() => {
		const key = open ? (resource?.id ?? 'new') : '';
		if (key === shown) return;
		shown = key;
		if (key) untrack(fill);
	});

	function fill() {
		fields = {};
		error = '';
		form = resource
			? {
					name: resource.name,
					kind: resource.kind ?? 'other',
					capacity: resource.capacity ?? 1,
					cleanup_minutes: resource.cleanup_minutes ?? 5,
					floor: resource.floor ?? ''
				}
			: { name: suggested, kind, capacity: kind === 'table' ? 4 : 1, cleanup_minutes: 5, floor: floor ?? '' };
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (saving) return;
		saving = true;
		fields = {};
		error = '';
		const body = {
			name: form.name.trim(),
			kind: form.kind,
			capacity: Math.max(1, Math.round(Number(form.capacity) || 1)),
			cleanup_minutes: Math.max(0, Math.round(Number(form.cleanup_minutes) || 0)),
			floor: form.floor || null
		};
		const res = resource
			? await call(api.PATCH('/api/resources/{id}/', { params: { path: { id: resource.id } }, body }))
			: await call(api.POST('/api/resources/', { body: { ...body, location, position, is_active: true } }));
		saving = false;
		if (!res.ok) {
			const read = readError(res.error);
			fields = read.fields;
			error = read.message || (Object.keys(read.fields).length ? '' : problem(res));
			return;
		}
		await onsaved();
		open = false;
	}
</script>

<Sheet bind:open title={resource ? t('floor.edit_table', { name: resource.name }) : kindText('floor.add_kind', form.kind)}>
	<form class="flex flex-col gap-4" onsubmit={save}>
		{#if error}<Notice kind="danger">{error}</Notice>{/if}
		<Field id="tf-name" label={t('floor.name')} error={fields.name}>
			<input id="tf-name" class="input" bind:value={form.name} placeholder={suggested} required aria-invalid={!!fields.name} />
		</Field>
		<div class="grid grid-cols-2 gap-4">
			<Field id="tf-kind" label={t('floor.kind')} error={fields.kind}>
				<select id="tf-kind" class="input" bind:value={form.kind}>{#each KINDS as k (k)}<option value={k}>{kindLabel(k)}</option>{/each}</select>
			</Field>
			<Field id="tf-seats" label={t('floor.capacity')} error={fields.capacity}>
				<input id="tf-seats" type="number" inputmode="numeric" min="1" max="60" class="input tabular" bind:value={form.capacity} />
			</Field>
		</div>
		{#if Number(form.capacity) > 1}
			<div class="flex justify-center rounded-2xl bg-wash py-4" aria-hidden="true">
				<Seats seats={seatsFor(Math.min(Math.max(1, Math.round(Number(form.capacity) || 1)), 60), 0)} tone="success" />
			</div>
		{/if}
		{#if floors.length}
			<Field id="tf-floor" label={t('floor.floor')} error={fields.floor}>
				<select id="tf-floor" class="input" bind:value={form.floor}>
					{#each floors as f (f.id)}<option value={f.id}>{f.name}</option>{/each}
					<option value="">{t('floor.no_floor')}</option>
				</select>
			</Field>
		{/if}
		<Field id="tf-clean" label={t('floor.cleanup_minutes')} error={fields.cleanup_minutes} hint={t('floor.cleanup_hint', { n: formatNumber(Number(form.cleanup_minutes) || 0) })}>
			<input id="tf-clean" type="number" inputmode="numeric" min="0" class="input tabular" bind:value={form.cleanup_minutes} />
		</Field>
		<div class="flex justify-end gap-2">
			<Button variant="ghost" class="min-h-11" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" class="min-h-11" loading={saving}>{resource ? t('common.save') : t('common.add')}</Button>
		</div>
	</form>
</Sheet>
