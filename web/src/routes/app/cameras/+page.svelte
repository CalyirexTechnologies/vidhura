<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import AlertsTab from './AlertsTab.svelte';
	import FrigateTab from './FrigateTab.svelte';
	import CamerasTab from './CamerasTab.svelte';
	import HistoryTab from './HistoryTab.svelte';
	import LoadError from './LoadError.svelte';
	import LiveTab from './LiveTab.svelte';
	import OverviewTab from './OverviewTab.svelte';
	import { call, problem, type Camera, type Check, type Tab } from './cameras.ts';

	// Floor intelligence: any camera, phone or shared screen sends a frame and the AI says what it sees.
	// The server shows each person only the cameras meant for them (owner only, owner and managers, everyone at work).
	const canManage = $derived(app.can('floor.cameras.manage'));
	const canSee = $derived(app.can('floor.cameras.view') || app.can('floor.cameras.team') || canManage);
	const teamOnly = $derived(!canManage && !app.can('floor.cameras.view') && app.can('floor.cameras.team'));

	const tabs = $derived(
		(
			[
				['overview', canSee],
				['live', canSee],
				['alerts', canSee],
				['history', canSee],
				['cameras', canManage]
			] as [Tab, boolean][]
		)
			.filter(([, allowed]) => allowed)
			.map(([key]) => key)
	);

	let chosen = $state<string>(page.url.searchParams.get('tab') ?? '');
	const tab = $derived<Tab | undefined>((tabs as string[]).includes(chosen) ? (chosen as Tab) : tabs[0]);

	function choose(next: Tab) {
		chosen = next;
		const url = new URL(page.url.href);
		url.searchParams.set('tab', next);
		goto(url, { replace: true, shallow: true });
	}

	function onTabKey(event: KeyboardEvent) {
		if (!tab) return;
		const i = tabs.indexOf(tab);
		const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		event.preventDefault();
		const next = tabs[(i + step + tabs.length) % tabs.length];
		choose(next);
		document.getElementById(`cam-tab-${next}`)?.focus();
	}

	// ---- cameras, shared by every tab ----
	let cameras = $state<Camera[]>([]);
	let loading = $state(true);
	let error = $state('');
	let cameraId = $state('');
	let version = $state(0); // bumped after each check, so the overview and history catch up
	let adding = $state(false);

	async function loadCameras() {
		loading = true;
		const res = await call(api.GET('/api/cctv/cameras/'));
		loading = false;
		if (res.data) {
			cameras = res.data;
			error = '';
		} else error = problem(res);
	}

	$effect(() => {
		if (app.session && canSee) untrack(loadCameras);
	});

	function open(next: Tab, id?: string) {
		if (id) cameraId = id;
		if (next === 'cameras' && !cameras.length) adding = true;
		choose(next);
	}

	function saved(camera: Camera) {
		const at = cameras.findIndex((c) => c.id === camera.id);
		cameras = at >= 0 ? cameras.map((c) => (c.id === camera.id ? camera : c)) : [...cameras, camera].sort((a, b) => a.name.localeCompare(b.name));
		version++;
	}

	function checked(check: Check) {
		const at = new Date(check.created_at).toISOString();
		cameras = cameras.map((c) => (c.id === check.camera ? { ...c, last_checked_at: at } : c));
		version++;
	}

	// The live view stays open in the background once started, so "Keep checking" goes on while you look at
	// the other tabs. It stops when you leave this page.
	let liveOpened = $state(false);
	$effect(() => {
		if (tab === 'live') liveOpened = true;
	});
</script>

<PageHeader eyebrow={app.session?.tenant.name} title={t('cam.title')} intro={teamOnly ? t('cam.intro_team') : t('cam.intro')} />

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !tab}
	<Notice kind="warning">{t('cam.no_access')}</Notice>
{:else}
	{#if tabs.length > 1}
		<div class="mb-6">
			<div class="flex flex-wrap gap-1 rounded-xl bg-surface p-1 sm:inline-flex" role="tablist" aria-label={t('cam.title')}>
				{#each tabs as key (key)}
					<button
						id="cam-tab-{key}"
						type="button"
						role="tab"
						aria-selected={tab === key}
						aria-controls="cam-panel-{key}"
						tabindex={tab === key ? 0 : -1}
						onclick={() => choose(key)}
						onkeydown={onTabKey}
						class="min-h-10 flex-auto rounded-lg px-3 py-2 text-sm font-bold whitespace-nowrap transition sm:flex-none sm:px-5 {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
					>{t(`cam.tab.${key}`)}</button>
				{/each}
			</div>
		</div>
	{/if}

	{#if error && tab !== 'cameras'}<div class="mb-4"><LoadError message={error} onretry={loadCameras} /></div>{/if}

	{#if liveOpened}
		<div id="cam-panel-live" role="tabpanel" aria-labelledby={tabs.length > 1 ? 'cam-tab-live' : undefined} hidden={tab !== 'live'}>
			<LiveTab {cameras} {loading} bind:cameraId {canManage} onadd={() => open('cameras')} onchecked={checked} oncamera={saved} onalerts={() => choose('alerts')} />
		</div>
	{/if}

	{#if tab !== 'live'}
		<div id="cam-panel-{tab}" role="tabpanel" aria-labelledby={tabs.length > 1 ? `cam-tab-${tab}` : undefined}>
			{#if tab === 'overview'}
				<FrigateTab />
				<OverviewTab {cameras} {version} {canManage} onopen={open} />
			{:else if tab === 'alerts'}
				<AlertsTab {cameras} {version} />
			{:else if tab === 'history'}
				<HistoryTab {cameras} bind:cameraId {version} />
			{:else}
				<CamerasTab {cameras} {loading} {error} bind:adding onreload={loadCameras} onsaved={saved} />
			{/if}
		</div>
	{/if}
{/if}
