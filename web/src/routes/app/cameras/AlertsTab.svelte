<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import LoadError from './LoadError.svelte';
	import SeverityBadge from './SeverityBadge.svelte';
	import TestBadge from './TestBadge.svelte';
	import {
		ago,
		asAlert,
		call,
		confidenceLabel,
		isTestCamera,
		loopLabel,
		problem,
		ruleLabel,
		timeOf,
		type Alert,
		type AlertStatus,
		type Camera,
		type FeedFilter
	} from './cameras.ts';

	// Dress-code and hygiene alerts: the rule, the person by place and clothing (never who), how sure the AI was, the
	// screenshot it was seen in, and what someone did about it. Test-feed alerts carry a badge and a filter of their own.
	let { cameras, version }: { cameras: Camera[]; version: number } = $props();

	const hasTest = $derived(cameras.some(isTestCamera));
	let feed = $state<FeedFilter | null>(null);
	const feedNow = $derived<FeedFilter>(feed ?? (hasTest ? 'include' : 'exclude'));
	let openOnly = $state(false);
	let alerts = $state<Alert[]>([]);
	let loading = $state(true);
	let error = $state('');
	let deciding = $state<string>('');
	let now = $state(Date.now());
	let seq = 0;

	async function load() {
		const mine = ++seq;
		const query: { test: FeedFilter; days: number; status?: AlertStatus } = { test: feedNow, days: 1 };
		if (openOnly) query.status = 'open';
		const res = await call(api.GET('/api/cctv/alerts/', { params: { query } }));
		if (mine !== seq) return;
		loading = false;
		now = Date.now();
		if (res.data) {
			alerts = res.data.map(asAlert);
			error = '';
		} else error = problem(res);
	}

	// Load now, when the filters change, after each check on this page, and every 15 seconds.
	$effect(() => {
		void feedNow;
		void openOnly;
		void version;
		untrack(load);
	});
	$effect(() => {
		const timer = setInterval(() => {
			if (document.visibilityState === 'visible') load();
		}, 15_000);
		return () => clearInterval(timer);
	});

	async function decide(alert: Alert, to: 'acknowledge' | 'false_alarm') {
		deciding = alert.id;
		const id = alert.id;
		const res =
			to === 'acknowledge'
				? await call(api.POST('/api/cctv/alerts/{id}/acknowledge/', { params: { path: { id } } }))
				: await call(api.POST('/api/cctv/alerts/{id}/false-alarm/', { params: { path: { id } } }));
		deciding = '';
		if (res.data) {
			const next = asAlert(res.data);
			alerts = openOnly ? alerts.filter((a) => a.id !== id) : alerts.map((a) => (a.id === id ? next : a));
		} else error = problem(res);
	}

	const openCount = $derived(alerts.filter((a) => a.status === 'open').length);
	const FEEDS: FeedFilter[] = ['exclude', 'only', 'include'];
	const chip = (on: boolean) =>
		`min-h-10 rounded-lg px-3 py-2 text-sm font-bold whitespace-nowrap transition ${on ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}`;
</script>

