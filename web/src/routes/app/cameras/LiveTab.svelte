<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import CheckCard from './CheckCard.svelte';
	import TestBadge from './TestBadge.svelte';
	import {
		areaLabel,
		asCheck,
		call,
		creditsText,
		everyLabel,
		frameForm,
		frameFromFile,
		frameFromVideo,
		isTestCamera,
		loopLabel,
		problem,
		ruleCount,
		timeOf,
		type Camera,
		type Check
	} from './cameras.ts';

	// The CCTV bridge: frames come from this device's camera, a shared screen, window or tab (a CCTV viewer app, the
	// recorder's web page, a looping demo video), a photo, or the camera's own test video, which plays muted on loop
	// like a CCTV tile and starts by itself. "Check now" sends one frame; "Keep checking" sends one at the camera's
	// interval while this page is open and visible. Every track stops when the page closes.
	let {
		cameras,
		loading,
		cameraId = $bindable(),
		canManage,
		onadd,
		onchecked,
		oncamera,
		onalerts
	}: {
		cameras: Camera[];
		loading: boolean;
		cameraId: string;
		canManage: boolean;
		onadd: () => void;
		onchecked: (check: Check) => void;
		oncamera: (camera: Camera) => void;
		onalerts: () => void;
	} = $props();

	type Source = 'camera' | 'screen' | 'photo' | 'video';

	const active = $derived(cameras.filter((c) => c.is_active !== false));
	const camera = $derived(active.find((c) => c.id === cameraId) ?? active[0] ?? null);
	const every = $derived(Math.max(10, camera?.check_every_sec ?? 300));
	const cameraKey = $derived(camera?.id ?? '');

	const canShare = typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getDisplayMedia;
	const canFilm = typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia;

	let source = $state<Source | null>(null);
	const isTest = $derived(isTestCamera(camera) || source === 'video');
	let stream = $state.raw<MediaStream | null>(null);
	let video = $state<HTMLVideoElement | null>(null);
	let videoReady = $state(false);
	let clipUrl = $state(''); // the test video, held in memory so the loop never re-downloads it
	let loopAt = $state(0);
	let loopLength = $state(0);
	let photo = $state.raw<Blob | null>(null);
	let photoUrl = $state('');
	let fileInput = $state<HTMLInputElement | null>(null);
	let starting = $state<Source | null>(null);
	let sourceError = $state('');

	let busy = $state(false);
	let error = $state('');
	let noCredits = $state(false);
	let keep = $state(false);
	let hidden = $state(typeof document !== 'undefined' && document.visibilityState === 'hidden');
	let nextAt = $state(0);
	let now = $state(Date.now());
	let checks = $state<Check[]>([]);
	let marking = $state(false);

	function stopTracks() {
		stream?.getTracks().forEach((track) => track.stop());
		stream = null;
		videoReady = false;
	}

	function clearClip() {
		if (clipUrl) URL.revokeObjectURL(clipUrl);
		clipUrl = '';
		loopAt = 0;
		loopLength = 0;
	}

	function clearPhoto() {
		if (photoUrl) URL.revokeObjectURL(photoUrl);
		photoUrl = '';
		photo = null;
	}

	function stop() {
		request++;
		stopTracks();
		clearClip();
		clearPhoto();
		source = null;
		keep = false;
	}

	function attach(s: MediaStream, kind: Source) {
		stopTracks();
		clearClip();
		clearPhoto();
		stream = s;
		source = kind;
		// The person pressed "Stop sharing" in the browser, or the camera went away.
		s.getVideoTracks()[0]?.addEventListener('ended', () => {
			if (stream === s) stop();
		});
	}

	function mediaError(e: unknown, kind: Source): string {
		const name = e instanceof DOMException ? e.name : '';
		if (kind === 'screen') return name === 'NotAllowedError' || name === 'AbortError' ? t('cam.src.share_stopped') : t('cam.src.share_failed');
		if (kind === 'video') return t('cam.video.failed');
		if (name === 'NotAllowedError' || name === 'SecurityError') return t('cam.src.denied');
		if (name === 'NotFoundError' || name === 'OverconstrainedError') return t('cam.src.no_camera');
		return t('cam.src.failed');
	}

	// Each start (or a photo, or leaving the page) bumps this; a camera, screen or video that arrives after that is
	// stopped at once instead of being left running.
	let request = 0;

	type Controller = { setFocusBehavior?: (b: string) => void };

	async function start(kind: 'camera' | 'screen') {
		const mine = ++request;
		sourceError = '';
		starting = kind;
		try {
			let controller: Controller | undefined;
			const Capture = (window as unknown as { CaptureController?: new () => Controller }).CaptureController;
			if (kind === 'screen' && Capture) controller = new Capture();
			const s =
				kind === 'camera'
					? // The back camera on phones; any camera elsewhere.
						await navigator.mediaDevices.getUserMedia({
							video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
							audio: false
						})
					: await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false, ...(controller ? { controller } : {}) } as DisplayMediaStreamOptions);
			// Sharing a tab (a looping video) keeps this page in front, so it stays visible and keeps checking.
			try {
				controller?.setFocusBehavior?.('focus-capturing-application');
			} catch {
				/* not a tab, or too late: the browser decides */
			}
			if (mine !== request) s.getTracks().forEach((track) => track.stop());
			else attach(s, kind);
		} catch (e) {
			if (mine === request) sourceError = mediaError(e, kind);
		} finally {
			if (mine === request) starting = null;
		}
	}

	/** The camera's test video: fetched once from its signed link, then played muted on loop like a CCTV tile. */
	async function startVideo(cam: Camera) {
		if (!cam.test_video_url) return;
		const mine = ++request;
		sourceError = '';
		starting = 'video';
		try {
			let r = await fetch(cam.test_video_url);
			if (!r.ok) {
				// The signed link lasts 15 minutes: ask for a fresh one once.
				const fresh = await call(api.GET('/api/cctv/cameras/{id}/', { params: { path: { id: cam.id } } }));
				if (fresh.data?.test_video_url) r = await fetch(fresh.data.test_video_url);
			}
			if (!r.ok) throw new Error(String(r.status));
			const blob = await r.blob();
			if (mine !== request) return;
			stopTracks();
			clearClip();
			clearPhoto();
			clipUrl = URL.createObjectURL(blob);
			source = 'video';
			keep = true; // a test video keeps checking on its own
		} catch (e) {
			if (mine === request) sourceError = mediaError(e, 'video');
		} finally {
			if (mine === request) starting = null;
		}
	}

	async function onPhoto(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		request++;
		starting = null;
		sourceError = '';
		stopTracks();
		clearClip();
		clearPhoto();
		keep = false;
		const frame = await frameFromFile(file);
		photo = frame;
		photoUrl = URL.createObjectURL(frame);
		source = 'photo';
	}

	// A camera with a test video starts it as soon as its live tile opens; switching cameras stops what was running.
	let startedFor = '';
	$effect(() => {
		const cam = camera;
		const id = cam?.id ?? '';
		const url = cam?.has_test_video ? cam.test_video_url : '';
		untrack(() => {
			if (id === startedFor) return;
			if (startedFor && source) stop();
			startedFor = id;
			checks = [];
			if (cam && url) startVideo(cam);
		});
	});

	// Attach the live stream whenever both the <video> and the stream exist.
	$effect(() => {
		if (!video || !stream) return;
		video.srcObject = stream;
		video.play().catch(() => {});
	});

	// Leaving the page stops the camera or the screen share and frees the photo and the video.
	$effect(() => () => {
		request++;
		stream?.getTracks().forEach((track) => track.stop());
		if (photoUrl) URL.revokeObjectURL(photoUrl);
		if (clipUrl) URL.revokeObjectURL(clipUrl);
	});

	// Hidden page: no frames are sent (and the test video pauses) until it is visible again.
	$effect(() => {
		const onVisibility = () => {
			hidden = document.visibilityState === 'hidden';
			if (source === 'video' && video) {
				if (hidden) video.pause();
				else video.play().catch(() => {});
			}
		};
		document.addEventListener('visibilitychange', onVisibility);
		return () => document.removeEventListener('visibilitychange', onVisibility);
	});

	async function checkNow() {
		if (busy || !camera) return;
		error = '';
		noCredits = false;
		const frame = source === 'photo' ? photo : video ? await frameFromVideo(video) : null;
		if (!frame) {
			error = t('cam.live.no_frame');
			return;
		}
		busy = true;
		const id = camera.id;
		const from = source ?? undefined;
		const at = source === 'video' && video ? video.currentTime : undefined;
		const res = await call(
			api.POST('/api/cctv/cameras/{id}/check/', { params: { path: { id } }, body: { image: '' }, bodySerializer: () => frameForm(frame, from, at) })
		);
		busy = false;
		if (res.data) {
			const check = asCheck(res.data);
			checks = [check, ...checks].slice(0, 30);
			onchecked(check);
		} else {
			error = problem(res);
			// Out of credits: stop sending frames that can't be read.
			noCredits = res.status === 402;
			if (noCredits) keep = false;
		}
	}

	const running = $derived(source === 'video' ? !!clipUrl : !!stream);

	// Keep checking: one frame at the camera's interval while the page is open, visible and a source is running.
	// The first frame goes a few seconds after it starts, so a demo shows something straight away.
	$effect(() => {
		if (!keep || !running || !cameraKey) return; // the id, not the object: a check updates the camera
		const ms = every * 1000;
		let timer: ReturnType<typeof setTimeout>;
		const run = () => {
			if (document.visibilityState === 'visible') checkNow();
			nextAt = Date.now() + ms;
			timer = setTimeout(run, ms);
		};
		const first = Math.min(ms, 4000);
		nextAt = Date.now() + first;
		timer = setTimeout(run, first);
		const tick = setInterval(() => (now = Date.now()), 1000);
		return () => {
			clearTimeout(timer);
			clearInterval(tick);
		};
	});

	// A phone left as a camera should not fall asleep while it keeps checking.
	$effect(() => {
		if (!keep || !stream || !('wakeLock' in navigator)) return;
		let lock: WakeLockSentinel | null = null;
		let done = false;
		const take = () =>
			navigator.wakeLock
				.request('screen')
				.then((l) => {
					if (done) l.release().catch(() => {});
					else lock = l;
				})
				.catch(() => {});
		const onVisible = () => {
			if (document.visibilityState === 'visible') take();
		};
		take();
		document.addEventListener('visibilitychange', onVisible);
		return () => {
			done = true;
			lock?.release().catch(() => {});
			document.removeEventListener('visibilitychange', onVisible);
		};
	});

	async function markTest() {
		if (!camera) return;
		marking = true;
		const id = camera.id;
		const res = await call(api.PATCH('/api/cctv/cameras/{id}/', { params: { path: { id } }, body: { feed_kind: 'test' } }));
		marking = false;
		if (res.data) oncamera(res.data);
		else error = problem(res);
	}

	const countdown = $derived.by(() => {
		const left = Math.max(0, Math.round((nextAt - now) / 1000));
		return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
	});
	const alertsRaised = $derived(checks.reduce((n, c) => n + (c.alerts?.length ?? 0), 0));

	const sourceCard =
		'flex min-h-20 w-full items-start gap-3 rounded-2xl bg-paper p-4 text-left ring-1 ring-rule transition hover:ring-rule-2 disabled:opacity-60';
