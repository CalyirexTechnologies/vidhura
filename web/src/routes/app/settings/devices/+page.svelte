<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatDateTime } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { deviceKindLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import QRCode from 'qrcode';

	type Device = components['schemas']['Device'];
	const KINDS = ['counter', 'tablet', 'phone', 'kitchen_display'] as const;

	let devices = $state<Device[]>([]);
	let open = $state(false);
	let form = $state({ name: '', kind: 'counter' as (typeof KINDS)[number], location: '' });
	let fields = $state<FieldErrors>({});
	let token = $state('');
	let copied = $state(false);
	let qr = $state('');
	$effect(() => {
		if (!token) return;
		// The URL fragment (#…) never reaches any server log.
		QRCode.toString(`${location.origin}/counter#link=${token}`, { type: 'svg', margin: 1, width: 220 }).then((svg) => (qr = svg));
	});
	let busy = $state(false);
	const locations = $derived(app.session?.locations ?? []);

	async function load() {
		const { data } = await api.GET('/api/devices/');
		devices = data ?? [];
	}

	function start() {
		form = { name: '', kind: 'counter', location: locations[0]?.id ?? '' };
		fields = {};
		token = '';
		open = true;
	}

	async function register(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		const { data, error } = await api.POST('/api/devices/', { body: form });
		busy = false;
		if (error || !data) {
			fields = readError(error).fields;
			return;
		}
		token = data.token; // shown once; only its hash is stored
		await load();
	}

	async function deactivate(d: Device) {
		await api.POST('/api/devices/{id}/deactivate/', { params: { path: { id: d.id } } });
		await load();
	}

	async function copy() {
		await navigator.clipboard.writeText(token);
		copied = true;
		setTimeout(() => (copied = false), 2000);
	}

	onMount(load);
	// Staff who open this page by its address get a plain notice, not a broken page.
	const canSee = $derived(app.can('business.devices.manage'));
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('devices.title')} intro={t('devices.intro')}>
	{#snippet actions()}<Button onclick={start}>{t('devices.register')}</Button>{/snippet}
</PageHeader>

{#if app.session && !canSee}
	<Notice kind="warning">{t('common.no_access')}</Notice>
{:else}

{#if !devices.length}
	<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('devices.empty')}</p>
{:else}
	<ul class="grid gap-3 md:grid-cols-2">
		{#each devices as d (d.id)}
			<li class="flex items-center justify-between gap-3 rounded-2xl bg-paper p-5 ring-1 ring-rule {d.is_active ? '' : 'opacity-60'}">
				<div>
					<p class="font-extrabold">{d.name}</p>
					<p class="text-sm text-slate">{deviceKindLabel(d.kind ?? 'counter')} · {d.location_name}</p>
					<p class="text-xs text-slate">{t('devices.last_seen')}: {d.last_seen_at ? formatDateTime(d.last_seen_at) : t('devices.never')}</p>
				</div>
				{#if d.is_active}
					<Button variant="danger" onclick={() => deactivate(d)}>{t('devices.deactivate')}</Button>
				{:else}
					<span class="text-sm font-semibold text-slate">{t('devices.inactive')}</span>
				{/if}
			</li>
		{/each}
	</ul>
{/if}

<Sheet bind:open title={t('devices.register')}>
	{#if token}
		<div class="flex flex-col gap-4">
			<Notice kind="warning">{t('devices.token_hint')}</Notice>
			<p class="eyebrow">{t('devices.token_title')}</p>
			{#if qr}<div class="mx-auto w-56 rounded-xl bg-paper p-2 ring-1 ring-rule">{@html qr}</div>{/if}
			<p class="text-center text-sm text-slate">{t('devices.qr_hint')}</p>
			<code class="rounded-xl bg-surface p-4 text-sm break-all">{token}</code>
			<div class="flex justify-end gap-2">
				<Button variant="secondary" onclick={copy}>{copied ? t('common.copied') : t('common.copy')}</Button>
				<Button onclick={() => (open = false)}>{t('common.close')}</Button>
			</div>
		</div>
	{:else}
		<form class="flex flex-col gap-4" onsubmit={register}>
			<Field id="dname" label={t('devices.name')} error={fields.name}>
				<input id="dname" class="input" bind:value={form.name} placeholder="Counter 1" required />
			</Field>
			<Field id="dkind" label={t('devices.kind')}>
				<select id="dkind" class="input" bind:value={form.kind}>
					{#each KINDS as k (k)}<option value={k}>{deviceKindLabel(k)}</option>{/each}
				</select>
			</Field>
			<Field id="dloc" label={t('devices.location')} error={fields.location}>
				<select id="dloc" class="input" bind:value={form.location} required>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			</Field>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
				<Button type="submit" loading={busy}>{t('devices.register')}</Button>
			</div>
		</form>
	{/if}
</Sheet>
{/if}
