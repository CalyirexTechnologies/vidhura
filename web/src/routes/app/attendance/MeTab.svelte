<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { formatNumber } from '#lib/format.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import SelfieSheet from './SelfieSheet.svelte';
	import { clockLabel, duration, timeOf, type ClockError, type MonthSummary, type ShiftToday } from './attendance.ts';

	type Me = components['schemas']['MeOut'];
	type Kind = 'in' | 'out';

	const LOCATION_KEY = 'eq.att.location';

	let me = $state<Me | null>(null);
	let loading = $state(true);
	let loadError = $state('');
	let now = $state(Date.now());

	let location = $state(readLocation());
	let busy = $state(false);
	let step = $state('');
	let error = $state('');
	let done = $state('');
	let selfieOpen = $state(false);

	const locations = $derived(app.session?.locations ?? []);
	// A normal sign-in is the person's own phone: location + selfie. A counter (PIN) session needs neither.
	const fromPhone = $derived(app.session?.scope === 'user');
	const shift = $derived(me?.shift_today as ShiftToday | null | undefined);
	const month = $derived(me?.month as MonthSummary | undefined);
	const lastOut = $derived(me && !me.clocked_in ? me.today.findLast((e) => e.kind === 'out') : undefined);
	const sinceMinutes = $derived(me?.since ? (now - Date.parse(me.since)) / 60_000 : 0);
	const locationName = $derived(locations.find((l) => l.id === location)?.name ?? '');
	const monthName = $derived(new Intl.DateTimeFormat(i18n.locale, { month: 'long' }).format(new Date()));
	const stats = $derived(
		month
			? [
					{ key: 'present', value: formatNumber(month.days_present), label: t('att.month.present'), warn: false },
					{ key: 'late', value: formatNumber(month.late_days), label: t('att.month.late'), warn: month.late_days > 0 },
					{ key: 'hours', value: formatNumber(month.hours_worked, 1), label: t('att.month.hours'), warn: false },
					{ key: 'leave', value: formatNumber(month.leave_days, 1), label: t('att.month.leave'), warn: false }
				]
			: []
	);

	function readLocation(): string {
		try {
			return localStorage.getItem(LOCATION_KEY) ?? '';
		} catch {
			return '';
		}
	}

	function pickLocation(id: string) {
		location = id;
		try {
			localStorage.setItem(LOCATION_KEY, id);
		} catch {
			// per-device convenience only
		}
	}

	// A remembered location that is still mine, else where I clocked in, else today's shift, else the first.
	function settleLocation(data: Me) {
		const ids = locations.map((l) => l.id);
		const lastIn = data.clocked_in ? data.today.findLast((e) => e.kind === 'in')?.location : undefined;
		if (lastIn && ids.includes(lastIn)) location = lastIn;
		else if (!ids.includes(location)) {
			const byShift = locations.find((l) => l.name === (data.shift_today as ShiftToday | null)?.location)?.id;
			location = byShift ?? ids[0] ?? '';
		}
	}

	async function load() {
		const { data, error: err } = await api.GET('/api/people/clock/');
		loading = false;
		if (err || !data) {
			loadError = readError(err).message || t('common.error');
			return;
		}
		loadError = '';
		me = data;
		settleLocation(data);
	}

	function position(): Promise<GeolocationPosition> {
		return new Promise((resolve, reject) => {
			if (!('geolocation' in navigator)) return reject({ code: 0 });
			navigator.geolocation.getCurrentPosition(resolve, reject, { enableHighAccuracy: true, timeout: 10_000, maximumAge: 30_000 });
		});
	}

	function geoMessage(e: unknown): string {
		const code = (e as { code?: number })?.code;
		if (code === 1) return t('att.geo.denied');
		if (code === 2) return t('att.geo.unavailable');
		if (code === 3) return t('att.geo.timeout');
		return t('att.geo.unsupported');
	}

	async function clock(kind: Kind, selfie = ''): Promise<boolean> {
		error = '';
		done = '';
		if (!location) {
			error = t('att.err.no_location');
			return false;
		}
		busy = true;
		let latitude: string | null = null;
		let longitude: string | null = null;
		if (fromPhone) {
			step = t('att.finding_location');
			try {
				const pos = await position();
				latitude = pos.coords.latitude.toFixed(6);
				longitude = pos.coords.longitude.toFixed(6);
			} catch (e) {
				error = geoMessage(e);
				busy = false;
				step = '';
				return false;
			}
		}
		step = t('att.saving');
		const { data, error: err } = await api.POST('/api/people/clock/', {
			body: { location, kind, latitude, longitude, selfie, note: '' }
		});
		busy = false;
		step = '';
		if (err || !data) {
			const body = (err ?? {}) as unknown as ClockError;
			if (body.code === 'outside_geofence') {
				const metres = /(\d+)\s*m\b/.exec(body.detail ?? '')?.[1];
				error = metres ? t('att.err.far', { distance: formatNumber(Number(metres)), place: locationName }) : (body.detail ?? t('common.error'));
			} else if (body.code === 'selfie_required') {
				error = t('att.err.selfie_required');
				selfieOpen = true;
			} else {
				error = readError(err).message || t('common.error');
			}
			await load(); // e.g. "already clocked in" from another device: show the real state
			return false;
		}
		done = kind === 'in' ? t('att.done_in', { time: timeOf(data.at) }) : t('att.done_out', { time: timeOf(data.at) });
		await load();
		return true;
	}

	function press() {
		if (!me) return;
		error = '';
		if (!me.clocked_in && fromPhone) {
			selfieOpen = true;
			return;
		}
		clock(me.clocked_in ? 'out' : 'in');
	}

	async function clockInWithPhoto(photo: string) {
		if (await clock('in', photo)) selfieOpen = false;
	}

	onMount(() => {
		load();
		const tick = setInterval(() => (now = Date.now()), 15_000);
		const poll = setInterval(load, 120_000);
		return () => (clearInterval(tick), clearInterval(poll));
	});
