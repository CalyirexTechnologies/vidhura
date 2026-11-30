<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	type Location = components['schemas']['Location'];
	type State = components['schemas']['StateOut'];
	type Form = components['schemas']['LocationRequest'];

	const blank = (): Form => ({ name: '', code: '', address_line1: '', city: '', state_code: '29', pincode: '', gst_scheme: 'regular', gstin: '', fssai_number: '', phone: '', is_active: true, latitude: null, longitude: null, clock_radius_m: 100 });

	let locating = $state(false);
	let locateError = $state('');
	function useMyPosition() {
		locateError = '';
		if (!navigator.geolocation) {
			locateError = t('locations.geo_unsupported');
			return;
		}
		locating = true;
		navigator.geolocation.getCurrentPosition(
			(pos) => {
				locating = false;
				form.latitude = pos.coords.latitude.toFixed(6);
				form.longitude = pos.coords.longitude.toFixed(6);
			},
			() => {
				locating = false;
				locateError = t('locations.geo_denied');
			},
			{ enableHighAccuracy: true, timeout: 10000 }
		);
	}

	let items = $state<Location[]>([]);
	let states = $state<State[]>([]);
	let loading = $state(true);
	let loadError = $state('');
	let open = $state(false);
	let editing = $state<Location | null>(null);
	let form = $state<Form>(blank());
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let busy = $state(false);
	const canManage = $derived(app.can('business.locations.manage'));

	async function load() {
		loading = true;
		const [locs, st] = await Promise.all([api.GET('/api/locations/'), api.GET('/api/meta/states/')]);
		loading = false;
		if (!locs.response.ok) loadError = t('common.error');
		items = locs.data ?? [];
		states = st.data ?? [];
	}

	function start(location: Location | null) {
		editing = location;
		form = location ? { ...location } : blank();
		fields = {};
		formError = '';
		open = true;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		const body = { ...form, gstin: (form.gstin ?? '').trim().toUpperCase() };
		const { error } = editing
			? await api.PATCH('/api/locations/{id}/', { params: { path: { id: editing.id } }, body })
			: await api.POST('/api/locations/', { body });
		busy = false;
		if (error) {
			const parsed = readError(error);
			fields = parsed.fields;
			formError = parsed.message;
			return;
		}
		open = false;
		await Promise.all([load(), app.loadSession()]);
	}

	onMount(load);
	// Staff who open this page by its address get a plain notice, not a broken page.
	const canSee = $derived(app.can('business.locations.view'));
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('locations.title')} intro={t('locations.intro')}>
	{#snippet actions()}
		{#if canManage}<Button onclick={() => start(null)}>{t('locations.add')}</Button>{/if}
	{/snippet}
</PageHeader>

{#if app.session && !canSee}
	<Notice kind="warning">{t('common.no_access')}</Notice>
{:else}

{#if loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if loadError}
	<Notice kind="danger">{loadError}</Notice>
{:else if !items.length}
	<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('locations.empty')}</p>
{:else}
	<ul class="grid gap-3 md:grid-cols-2">
		{#each items as loc (loc.id)}
			<li class="flex flex-col gap-2 rounded-2xl bg-paper p-5 ring-1 ring-rule">
				<div class="flex items-start justify-between gap-3">
					<div>
						<p class="text-lg font-extrabold">{loc.name} <span class="ml-1 rounded bg-surface px-1.5 py-0.5 text-xs font-bold text-slate">{loc.code}</span></p>
						<p class="text-sm text-slate">{[loc.address_line1, loc.city, loc.state_name, loc.pincode].filter(Boolean).join(', ')}</p>
					</div>
					<span class="rounded-full px-2.5 py-1 text-xs font-bold {loc.is_active ? 'bg-success-100 text-success' : 'bg-surface text-slate'}">
						{loc.is_active ? t('locations.active') : t('locations.inactive')}
					</span>
				</div>
				<p class="text-sm font-semibold tabular {loc.gstin ? 'text-ink-2' : 'text-slate'}">GSTIN: {loc.gstin || t('locations.no_gstin')}</p>
				{#if canManage}
					<div><Button variant="secondary" onclick={() => start(loc)}>{t('common.edit')}</Button></div>
				{/if}
			</li>
		{/each}
	</ul>
{/if}

<Sheet bind:open title={editing ? t('locations.edit') : t('locations.add')}>
	<form class="flex flex-col gap-4" onsubmit={save}>
		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
		<Field id="name" label={t('locations.name')} error={fields.name}>
			<input id="name" class="input" bind:value={form.name} required />
		</Field>
		<Field id="code" label={t('locations.code')} optional={t('common.optional')} hint={t('locations.code_hint')} error={fields.code}>
			<input id="code" class="input uppercase" bind:value={form.code} maxlength="12" />
		</Field>
		<Field id="addr" label={t('locations.address')} optional={t('common.optional')} error={fields.address_line1}>
			<input id="addr" class="input" bind:value={form.address_line1} />
		</Field>
		<div class="grid grid-cols-2 gap-4">
			<Field id="city" label={t('onboarding.city')} error={fields.city}>
				<input id="city" class="input" bind:value={form.city} required />
			</Field>
			<Field id="pin" label={t('locations.pincode')} error={fields.pincode}>
				<input id="pin" class="input tabular" bind:value={form.pincode} inputmode="numeric" maxlength="6" />
			</Field>
		</div>
		<Field id="state" label={t('onboarding.state')} error={fields.state_code}>
			<select id="state" class="input" bind:value={form.state_code} required>
				{#each states as s (s.code)}<option value={s.code}>{s.name}</option>{/each}
			</select>
		</Field>
		<Field id="scheme" label={t('locations.gst_scheme')} error={fields.gst_scheme}>
			<select id="scheme" class="input" bind:value={form.gst_scheme}>
				<option value="regular">{t('gst.regular')}</option>
				<option value="composition">{t('gst.composition')}</option>
				<option value="unregistered">{t('gst.unregistered')}</option>
			</select>
		</Field>
		<Field id="fssai" label={t('locations.fssai')} optional={t('common.optional')} hint={t('locations.fssai_hint')} error={fields.fssai_number}>
			<input id="fssai" class="input tabular" bind:value={form.fssai_number} inputmode="numeric" maxlength="14" />
		</Field>
		<Field id="gstin" label={t('locations.gstin')} optional={t('common.optional')} error={fields.gstin}>
			<input id="gstin" class="input uppercase tabular" bind:value={form.gstin} maxlength="15" aria-invalid={!!fields.gstin} />
		</Field>
		<fieldset class="flex flex-col gap-3 rounded-xl bg-wash p-4">
			<legend class="text-sm font-semibold text-ink-2">{t('locations.clock_title')}</legend>
			<p class="text-sm text-slate">{t('locations.clock_hint')}</p>
			<div class="grid grid-cols-2 gap-3">
				<Field id="lat" label={t('locations.latitude')} error={fields.latitude}>
					<input id="lat" class="input tabular" bind:value={form.latitude} inputmode="decimal" placeholder="12.971600" />
				</Field>
				<Field id="lng" label={t('locations.longitude')} error={fields.longitude}>
					<input id="lng" class="input tabular" bind:value={form.longitude} inputmode="decimal" placeholder="77.594600" />
				</Field>
			</div>
			{#if locateError}<Notice kind="warning">{locateError}</Notice>{/if}
			<Button variant="secondary" loading={locating} onclick={useMyPosition}>{t('locations.use_my_position')}</Button>
			<Field id="radius" label={t('locations.clock_radius')} error={fields.clock_radius_m}>
				<input id="radius" type="number" min="20" max="2000" class="input tabular" bind:value={form.clock_radius_m} />
			</Field>
		</fieldset>
		<label class="flex items-center gap-2 text-sm font-semibold">
			<input type="checkbox" class="size-4 accent-ink" bind:checked={form.is_active} />
			{t('locations.active')}
		</label>
		<div class="mt-2 flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{t('common.save')}</Button>
		</div>
	</form>
</Sheet>
{/if}
