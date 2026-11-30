<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import CheckCard from './CheckCard.svelte';
	import LoadError from './LoadError.svelte';
	import { areaLabel, asCheck, call, isTestCamera, problem, type Camera, type Check } from './cameras.ts';

	// The last 30 checks from one camera, newest first.
	let { cameras, cameraId = $bindable(), version }: { cameras: Camera[]; cameraId: string; version: number } = $props();

	const camera = $derived(cameras.find((c) => c.id === cameraId) ?? cameras.find((c) => c.is_active !== false) ?? cameras[0] ?? null);

	let checks = $state<Check[]>([]);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(id: string) {
		const mine = ++seq;
		loading = true;
		const res = await call(api.GET('/api/cctv/cameras/{id}/checks/', { params: { path: { id } } }));
		if (mine !== seq) return;
		loading = false;
		if (res.data) {
			checks = res.data.map(asCheck);
			error = '';
		} else error = problem(res);
	}

	$effect(() => {
		const id = camera?.id;
		void version;
		if (id) untrack(() => load(id));
	});
</script>

{#if !cameras.length}
	<p class="rounded-2xl bg-paper p-6 text-slate ring-1 ring-rule">{t('cam.live.no_cameras')}</p>
{:else}
	<div class="mb-5 flex max-w-md flex-col gap-1.5">
		<label for="cam-history-camera" class="text-sm font-semibold text-ink-2">{t('cam.history.which')}</label>
		<select id="cam-history-camera" class="input font-semibold" value={camera?.id} onchange={(e) => (cameraId = e.currentTarget.value)}>
			{#each cameras as c (c.id)}<option value={c.id}>{c.name} · {c.location_name} · {areaLabel(c.area ?? 'tables')}{isTestCamera(c) ? ` · ${t('cam.test.badge')}` : ''}</option>{/each}
		</select>
	</div>

	{#if error}<div class="mb-4"><LoadError message={error} onretry={() => camera && load(camera.id)} /></div>{/if}

	{#if loading && !checks.length}
		<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
			{#each [0, 1, 2] as i (i)}<div class="h-32 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
		</div>
	{:else if !checks.length && !error}
		<p class="rounded-2xl bg-paper p-6 text-slate ring-1 ring-rule">{t('cam.history.none')}</p>
	{:else}
		<p class="mb-3 text-sm text-slate">{t('cam.history.intro')}</p>
		<ul class="grid gap-3 xl:grid-cols-2 {loading ? 'opacity-60' : ''}" aria-busy={loading}>
			{#each checks as check (check.id)}
				<li class="min-w-0"><CheckCard {check} /></li>
			{/each}
		</ul>
	{/if}
{/if}
