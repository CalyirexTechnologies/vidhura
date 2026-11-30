<script lang="ts">
	// Live CCTV (backend: vision/): the recorder's live frame through the app about every second (paused while the
	// tab is hidden), the zone → table mapping, today's table visits with the till's timings, and the day's averages.
	// Frigate tracks anonymous people: counts and times only, nothing is identified and no picture is kept.
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import { clock, dur, peopleText, step, type FrigateCamera, type Timings, type Visit } from './frigate.ts';

	const FRAME_MS = 1000;
	const RETRY_MS = 3000;
	const DATA_MS = 10_000;

	const canSee = $derived(app.can('floor.cameras.view') || app.can('floor.cameras.team') || app.can('floor.cameras.manage'));

	let cameras = $state<FrigateCamera[]>([]);
	let chosen = $state('');
	const camera = $derived(cameras.find((c) => c.id === chosen) ?? cameras[0]);
	let visits = $state<Visit[]>([]);
	let timings = $state<Timings | null>(null);

	async function loadCameras() {
		const res = await api.GET('/api/vision/cameras/').catch(() => null);
		if (res?.data) cameras = res.data;
	}

	async function loadDay() {
		const cam = camera;
		if (!cam) return;
		const query = { camera: cam.id, trial: 'include' as const };
		const [v, s] = await Promise.all([
			api.GET('/api/vision/visits/', { params: { query } }).catch(() => null),
			api.GET('/api/vision/timings/', { params: { query } }).catch(() => null)
		]);
		if (cam.id !== camera?.id) return;
		if (v?.data) visits = v.data;
		if (s?.data) timings = s.data;
	}

	// ---- the live frame -------------------------------------------------------------------------------------------
	let frameUrl = $state('');
	let frameAt = $state('');
	let frameFailed = $state(false);
	let paused = $state(false);
	let hidden = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let busy = false;
	let alive = true;

	function later(ms: number) {
		clearTimeout(timer);
		if (alive && !paused && !hidden) timer = setTimeout(grab, ms);
	}

	async function grab() {
		const cam = camera;
		if (!alive || !cam || paused || hidden || busy) return;
		busy = true;
		const started = performance.now();
		try {
			const res = await api.GET('/api/vision/cameras/{id}/frame.jpg', { params: { path: { id: cam.id }, query: { h: 480 } }, parseAs: 'blob' });
			if (res.response.ok && res.data && cam.id === camera?.id) {
				const old = frameUrl;
				frameUrl = URL.createObjectURL(res.data as Blob);
				if (old) URL.revokeObjectURL(old);
				frameAt = res.response.headers.get('X-Frame-Fetched-At') ?? new Date().toISOString();
				frameFailed = false;
				busy = false;
				// The recorder takes about a second per picture over the tunnel: ask again as soon as a second has passed.
				return later(Math.max(100, FRAME_MS - (performance.now() - started)));
			}
			frameFailed = true;
		} catch {
			frameFailed = true;
		}
		busy = false;
		later(RETRY_MS);
	}

	function togglePause() {
		paused = !paused;
		if (paused) clearTimeout(timer);
		else grab();
	}

	onMount(() => {
		let data: ReturnType<typeof setInterval> | undefined;
		const onVisible = () => {
			hidden = document.hidden;
			if (hidden) clearTimeout(timer);
			else {
				grab();
				loadDay();
			}
		};
		(async () => {
			if (!canSee) return;
			await loadCameras();
			if (!alive || !cameras.length) return;
			grab();
			loadDay();
			data = setInterval(() => {
				if (document.hidden) return;
				loadDay();
				loadCameras();
			}, DATA_MS);
		})();
		document.addEventListener('visibilitychange', onVisible);
		return () => {
			alive = false;
			clearTimeout(timer);
			clearInterval(data);
			document.removeEventListener('visibilitychange', onVisible);
			if (frameUrl) URL.revokeObjectURL(frameUrl);
		};
	});

	function pick(id: string) {
		chosen = id;
		visits = [];
		timings = null;
		frameUrl = '';
		frameFailed = false;
		grab();
		loadDay();
	}

	// ---- what the camera's status means -----------------------------------------------------------------------------
	const offlineSince = $derived(camera && !camera.online ? (camera.last_ok_at ? clock(camera.last_ok_at) : '') : '');
	const tile = 'flex flex-col gap-1 rounded-2xl bg-paper p-4 ring-1 ring-rule';
	const averages = $derived(
		timings
			? [
					{ key: 'sat_to_order', value: timings.avg_sat_to_order_s, n: timings.n_sat_to_order_s },
					{ key: 'order_to_food', value: timings.avg_order_to_food_s, n: timings.n_order_to_food_s },
					{ key: 'bill_to_left', value: timings.avg_bill_to_left_s, n: timings.n_bill_to_left_s },
					{ key: 'turnover', value: timings.avg_turnaround_s, n: timings.n_turnaround_s },
					{ key: 'approach', value: timings.avg_first_approach_s, n: timings.n_first_approach_s }
				]
			: []
	);