<div class="mb-4 flex flex-wrap items-center gap-3">
	<div class="flex flex-wrap gap-1 rounded-xl bg-surface p-1" role="group" aria-label={t('cam.alerts.feed_filter')}>
		{#each FEEDS as f (f)}
			<button type="button" class={chip(feedNow === f)} aria-pressed={feedNow === f} onclick={() => (feed = f)}>{t(`cam.alerts.feed.${f}`)}</button>
		{/each}
	</div>
	<label class="flex min-h-10 items-center gap-2 text-sm font-semibold text-ink-2">
		<input type="checkbox" class="size-4 accent-accent" bind:checked={openOnly} />
		{t('cam.alerts.open_only')}
	</label>
	<span class="ml-auto text-sm text-slate" aria-live="polite">
		{openCount === 1 ? t('cam.alerts.open_one') : t('cam.alerts.open_n', { n: formatNumber(openCount) })}
	</span>
</div>

{#if error}<div class="mb-4"><LoadError message={error} onretry={load} /></div>{/if}

{#if loading && !alerts.length}
	<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
		{#each [0, 1] as i (i)}<div class="h-32 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
{:else if !alerts.length && !error}
	<p class="rounded-2xl bg-paper p-6 text-slate ring-1 ring-rule">{feedNow === 'only' ? t('cam.alerts.none_test') : t('cam.alerts.none')}</p>
{:else}
	<ul class="grid gap-3 xl:grid-cols-2">
		{#each alerts as alert (alert.id)}
			<li class="flex min-w-0 flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:flex-row {alert.status !== 'open' ? 'opacity-70' : ''}">
				<div class="w-full shrink-0 self-start overflow-hidden rounded-xl bg-band sm:w-56">
					{#if alert.screenshot_url}
						<a href={alert.screenshot_url} target="_blank" rel="noopener" class="relative block" aria-label={t('cam.alerts.open_shot')}>
							<img src={alert.screenshot_url} alt={t('cam.alerts.shot_alt')} class="block h-auto w-full" loading="lazy" />
							{#if alert.box}
								<span
									class="pointer-events-none absolute rounded-sm ring-2 ring-accent"
									style="left:{alert.box.x * 100}%;top:{alert.box.y * 100}%;width:{alert.box.w * 100}%;height:{alert.box.h * 100}%"
									aria-hidden="true"
								></span>
							{/if}
						</a>
					{:else}
						<p class="grid aspect-video place-items-center p-3 text-center text-xs font-semibold text-on-dark-2">{t('cam.alerts.shot_gone')}</p>
					{/if}
				</div>
				<div class="flex min-w-0 flex-1 flex-col gap-2">
					<div class="flex flex-wrap items-center gap-2">
						<SeverityBadge severity={alert.severity} />
						<span class="font-extrabold">{ruleLabel(alert.rule)}</span>
						{#if alert.is_test}<TestBadge small />{/if}
					</div>
					<p class="text-sm leading-snug"><span class="font-semibold">{alert.person}</span>: {alert.detail}</p>
					<p class="text-xs text-slate">
						{[
							alert.camera_name,
							`${timeOf(alert.created_at)} (${ago(alert.created_at, now)})`,
							alert.loop_position_sec !== null && alert.loop_position_sec !== undefined ? t('cam.video.at', { at: loopLabel(alert.loop_position_sec) }) : '',
							t('cam.alerts.sure', { pct: confidenceLabel(alert.confidence) })
						]
							.filter(Boolean)
							.join(' · ')}
					</p>
					{#if alert.status === 'open'}
						<div class="mt-auto flex flex-wrap gap-2">
							<Button variant="secondary" class="flex-1" loading={deciding === alert.id} onclick={() => decide(alert, 'acknowledge')}>{t('cam.alerts.ack')}</Button>
							<Button variant="ghost" class="flex-1" disabled={deciding === alert.id} onclick={() => decide(alert, 'false_alarm')}>{t('cam.alerts.false')}</Button>
						</div>
					{:else}
						<p class="mt-auto text-sm font-bold text-ink-2">{t(`cam.alerts.status.${alert.status}`)}</p>
					{/if}
				</div>
			</li>
		{/each}
	</ul>
{/if}

<p class="mt-5 flex items-start gap-2 text-sm text-slate">
	<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d="M10 1.5c.2 0 .4.04.58.13l5.75 2.5A1 1 0 0 1 17 5.05V9.5c0 4.1-2.82 7.6-6.73 8.94a.8.8 0 0 1-.54 0C5.82 17.1 3 13.6 3 9.5V5.05a1 1 0 0 1 .67-.92l5.75-2.5c.18-.09.38-.13.58-.13Z" /></svg>
	{t('cam.alerts.privacy')}
</p>