</script>

{#if loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !me}
	<Notice kind="danger">{loadError}</Notice>
	<div class="mt-3"><Button variant="secondary" onclick={() => ((loading = true), load())}>{t('common.retry')}</Button></div>
{:else}
	<div class="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
		<section class="flex flex-col gap-4 rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6" aria-labelledby="att-me-status">
			<div class="flex items-start gap-3">
				<span class="mt-1.5 size-3 shrink-0 rounded-full {me.clocked_in ? 'bg-success' : 'bg-rule-2'}" aria-hidden="true"></span>
				<div class="min-w-0">
					<h2 id="att-me-status" class="text-2xl font-extrabold">{me.clocked_in ? t('att.status.in') : t('att.status.out')}</h2>
					<p class="mt-1 text-slate tabular" aria-live="polite">
						{#if me.clocked_in && me.since}
							{t('att.in_since', { time: timeOf(me.since), length: duration(sinceMinutes) })}
						{:else if lastOut}
							{t('att.out_at', { time: timeOf(lastOut.at) })}
						{:else}
							{t('att.not_yet_today')}
						{/if}
					</p>
				</div>
			</div>

			<p class="rounded-xl bg-wash px-4 py-3 text-sm font-semibold text-ink-2">
				{#if shift}
					{t('att.shift_today', { start: clockLabel(shift.start), end: clockLabel(shift.end) })}{locations.length > 1 && shift.location ? ` · ${shift.location}` : ''}
				{:else}
					{t('att.no_shift_today')}
				{/if}
			</p>

			{#if locations.length > 1}
				<div class="flex flex-col gap-1.5">
					<label for="att-location" class="text-sm font-semibold text-ink-2">{t('att.where')}</label>
					<select id="att-location" class="input" value={location} disabled={busy} onchange={(e) => pickLocation(e.currentTarget.value)}>
						{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
					</select>
				</div>
			{/if}

			{#if done}<Notice kind="success">{done}</Notice>{/if}
			{#if error && !selfieOpen}<Notice kind="danger">{error}</Notice>{/if}

			<button
				type="button"
				onclick={press}
				disabled={busy || !location}
				class="flex min-h-16 w-full items-center justify-center gap-3 rounded-2xl px-6 py-4 text-lg font-extrabold transition disabled:cursor-not-allowed disabled:opacity-60
					{me.clocked_in ? 'bg-paper text-ink ring-2 ring-ink hover:bg-wash' : 'bg-ink text-paper hover:bg-ink-2'}"
			>
				{#if busy && !selfieOpen}
					<span class="size-5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
					{step || t('att.saving')}
				{:else}
					{me.clocked_in ? t('att.clock_out') : t('att.clock_in')}
				{/if}
			</button>
			<p class="text-center text-xs text-slate">{fromPhone ? (me.clocked_in ? t('att.hint.phone_out') : t('att.hint.phone_in')) : t('att.hint.counter')}</p>
		</section>

		<div class="flex flex-col gap-4">
			{#if stats.length}
				<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6" aria-labelledby="att-me-month">
					<h2 id="att-me-month" class="eyebrow mb-3">{t('att.month_title', { month: monthName })}</h2>
					<dl class="grid grid-cols-2 gap-3">
						{#each stats as stat (stat.key)}
							<div class="rounded-xl bg-wash p-3">
								<dt class="text-xs font-semibold text-slate">{stat.label}</dt>
								<dd class="text-2xl font-extrabold tabular {stat.warn ? 'text-warning' : ''}">{stat.value}</dd>
							</div>
						{/each}
					</dl>
				</section>
			{/if}

			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6" aria-labelledby="att-me-today">
				<h2 id="att-me-today" class="eyebrow mb-3">{t('att.today_events')}</h2>
				{#if !me.today.length}
					<p class="text-sm text-slate">{t('att.no_events')}</p>
				{:else}
					<ol class="flex flex-col divide-y divide-rule">
						{#each me.today as e (e.id)}
							<li class="flex items-center gap-3 py-2.5">
								<span class="w-20 shrink-0 font-bold tabular">{timeOf(e.at)}</span>
								<span class="rounded-full px-2.5 py-0.5 text-xs font-bold {e.kind === 'in' ? 'bg-success-100 text-success' : 'bg-surface text-ink-2'}">
									{e.kind === 'in' ? t('att.event.in') : t('att.event.out')}
								</span>
								<span class="min-w-0 flex-1 text-sm text-slate">
									{e.source === 'counter' ? t('att.source.counter') : t('att.source.phone')}{locations.length > 1 ? ` · ${e.location_name}` : ''}{e.distance_m != null ? ` · ${t('att.distance', { m: formatNumber(e.distance_m) })}` : ''}
								</span>
							</li>
						{/each}
					</ol>
				{/if}
			</section>
		</div>
	</div>
{/if}

<SelfieSheet bind:open={selfieOpen} {busy} {step} {error} onconfirm={clockInWithPhoto} />