</script>

{#if camera}
	<section class="mb-8" aria-labelledby="vis-title">
		<div class="mb-3 flex flex-wrap items-center justify-between gap-2">
			<div class="flex flex-wrap items-center gap-2">
				<h2 id="vis-title" class="text-lg font-extrabold">{t('vis.title')}</h2>
				{#if camera.is_trial}
					<span class="rounded-full bg-accent-100 px-2.5 py-1 text-xs font-bold text-accent-txt ring-1 ring-accent-200" title={t('vis.trial_hint')}>{t('vis.trial_badge')}</span>
				{/if}
			</div>
			{#if cameras.length > 1}
				<select class="min-h-10 rounded-lg bg-paper px-3 text-sm font-semibold ring-1 ring-rule-2" value={camera.id} onchange={(e) => pick(e.currentTarget.value)} aria-label={t('vis.title')}>
					{#each cameras as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
				</select>
			{/if}
		</div>

		<div class="overflow-hidden rounded-2xl bg-paper ring-1 ring-rule lg:grid lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
			<div class="relative aspect-[4/3] bg-band">
				{#if frameUrl}
					<img src={frameUrl} alt={t('vis.frame_alt', { name: camera.name })} class="absolute inset-0 h-full w-full object-contain" />
				{:else}
					<p class="absolute inset-0 grid place-items-center px-6 text-center text-sm font-semibold text-on-dark-2">
						{frameFailed ? t('vis.frame_offline') : t('vis.frame_loading')}
					</p>
				{/if}
				<div class="absolute top-3 left-3 flex items-center gap-2">
					<button
						type="button"
						onclick={togglePause}
						class="inline-flex min-h-9 items-center gap-1.5 rounded-full px-3 text-xs font-extrabold tracking-wide uppercase shadow-sm {paused || hidden ? 'bg-paper text-ink' : 'bg-accent text-on-dark'}"
						aria-pressed={paused}
						title={paused ? t('vis.resume') : t('vis.pause')}
					>
						<svg viewBox="0 0 24 24" class="size-4" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
							><path d="M3.5 8.5a2 2 0 0 1 2-2h1.8l1.5-2h6.4l1.5 2h1.8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-9Z" /><circle cx="12" cy="13" r="3.5" /></svg
						>
						{paused || hidden ? t('vis.paused') : t('vis.live')}
					</button>
				</div>
				{#if frameUrl && frameFailed}
					<p class="absolute inset-x-3 bottom-12 rounded-lg bg-ink/80 px-3 py-2 text-xs font-semibold text-on-dark" role="status">{t('vis.frame_offline')}</p>
				{/if}
				{#if frameAt}
					<p class="absolute right-3 bottom-3 rounded-md bg-ink/75 px-2 py-1 text-xs font-bold text-on-dark tabular">{t('vis.frame_at', { time: clock(frameAt, true) })}</p>
				{/if}
			</div>

			<div class="flex min-w-0 flex-col gap-4 p-4 sm:p-5">
				<div>
					<p class="text-base font-extrabold text-ink">{camera.is_trial ? t('vis.trial_of', { name: camera.name }) : camera.name}</p>
					<p class="text-sm text-slate">
						{camera.location_name}{#if camera.frigate_version}{' · '}{t('vis.status', { version: camera.frigate_version.split('-')[0], fps: formatNumber(camera.camera_fps ?? 0) })}{/if}
					</p>
				</div>

				{#if camera.detect_enabled === false}
					<Notice kind="warning">{t('vis.detect_off')}</Notice>
				{:else if !camera.last_poll_at}
					<Notice kind="info">{t('vis.never_polled')}</Notice>
				{:else if !camera.online}
					<Notice kind="warning">{t('vis.offline', { ago: offlineSince || '—' })}</Notice>
				{/if}

				<div>
					<h3 class="mb-1.5 text-sm font-bold text-ink-2">{t('vis.mapping')}</h3>
					<ul class="flex flex-col gap-1.5">
						{#each camera.zones as z (z.zone)}
							<li class="flex flex-wrap items-center gap-x-2 text-sm">
								<span class="rounded-md bg-surface px-2 py-0.5 font-mono text-xs font-semibold text-ink-2">{z.zone}</span>
								<span aria-hidden="true" class="text-slate">→</span>
								<span class="font-bold text-ink">{z.resource_name || t('vis.zone_unmapped')}</span>
							</li>
						{:else}
							<li class="text-sm text-slate">{t('vis.zone_unmapped')}</li>
						{/each}
					</ul>
				</div>

				<p class="text-xs leading-relaxed text-slate">{t('vis.guest_rule', { n: formatNumber(camera.guest_min_s ?? 60), gap: formatNumber(camera.join_gap_s ?? 30) })}</p>
				<p class="mt-auto text-xs leading-relaxed text-slate">{t('vis.privacy')}</p>
			</div>
		</div>

		{#if timings}
			<h3 class="mt-6 mb-3 text-base font-extrabold">{t('vis.avg.title')}</h3>
			<div class="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-7">
				<div class={tile}>
					<span class="text-sm font-semibold text-slate">{t('vis.avg.visits')}</span>
					<span class="text-2xl font-extrabold tabular">{formatNumber(timings.visits)}</span>
				</div>
				<div class={tile}>
					<span class="text-sm font-semibold text-slate">{t('vis.avg.party')}</span>
					<span class="text-2xl font-extrabold tabular">{timings.avg_party_size === null ? '—' : formatNumber(timings.avg_party_size, 1)}</span>
				</div>
				{#each averages as a (a.key)}
					<div class={tile}>
						<span class="text-sm font-semibold text-slate">{t(`vis.avg.${a.key}`)}</span>
						{#if a.value === null}
							<span class="text-base font-bold text-slate">{timings.visits ? t('vis.not_recorded') : '—'}</span>
						{:else}
							<span class="text-xl font-extrabold tabular">{dur(a.value)}</span>
							<span class="text-xs text-slate">{t('vis.avg.over', { n: formatNumber(a.n) })}</span>
						{/if}
					</div>
				{/each}
			</div>
			{#if camera.is_trial}<p class="mt-2 text-xs text-slate">{t('vis.avg.trial_note')}</p>{/if}
		{/if}

		<h3 class="mt-6 mb-3 text-base font-extrabold">{t('vis.visits_today')}</h3>
		{#if !visits.length}
			<p class="rounded-2xl bg-paper p-4 text-sm text-slate ring-1 ring-rule">{t('vis.no_visits', { n: formatNumber(camera.guest_min_s ?? 60) })}</p>
		{:else}
			<ul class="grid gap-3 md:grid-cols-2">
				{#each visits as v (v.id)}
					{@const seatedFor = dur(v.seated_s)}
					<li class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 {v.seated ? 'ring-accent-200' : 'ring-rule'}">
						<div class="flex flex-wrap items-start justify-between gap-2">
							<div class="min-w-0">
								<p class="text-base font-extrabold text-ink">{v.resource_name || v.zone}</p>
								<p class="text-sm text-ink-2 tabular">
									{v.seated ? t('vis.sat_now', { sat: clock(v.started_at) }) : t('vis.sat_left', { sat: clock(v.started_at), left: clock(v.ended_at) })}
									· {peopleText(v.party_size ?? 1)}
								</p>
							</div>
							{#if v.seated}
								<span class="rounded-full bg-accent px-2.5 py-1 text-xs font-bold text-on-dark">{t('vis.seated')} · {seatedFor}</span>
							{:else}
								<span class="rounded-full bg-surface px-2.5 py-1 text-xs font-bold text-ink-2 tabular">{seatedFor}</span>
							{/if}
						</div>
						<dl class="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
							{#each [{ k: 'approach', s: step(v.first_approach_s, '') }, { k: 'sat_to_order', s: step(v.pos.sat_to_order_s, v.pos.sat_to_order_note) }, { k: 'order_to_food', s: step(v.pos.order_to_food_s, v.pos.order_to_food_note) }, { k: 'bill_to_left', s: step(v.pos.bill_to_left_s, v.pos.bill_to_left_note) }, { k: 'free_before', s: step(v.turnaround_s, '') }] as row (row.k)}
								<div class="min-w-0">
									<dt class="text-xs font-semibold text-slate">{t(`vis.col.${row.k}`)}</dt>
									<dd class="truncate font-bold {row.s.missing ? 'text-slate' : 'text-ink'}" title={row.s.value}>{row.s.value}</dd>
								</div>
							{/each}
							{#if v.pos.order}
								<div class="min-w-0">
									<dt class="text-xs font-semibold text-slate">{t('vis.col.bill')}</dt>
									<dd class="truncate font-bold text-ink">{v.pos.order.bill_number || clock(v.pos.order.created_at)}</dd>
								</div>
							{/if}
						</dl>
					</li>
				{/each}
			</ul>
		{/if}
	</section>
{/if}