</script>

{#snippet spinner()}
	<span class="size-4 shrink-0 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
{/snippet}

{#if loading && !cameras.length}
	<div class="h-40 animate-pulse rounded-2xl bg-paper ring-1 ring-rule" aria-busy="true" aria-label={t('common.loading')}></div>
{:else if !active.length}
	<div class="flex flex-col items-start gap-3 rounded-2xl bg-paper p-6 ring-1 ring-rule">
		<p class="font-semibold text-ink-2">{t('cam.live.no_cameras')}</p>
		{#if canManage}<Button onclick={onadd}>{t('cam.add')}</Button>{/if}
	</div>
{:else}
	<div class="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
		<div class="flex min-w-0 flex-col gap-4">
			<div class="flex flex-col gap-1.5">
				<label for="cam-live-camera" class="text-sm font-semibold text-ink-2">{t('cam.live.which')}</label>
				<select id="cam-live-camera" class="input font-semibold" value={camera?.id} onchange={(e) => (cameraId = e.currentTarget.value)}>
					{#each active as c (c.id)}<option value={c.id}>{c.name} · {c.location_name} · {areaLabel(c.area ?? 'tables')}{isTestCamera(c) ? ` · ${t('cam.test.badge')}` : ''}</option>{/each}
				</select>
				<p class="flex flex-wrap items-center gap-2 text-sm text-slate">
					{#if isTestCamera(camera)}<TestBadge small />{/if}
					<span>{everyLabel(every)}</span>
					{#if ruleCount(camera)}<span>· {t('cam.live.rules_n', { n: formatNumber(ruleCount(camera)) })}</span>{/if}
					{#if camera?.credits_per_hour}<span>· {t('cam.live.cost', { credits: creditsText(camera.credits_per_hour) })}</span>{/if}
				</p>
			</div>

			{#if !source}
				{#if starting === 'video'}
					<div class="flex aspect-video items-center justify-center gap-2 rounded-2xl bg-band font-semibold text-on-dark" role="status">
						{@render spinner()}
						{t('cam.video.loading')}
					</div>
				{:else}
					<div class="grid gap-2 sm:grid-cols-3">
						{#if canFilm}
							<button type="button" class={sourceCard} disabled={!!starting} onclick={() => start('camera')}>
								<svg viewBox="0 0 24 24" class="mt-0.5 size-6 shrink-0 text-accent" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 8.5a2 2 0 0 1 2-2h1.8l1.5-2h6.4l1.5 2h1.8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-9Z" /><circle cx="12" cy="13" r="3.5" /></svg>
								<span class="min-w-0">
									<span class="flex items-center gap-2 font-bold">{t('cam.src.camera')}{#if starting === 'camera'}{@render spinner()}{/if}</span>
									<span class="mt-0.5 block text-sm text-slate">{t('cam.src.camera_hint')}</span>
								</span>
							</button>
						{/if}
						{#if canShare}
							<button type="button" class={sourceCard} disabled={!!starting} onclick={() => start('screen')}>
								<svg viewBox="0 0 24 24" class="mt-0.5 size-6 shrink-0 text-accent" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2.5" y="4" width="19" height="13" rx="2" /><path d="M8 20.5h8M12 17v3.5M9.5 10.5 12 8l2.5 2.5M12 8v6" /></svg>
								<span class="min-w-0">
									<span class="flex items-center gap-2 font-bold">{t('cam.src.screen')}{#if starting === 'screen'}{@render spinner()}{/if}</span>
									<span class="mt-0.5 block text-sm text-slate">{t('cam.src.screen_hint')}</span>
								</span>
							</button>
						{/if}
						<button type="button" class={sourceCard} onclick={() => fileInput?.click()}>
							<svg viewBox="0 0 24 24" class="mt-0.5 size-6 shrink-0 text-accent" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2" /><circle cx="8.5" cy="9.5" r="1.5" /><path d="m21 15-4.5-4.5L7 20" /></svg>
							<span class="min-w-0">
								<span class="block font-bold">{t('cam.src.photo')}</span>
								<span class="mt-0.5 block text-sm text-slate">{t('cam.src.photo_hint')}</span>
							</span>
						</button>
					</div>
					{#if camera?.has_test_video}
						<Button variant="secondary" class="self-start" onclick={() => camera && startVideo(camera)}>{t('cam.video.play')}</Button>
					{/if}
					{#if !canShare}<p class="text-sm text-slate">{t('cam.src.no_share')}</p>{/if}
				{/if}
			{:else}
				<div class="relative overflow-hidden rounded-2xl bg-band">
					{#if source === 'photo'}
						<img src={photoUrl} alt={t('cam.live.photo_alt')} class="aspect-video w-full object-contain" />
					{:else if source === 'video'}
						<video
							bind:this={video}
							src={clipUrl}
							class="aspect-video w-full object-contain"
							autoplay
							loop
							muted
							playsinline
							onloadeddata={() => (videoReady = true)}
							ontimeupdate={(e) => ((loopAt = e.currentTarget.currentTime), (loopLength = e.currentTarget.duration))}
						></video>
					{:else}
						<video
							bind:this={video}
							class="aspect-video w-full object-contain"
							autoplay
							playsinline
							muted
							onloadeddata={() => (videoReady = true)}
						></video>
					{/if}
					{#if source !== 'photo' && !videoReady}
						<p class="absolute inset-0 grid place-items-center p-4 text-center text-sm font-semibold text-on-dark">{t('cam.live.starting')}</p>
					{/if}
					<div class="absolute top-3 left-3 flex flex-wrap items-center gap-2">
						{#if isTest}
							<span class="rounded-md bg-accent px-2.5 py-1 text-xs font-extrabold tracking-wider text-on-dark uppercase">{t('cam.test.overlay')}</span>
						{/if}
						<span class="rounded-full bg-ink/70 px-2.5 py-1 text-xs font-bold text-on-dark">{t(`cam.live.badge.${source}`)}</span>
					</div>
					{#if source === 'video' && videoReady}
						<span class="absolute right-3 bottom-3 rounded-md bg-ink/70 px-2 py-1 text-xs font-bold text-on-dark tabular">
							<!-- A recorded WebM may not know its length until it has played once. -->
							{Number.isFinite(loopLength) && loopLength > 0
								? t('cam.video.loop_at', { at: loopLabel(loopAt), of: loopLabel(loopLength) })
								: t('cam.video.loop_now', { at: loopLabel(loopAt) })}
						</span>
					{/if}
				</div>

				<div class="flex flex-wrap items-center gap-2">
					<Button class="min-h-12 flex-1 text-base sm:flex-none" loading={busy} disabled={source !== 'photo' && !videoReady} onclick={checkNow}>
						{busy ? t('cam.live.checking') : t('cam.live.check_now')}
					</Button>
					{#if source === 'photo'}
						<Button variant="secondary" class="min-h-12" onclick={() => fileInput?.click()}>{t('cam.live.other_photo')}</Button>
					{/if}
					<Button variant="ghost" class="min-h-12" onclick={stop}>{source === 'photo' ? t('cam.live.done') : t('cam.live.stop')}</Button>
				</div>

				{#if source === 'screen' && !isTestCamera(camera) && canManage}
					<div class="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-wash p-4">
						<p class="min-w-0 flex-1 text-sm text-ink-2">{t('cam.test.share_hint')}</p>
						<Button variant="secondary" loading={marking} onclick={markTest}>{t('cam.test.mark')}</Button>
					</div>
				{/if}

				{#if source !== 'photo'}
					<div class="flex items-center justify-between gap-4 rounded-2xl bg-paper p-4 ring-1 ring-rule">
						<div class="min-w-0">
							<p id="cam-keep-label" class="font-bold">{t('cam.live.keep')}</p>
							<p class="text-sm text-slate" aria-live="polite">
								{keep ? (hidden ? t('cam.live.paused_hidden') : t('cam.live.next_in', { time: countdown })) : t('cam.live.keep_hint_every', { every: everyLabel(every) })}
							</p>
						</div>
						<button
							type="button"
							role="switch"
							aria-checked={keep}
							aria-labelledby="cam-keep-label"
							class="relative h-8 w-14 shrink-0 rounded-full transition {keep ? 'bg-accent' : 'bg-rule-2'}"
							onclick={() => (keep = !keep)}
						>
							<span class="absolute top-1 left-1 size-6 rounded-full bg-paper shadow transition {keep ? 'translate-x-6' : ''}"></span>
						</button>
					</div>
				{/if}
			{/if}

			<input bind:this={fileInput} type="file" accept="image/jpeg,image/png,image/webp,image/*" class="hidden" onchange={onPhoto} />

			{#if sourceError}<Notice kind="warning">{sourceError}</Notice>{/if}
			{#if error}
				<Notice kind="danger">
					{error}
					{#if noCredits}<a href="/app/settings/credits" class="ml-1 font-bold underline underline-offset-2">{t('cam.top_up')}</a>{/if}
				</Notice>
			{/if}

			<p class="flex items-start gap-2 text-sm text-slate">
				<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d="M10 1.5c.2 0 .4.04.58.13l5.75 2.5A1 1 0 0 1 17 5.05V9.5c0 4.1-2.82 7.6-6.73 8.94a.8.8 0 0 1-.54 0C5.82 17.1 3 13.6 3 9.5V5.05a1 1 0 0 1 .67-.92l5.75-2.5c.18-.09.38-.13.58-.13Z" /></svg>
				{t('cam.privacy')}
			</p>
		</div>

		<section class="flex min-w-0 flex-col gap-3" aria-labelledby="cam-live-results" aria-busy={busy}>
			<div class="flex flex-wrap items-baseline justify-between gap-2">
				<h2 id="cam-live-results" class="text-lg font-extrabold">{t('cam.live.results')}</h2>
				{#if alertsRaised}
					<button type="button" class="min-h-10 text-sm font-bold text-accent-txt underline-offset-2 hover:underline" onclick={onalerts}>
						{alertsRaised === 1 ? t('cam.live.alerts_one') : t('cam.live.alerts_n', { n: formatNumber(alertsRaised) })}
					</button>
				{/if}
			</div>
			{#if busy && !checks.length}
				<div class="flex items-center gap-2 rounded-2xl bg-paper p-5 font-semibold text-ink-2 ring-1 ring-rule" role="status">
					{@render spinner()}
					{t('cam.live.reading')}
				</div>
			{:else if !checks.length}
				<p class="rounded-2xl bg-paper p-5 text-sm text-slate ring-1 ring-rule">{t('cam.live.none_yet')}</p>
			{:else}
				<div aria-live="polite"><CheckCard check={checks[0]} showCamera latest /></div>
				{#if checks.length > 1}
					<h3 class="mt-2 text-sm font-bold text-ink-2">{t('cam.live.earlier')}</h3>
					<ul class="flex flex-col gap-2">
						{#each checks.slice(1) as check (check.id)}
							{@const flagged = check.violations.filter((v) => v.alert).length + check.issues.length}
							<li>
								<details class="group rounded-xl bg-paper ring-1 ring-rule">
									<summary class="flex min-h-12 cursor-pointer list-none items-center gap-3 px-4 py-2.5 text-sm">
										<span class="shrink-0 font-bold tabular text-ink-2">{timeOf(check.created_at)}</span>
										<span class="min-w-0 flex-1 truncate">{check.summary}</span>
										{#if flagged}<span class="shrink-0 rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold text-warning">{formatNumber(flagged)}</span>{/if}
										<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition group-open:rotate-180" fill="currentColor" aria-hidden="true"><path d="M5.2 7.2a.75.75 0 0 1 1.06 0L10 10.94l3.74-3.74a.75.75 0 1 1 1.06 1.06l-4.27 4.27a.75.75 0 0 1-1.06 0L5.2 8.26a.75.75 0 0 1 0-1.06Z" /></svg>
									</summary>
									<div class="px-2 pb-2"><CheckCard {check} showCamera /></div>
								</details>
							</li>
						{/each}
					</ul>
				{/if}
			{/if}
		</section>
	</div>
{/if}
