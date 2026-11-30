<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import {
		AREAS,
		AUDIENCES,
		DRESS_FLAGS,
		FEED_KINDS,
		MAX_SECONDS,
		MIN_SECONDS,
		NO_RULES,
		TEST_SECONDS,
		areaLabel,
		audienceLabel,
		call,
		dressCodeOf,
		everyLabel,
		problem,
		type Area,
		type Audience,
		type Camera,
		type DressCode,
		type FeedKind,
		type Setup
	} from './cameras.ts';

	// Add or change a camera: what it looks at, where, live or a test feed, the dress code and hygiene rules the AI
	// checks, how often it checks (with what that costs an hour) and, for a test feed, a looping test video.
	let {
		open = $bindable(false),
		camera,
		onsaved
	}: { open?: boolean; camera: Camera | null; onsaved: (camera: Camera) => void } = $props();

	const locations = $derived(app.session?.locations ?? []);
	const INTERVALS = [10, 15, 20, 30, 60, 120, 300, 600];
	const CONFIDENCES = [0.5, 0.6, 0.7, 0.8, 0.9];

	let name = $state('');
	let location = $state('');
	let area = $state<Area>('tables');
	let audience = $state<Audience>('managers');
	let feedKind = $state<FeedKind>('live');
	let seconds = $state(300);
	let dress = $state<DressCode>({ ...NO_RULES });
	let rules = $state('');
	let confidence = $state(0.6);
	let repeatMin = $state('5');
	let keepDays = $state('');
	let active = $state(true);
	let busy = $state(false);
	let error = $state('');
	let fields = $state<FieldErrors>({});
	let setup = $state<Setup | null>(null);
	let current = $state<Camera | null>(null); // the camera as saved, so a video upload shows at once
	let uploading = $state(false);
	let videoError = $state('');
	let videoInput = $state<HTMLInputElement | null>(null);
	let touchedSeconds = false;
	let justAdded = $state(false);

	$effect(() => {
		if (!open) return;
		untrack(() => {
			current = camera;
			name = camera?.name ?? '';
			location = camera?.location ?? locations[0]?.id ?? '';
			area = camera?.area ?? 'tables';
			audience = camera?.audience ?? 'managers';
			feedKind = camera?.feed_kind ?? 'live';
			seconds = camera?.check_every_sec ?? 300;
			dress = camera ? dressCodeOf(camera) : { ...(setup?.presets[area] ?? NO_RULES) };
			rules = camera?.rules ?? '';
			confidence = camera?.alert_confidence ?? 0.6;
			repeatMin = String(camera?.repeat_after_min ?? 5);
			keepDays = camera?.keep_evidence_days ? String(camera.keep_evidence_days) : '';
			active = camera?.is_active ?? true;
			error = '';
			videoError = '';
			fields = {};
			touchedSeconds = false;
			justAdded = false;
			if (!setup) loadSetup();
		});
	});

	async function loadSetup() {
		const res = await call(api.GET('/api/cctv/cameras/setup/'));
		if (res.data) {
			setup = res.data as unknown as Setup;
			if (!current && !Object.values(dress).some(Boolean)) dress = { ...(setup.presets[area] ?? NO_RULES) };
		}
	}

	function preset(next: Area) {
		dress = { ...(setup?.presets[next] ?? NO_RULES) };
	}

	function onArea(next: Area) {
		area = next;
		if (!current) preset(next); // a new camera starts with its area's rules
	}

	function onFeed(next: FeedKind) {
		feedKind = next;
		if (!current && !touchedSeconds) seconds = next === 'test' ? TEST_SECONDS : 300;
	}

	const intervalOptions = $derived([...new Set([...INTERVALS, seconds])].sort((a, b) => a - b));
	const hasVideo = $derived(!!current?.has_test_video);
	const perHour = $derived.by(() => {
		if (!setup) return null;
		const checks = 3600 / Math.max(MIN_SECONDS, seconds);
		const credits = Number(setup.credits_per_check) * checks;
		return { credits, paise: Math.round(setup.value_paise_per_check * checks) };
	});

	function bodyOf() {
		const repeat = Math.round(Number(repeatMin));
		const keep = keepDays.trim() ? Math.round(Number(keepDays)) : null;
		return {
			name: name.trim(),
			location,
			area,
			audience,
			feed_kind: hasVideo ? ('test' as FeedKind) : feedKind,
			check_every_sec: seconds,
			dress_code: { ...dress, uniform: dress.uniform.trim() },
			rules: rules.trim(),
			alert_confidence: confidence,
			repeat_after_min: Number.isFinite(repeat) ? repeat : 5,
			keep_evidence_days: keep,
			is_active: active
		};
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		fields = {};
		error = '';
		if (!name.trim()) fields = { ...fields, name: t('cam.form.name_needed') };
		if (!location) fields = { ...fields, location: t('cam.form.location_needed') };
		if (seconds < MIN_SECONDS || seconds > MAX_SECONDS) fields = { ...fields, check_every_sec: t('cam.form.every_range') };
		const repeat = Number(repeatMin);
		if (!Number.isFinite(repeat) || repeat < 1 || repeat > 120) fields = { ...fields, repeat_after_min: t('cam.form.repeat_range') };
		if (keepDays.trim() && !(Number(keepDays) >= 1 && Number(keepDays) <= 90)) fields = { ...fields, keep_evidence_days: t('cam.form.keep_range') };
		if (Object.keys(fields).length) return;
		busy = true;
		const body = bodyOf();
		const res = current
			? await call(api.PATCH('/api/cctv/cameras/{id}/', { params: { path: { id: current.id } }, body }))
			: await call(api.POST('/api/cctv/cameras/', { body }));
		busy = false;
		if (res.data) {
			onsaved(res.data);
			// A new test feed stays open, so its test video can go in straight away.
			if (!current && res.data.feed_kind === 'test') {
				current = res.data;
				justAdded = true;
			} else open = false;
			return;
		}
		const read = readError(res.error);
		fields = read.fields;
		error = read.message || (Object.keys(read.fields).length ? '' : problem(res));
	}

	async function upload(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file || !current) return;
		videoError = '';
		if (!['video/mp4', 'video/webm'].includes(file.type) || file.size > 200 * 1024 * 1024) {
			videoError = t('cam.video.bad');
			return;
		}
		uploading = true;
		const form = new FormData();
		form.append('video', file);
		const id = current.id;
		const res = await call(api.POST('/api/cctv/cameras/{id}/video/', { params: { path: { id } }, body: { video: '' }, bodySerializer: () => form }));
		uploading = false;
		if (res.data) {
			current = res.data;
			feedKind = 'test';
			onsaved(res.data);
		} else videoError = problem(res);
	}

	async function removeVideo() {
		if (!current) return;
		uploading = true;
		const id = current.id;
		const res = await call(api.DELETE('/api/cctv/cameras/{id}/video/', { params: { path: { id } } }));
		uploading = false;
		if (res.data) {
			current = res.data;
			onsaved(res.data);
		} else videoError = problem(res);
	}

	const choice = (on: boolean) =>
		`flex min-h-12 cursor-pointer items-start gap-3 rounded-xl px-3 py-2.5 ring-1 transition ${on ? 'bg-accent-100 ring-accent-400' : 'bg-paper ring-rule hover:ring-rule-2'}`;
</script>

<Sheet bind:open title={current ? t('cam.form.edit_title') : t('cam.form.add_title')}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if error}<Notice kind="danger">{error}</Notice>{/if}
		{#if justAdded}<Notice kind="info">{t('cam.video.added_now')}</Notice>{/if}

		<Field id="cam-name" label={t('cam.form.name')} hint={t('cam.form.name_hint')} error={fields.name}>
			<input id="cam-name" class="input" maxlength="60" autocomplete="off" bind:value={name} />
		</Field>

		{#if locations.length > 1 || !location}
			<Field id="cam-location" label={t('cam.form.location')} error={fields.location}>
				<select id="cam-location" class="input" bind:value={location}>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			</Field>
		{/if}

		<Field id="cam-area" label={t('cam.form.area')} hint={t(`cam.area_hint.${area}`)} error={fields.area}>
			<select id="cam-area" class="input" value={area} onchange={(e) => onArea(e.currentTarget.value as Area)}>
				{#each AREAS as a (a)}<option value={a}>{areaLabel(a)}</option>{/each}
			</select>
		</Field>

		<fieldset class="flex flex-col gap-2">
			<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('cam.feed.who')}</legend>
			{#each FEED_KINDS as k (k)}
				<label class={choice(feedKind === k)}>
					<input type="radio" name="cam-feed" class="mt-1 size-4 shrink-0 accent-accent" value={k} checked={feedKind === k} disabled={hasVideo && k === 'live'} onchange={() => onFeed(k)} />
					<span class="min-w-0">
						<span class="block font-bold">{t(`cam.feed.${k}`)}</span>
						<span class="block text-sm text-slate">{t(`cam.feed.${k}_hint`)}</span>
					</span>
				</label>
			{/each}
			{#if hasVideo}<p class="text-sm text-slate">{t('cam.feed.video_locks')}</p>{/if}
			{#if fields.feed_kind}<p class="text-sm text-danger" role="alert">{fields.feed_kind}</p>{/if}
		</fieldset>

		<fieldset class="flex flex-col gap-2">
			<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('cam.audience.who')}</legend>
			{#each AUDIENCES as a (a)}
				<label class={choice(audience === a)}>
					<input type="radio" name="cam-audience" class="mt-1 size-4 shrink-0 accent-accent" value={a} bind:group={audience} />
					<span class="min-w-0">
						<span class="block font-bold">{audienceLabel(a)}</span>
						<span class="block text-sm text-slate">{t(`cam.audience.${a}_hint`)}</span>
					</span>
				</label>
			{/each}
			{#if fields.audience}<p class="text-sm text-danger" role="alert">{fields.audience}</p>{/if}
		</fieldset>

		<fieldset class="flex flex-col gap-3 rounded-2xl bg-wash p-4">
			<div class="flex flex-wrap items-baseline justify-between gap-2">
				<legend class="text-sm font-bold text-ink">{t('cam.dress.title')}</legend>
				{#if setup?.presets[area]}
					<button type="button" class="min-h-10 text-sm font-bold text-accent-txt underline-offset-2 hover:underline" onclick={() => preset(area)}>
						{t('cam.dress.use_preset', { area: areaLabel(area) })}
					</button>
				{/if}
			</div>
			<p class="-mt-1 text-sm text-slate">{t('cam.dress.intro')}</p>
			<div class="grid gap-2 sm:grid-cols-2">
				{#each DRESS_FLAGS as flag (flag)}
					<label class="flex min-h-11 cursor-pointer items-center gap-3 rounded-xl bg-paper px-3 py-2 ring-1 ring-rule">
						<input type="checkbox" class="size-5 shrink-0 accent-accent" bind:checked={dress[flag]} />
						<span class="text-sm font-semibold">{t(`cam.dress.${flag}`)}</span>
					</label>
				{/each}
			</div>
			<Field id="cam-uniform" label={t('cam.dress.uniform')} optional={t('common.optional')} hint={t('cam.dress.uniform_hint')} error={fields.dress_code}>
				<input id="cam-uniform" class="input" maxlength="120" placeholder={t('cam.dress.uniform_placeholder')} bind:value={dress.uniform} />
			</Field>
			<Field id="cam-rules" label={t('cam.form.rules')} optional={t('common.optional')} hint={t('cam.form.rules_hint')} error={fields.rules}>
				<textarea id="cam-rules" class="input min-h-20" maxlength="300" placeholder={t('cam.form.rules_placeholder')} bind:value={rules}></textarea>
			</Field>
			<p class="flex items-start gap-2 text-sm text-ink-2">
				<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-accent" fill="currentColor" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm.75 11.5a.75.75 0 0 1-1.5 0v-4a.75.75 0 0 1 1.5 0v4ZM10 7.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg>
				{t('cam.dress.tell_staff')}
			</p>
		</fieldset>

		<Field id="cam-every" label={t('cam.form.every')} hint={t('cam.form.every_hint')} error={fields.check_every_sec}>
			<select id="cam-every" class="input" value={seconds} onchange={(e) => ((seconds = Number(e.currentTarget.value)), (touchedSeconds = true))}>
				{#each intervalOptions as s (s)}<option value={s}>{everyLabel(s)}</option>{/each}
			</select>
		</Field>
		{#if perHour}
			<p class="-mt-2 text-sm text-slate" aria-live="polite">
				{t('cam.cost.per_hour', { credits: formatNumber(perHour.credits, perHour.credits < 10 ? 1 : 0), rupees: rupees(perHour.paise) })}
				{setup?.basis === 'recent' ? t('cam.cost.recent') : t('cam.cost.typical')}
			</p>
		{/if}

		<details class="group rounded-2xl ring-1 ring-rule">
			<summary class="flex min-h-12 cursor-pointer list-none items-center justify-between gap-3 px-4 py-2.5 text-sm font-bold">
				{t('cam.form.alerts')}
				<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition group-open:rotate-180" fill="currentColor" aria-hidden="true"><path d="M5.2 7.2a.75.75 0 0 1 1.06 0L10 10.94l3.74-3.74a.75.75 0 1 1 1.06 1.06l-4.27 4.27a.75.75 0 0 1-1.06 0L5.2 8.26a.75.75 0 0 1 0-1.06Z" /></svg>
			</summary>
			<div class="flex flex-col gap-4 px-4 pb-4">
				<Field id="cam-confidence" label={t('cam.form.confidence')} hint={t('cam.form.confidence_hint')} error={fields.alert_confidence}>
					<select id="cam-confidence" class="input" bind:value={confidence}>
						{#each CONFIDENCES as c (c)}<option value={c}>{Math.round(c * 100)}%</option>{/each}
					</select>
				</Field>
				<Field id="cam-repeat" label={t('cam.form.repeat')} hint={t('cam.form.repeat_hint')} error={fields.repeat_after_min}>
					<div class="flex items-center gap-2">
						<input id="cam-repeat" class="input w-24 text-right tabular" type="number" inputmode="numeric" min="1" max="120" bind:value={repeatMin} />
						<span class="text-sm font-semibold text-ink-2">{t('cam.form.minutes')}</span>
					</div>
				</Field>
				<Field id="cam-keep" label={t('cam.form.keep')} optional={t('common.optional')} hint={t('cam.form.keep_hint')} error={fields.keep_evidence_days}>
					<div class="flex items-center gap-2">
						<input id="cam-keep" class="input w-24 text-right tabular" type="number" inputmode="numeric" min="1" max="90" placeholder={feedKind === 'test' ? '1' : '7'} bind:value={keepDays} />
						<span class="text-sm font-semibold text-ink-2">{t('cam.form.days')}</span>
					</div>
				</Field>
			</div>
		</details>

		{#if feedKind === 'test' || hasVideo}
			<section class="flex flex-col gap-2 rounded-2xl bg-wash p-4" aria-labelledby="cam-video-title">
				<h3 id="cam-video-title" class="text-sm font-bold">{t('cam.video.title')}</h3>
				<p class="text-sm text-slate">{t('cam.video.intro')}</p>
				{#if !current}
					<p class="text-sm font-semibold text-ink-2">{t('cam.video.after_save')}</p>
				{:else}
					<div class="flex flex-wrap items-center gap-2">
						<Button variant="secondary" loading={uploading} onclick={() => videoInput?.click()}>{hasVideo ? t('cam.video.replace') : t('cam.video.upload')}</Button>
						{#if hasVideo}
							<span class="text-sm font-semibold text-ink-2">{t('cam.video.ready')}</span>
							<Button variant="ghost" disabled={uploading} onclick={removeVideo}>{t('cam.video.remove')}</Button>
						{/if}
					</div>
					<input bind:this={videoInput} type="file" accept="video/mp4,video/webm" class="hidden" onchange={upload} />
				{/if}
				{#if videoError}<Notice kind="danger">{videoError}</Notice>{/if}
			</section>
		{/if}

		{#if current}
			<label class="flex min-h-11 items-center gap-3 font-semibold">
				<input type="checkbox" class="size-5 accent-accent" bind:checked={active} />
				{t('cam.form.active')}
			</label>
		{/if}

		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{current ? t('common.save') : t('cam.add')}</Button>
		</div>
	</form>
</Sheet>
