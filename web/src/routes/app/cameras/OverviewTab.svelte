<script lang="ts">
	import { untrack } from 'svelte';
	import MarkWatermark from '#lib/ui/MarkWatermark.svelte';
	import { command } from '#lib/ai/command.svelte.ts';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import AudienceBadge from './AudienceBadge.svelte';
	import LoadError from './LoadError.svelte';
	import SeverityBadge from './SeverityBadge.svelte';
	import TestBadge from './TestBadge.svelte';
	import {
		SEVERITY_ORDER,
		actionParts,
		actionText,
		ago,
		areaLabel,
		call,
		isTestCamera,
		problem,
		type Camera,
		type Overview,
		type OverviewRow,
		type Severity,
		type Tab
	} from './cameras.ts';

	// What the cameras saw today, in the AI's red, written on the device from the overview numbers (no AI call):
	// how many checks, which tables changed, the most pressing problem. Then each camera's latest check.
	let {
		cameras,
		version,
		canManage,
		onopen
	}: { cameras: Camera[]; version: number; canManage: boolean; onopen: (tab: Tab, cameraId?: string) => void } = $props();

	let view = $state<Overview | null>(null);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let error = $state('');
	let now = $state(Date.now());
	let seq = 0;
	// Test feeds (demo footage) are left out unless asked for; the day's numbers are always real cameras only.
	let showTest = $state(false);
	const hasTest = $derived(cameras.some(isTestCamera));

	const canChat = $derived(app.can('ai.chat.use'));

	async function load() {
		const mine = ++seq;
		const res = await call(api.GET('/api/cctv/overview/', { params: { query: { test: showTest ? 'include' : 'exclude' } } }));
		if (mine !== seq) return;
		now = Date.now();
		if (res.data) {
			view = res.data as unknown as Overview;
			status = 'ready';
			error = '';
		} else {
			error = problem(res);
			status = 'error';
		}
	}

	// Load now, after every check made on this page, and every minute (other devices may be checking too).
	$effect(() => {
		void version;
		void showTest;
		untrack(load);
	});
	$effect(() => {
		const timer = setInterval(load, 60_000);
		return () => clearInterval(timer);
	});

	const join = (names: string[]) => new Intl.ListFormat(i18n.locale, { style: 'long', type: 'conjunction' }).format(names);
	const isToday = (iso: string | null | undefined) => !!iso && new Date(iso).toDateString() === new Date(now).toDateString();

	const issues = $derived(
		[...(view?.open_issues ?? [])].sort(
			(a, b) => (SEVERITY_ORDER[a.severity] ?? 3) - (SEVERITY_ORDER[b.severity] ?? 3) || new Date(b.at).getTime() - new Date(a.at).getTime()
		)
	);
	const counts = $derived(
		(['high', 'medium', 'low'] as Severity[]).map((s) => ({ severity: s, n: issues.filter((i) => i.severity === s).length })).filter((c) => c.n)
	);
	/** What the latest check from each camera changed today. */
	const changes = $derived(
		(view?.cameras ?? []).flatMap((row) => (row.latest && isToday(row.latest.at) ? row.latest.actions.map((a) => ({ text: a, at: row.latest!.at })) : []))
	);

	const summary = $derived.by(() => {
		if (!view) return [] as string[];
		const out: string[] = [];
		const n = view.cameras.length;
		if (!n) return [hasTest && !showTest ? t('cam.ai.only_test') : t('cam.ai.none')];
		const camerasWord = n === 1 ? t('cam.ai.one_camera') : t('cam.ai.n_cameras', { n: formatNumber(n) });
		if (!view.checks_today) out.push(t('cam.ai.not_checked', { cameras: camerasWord }));
		else {
			const times = view.checks_today === 1 ? t('cam.ai.once') : t('cam.ai.n_times', { n: formatNumber(view.checks_today) });
			out.push(t('cam.ai.checked', { cameras: camerasWord, times }));
		}
		const parts = changes.map((c) => actionParts(c.text)).filter((p) => p !== null);
		const toClean = [...new Set(parts.filter((p) => p.to === 'clean').map((p) => p.table))];
		const ready = [...new Set(parts.filter((p) => p.to === 'ready').map((p) => p.table))];
		if (toClean.length) out.push(t('cam.ai.to_clean', { tables: join(toClean) }));
		if (ready.length) out.push(t('cam.ai.ready', { tables: join(ready) }));
		if (!toClean.length && !ready.length && view.tables_updated_today) {
			out.push(view.tables_updated_today === 1 ? t('cam.ai.moved_one') : t('cam.ai.moved', { n: formatNumber(view.tables_updated_today) }));
		}
		const top = issues[0];
		if (top) {
			out.push(t('cam.ai.issue', { detail: top.detail.replace(/[.\s]+$/, ''), camera: top.camera, ago: ago(top.at, now) }));
			if (issues.length > 1) out.push(issues.length === 2 ? t('cam.ai.more_one') : t('cam.ai.more', { n: formatNumber(issues.length - 1) }));
		} else if (view.checks_today) out.push(t('cam.ai.all_clear'));
		return out;
	});

	// Overview rows carry names, not ids: find the camera by its name and location.
	const cameraFor = (row: OverviewRow) => cameras.find((c) => c.name === row.camera && c.location_name === row.location);
	const multiLocation = $derived(new Set((view?.cameras ?? []).map((r) => r.location)).size > 1);
	const tile = 'flex min-h-24 flex-col justify-between gap-2 rounded-2xl bg-paper p-4 ring-1 ring-rule';
</script>

{#if status === 'error' && !view}
	<LoadError message={error} onretry={() => ((status = 'loading'), load())} />
{:else}
	{#if hasTest}
		<label class="mb-4 flex min-h-10 items-center gap-2 text-sm font-semibold text-ink-2">
			<input type="checkbox" class="size-4 accent-accent" bind:checked={showTest} />
			{t('cam.overview.show_test')}
		</label>
	{/if}
	<section class="mb-6 overflow-hidden rounded-2xl bg-paper ring-1 ring-accent-200" aria-labelledby="cam-ai" aria-busy={status === 'loading'}>
		<div class="relative overflow-hidden bg-accent p-5 text-on-dark sm:p-7">
			<div class="relative max-w-2xl">
				<h2 id="cam-ai" class="eyebrow mb-3 !text-on-dark-2">{t('cam.ai.eyebrow')}</h2>
				{#if !view}
					<p class="flex items-center gap-2 text-lg font-semibold text-on-dark-2" role="status">
						<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
						{t('cam.ai.loading')}
					</p>
				{:else}
					<p class="text-lg leading-snug font-extrabold sm:text-xl">
						{#each summary as sentence, i (i)}<span class={i === 0 ? '' : 'font-bold text-on-dark-2'}>{sentence}</span>{' '}{/each}
					</p>
				{/if}
				<div class="mt-5 flex flex-wrap gap-2">
					{#if view && view.cameras.length}
						<button
							type="button"
							class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 py-2.5 text-sm font-bold text-accent-txt transition hover:bg-accent-100"
							onclick={() => onopen('live')}
						>
							<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 8.5a2 2 0 0 1 2-2h1.8l1.5-2h6.4l1.5 2h1.8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-9Z" /><circle cx="12" cy="13" r="3.5" /></svg>
							{t('cam.ai.check')}
						</button>
					{:else if view && canManage}
						<button
							type="button"
							class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 py-2.5 text-sm font-bold text-accent-txt transition hover:bg-accent-100"
							onclick={() => onopen('cameras')}
						>{t('cam.add')}</button>
					{/if}
					{#if canChat && view?.cameras.length}
						<button
							type="button"
							class="inline-flex min-h-11 items-center gap-2 rounded-lg px-4 py-2.5 text-sm font-bold text-on-dark ring-1 ring-on-dark/40 transition hover:bg-on-dark/10"
							onclick={(e) => command.show(e.currentTarget)}
						>{t('cam.ai.ask')}</button>
					{/if}
				</div>
			</div>
			<MarkWatermark class="pointer-events-none absolute -right-6 -bottom-8 size-40 opacity-20" />
		</div>
	</section>

	{#if !view}
		<div class="grid grid-cols-3 gap-3" aria-hidden="true">
			{#each [0, 1, 2] as i (i)}<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
		</div>
	{:else if view.cameras.length}
		{#if error}<div class="mb-4"><LoadError message={error} onretry={load} /></div>{/if}

		<div class="mb-6 grid grid-cols-3 gap-3">
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('cam.tile.checks')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(view.checks_today)}</span>
			</div>
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('cam.tile.tables')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(view.tables_updated_today)}</span>
			</div>
			<div class="{tile} {issues.some((i) => i.severity === 'high') ? '!ring-danger/40' : ''}">
				<span class="text-sm font-semibold text-slate">{t('cam.tile.issues')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(issues.length)}</span>
			</div>
			{#if view.alerts_today?.count || view.test_alerts_today?.count}
				<button type="button" class="{tile} col-span-3 text-left transition hover:ring-rule-2" onclick={() => onopen('alerts')}>
					<span class="text-sm font-semibold text-slate">{t('cam.tile.alerts')}</span>
					<span class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
						<span class="text-2xl font-extrabold tabular">{formatNumber(view.alerts_today?.count ?? 0)}</span>
						<span class="text-sm text-ink-2">{t('cam.tile.alerts_open', { n: formatNumber(view.alerts_today?.open ?? 0) })}</span>
						{#if view.test_alerts_today?.count}<span class="inline-flex items-center gap-1.5 text-sm text-ink-2"><TestBadge small />{formatNumber(view.test_alerts_today.count)}</span>{/if}
					</span>
				</button>
			{/if}
		</div>

		<div class="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
			<section class="min-w-0" aria-labelledby="cam-tiles">
				<h2 id="cam-tiles" class="mb-3 text-lg font-extrabold">{t('cam.tiles.yours')}</h2>
				<ul class="grid gap-3 sm:grid-cols-2">
					{#each view.cameras as row, i (i)}
						{@const cam = cameraFor(row)}
						{@const id = cam?.id}
						{@const rowIssues = [...(row.latest?.issues ?? [])].sort((a, b) => (SEVERITY_ORDER[a.severity] ?? 3) - (SEVERITY_ORDER[b.severity] ?? 3))}
						<li class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 {rowIssues.some((x) => x.severity === 'high') ? 'ring-danger/40' : 'ring-rule'}">
							<div class="min-w-0">
								<div class="flex flex-wrap items-start justify-between gap-2">
									<p class="min-w-0 font-extrabold break-words">{row.camera}</p>
									<span class="flex shrink-0 items-center gap-1.5">
										{#if row.is_test}<TestBadge small />{/if}
										{#if cam?.audience}<AudienceBadge audience={cam.audience} />{/if}
									</span>
								</div>
								<p class="truncate text-sm text-slate">{multiLocation ? `${row.location} · ` : ''}{areaLabel(row.area)}</p>
							</div>
							{#if row.latest}
								<div class="min-w-0">
									<p class="text-sm leading-snug">{row.latest.summary}</p>
									<p class="mt-1 text-xs text-slate">
										{[
											t('cam.tiles.checked', { ago: ago(row.latest.at, now) }),
											(row.latest.people ?? null) !== null ? t('cam.tiles.people', { n: formatNumber(row.latest.people ?? 0) }) : '',
											row.latest.queue ? t('cam.tiles.queue', { n: formatNumber(row.latest.queue) }) : ''
										]
											.filter(Boolean)
											.join(' · ')}
									</p>
								</div>
								{#if rowIssues.length}
									<ul class="flex flex-col gap-1.5">
										{#each rowIssues.slice(0, 3) as issue, j (j)}
											<li class="flex items-start gap-2 text-sm"><SeverityBadge severity={issue.severity} /><span class="min-w-0 pt-0.5">{issue.detail}</span></li>
										{/each}
									</ul>
								{/if}
							{:else}
								<p class="text-sm text-slate">{t('cam.tiles.never')}</p>
							{/if}
							{#if id}
								<div class="mt-auto flex flex-wrap gap-2">
									<Button variant="secondary" class="flex-1" onclick={() => onopen('live', id)}>{t('cam.tiles.check')}</Button>
									<Button variant="ghost" class="flex-1" onclick={() => onopen('history', id)}>{t('cam.tab.history')}</Button>
								</div>
							{/if}
						</li>
					{/each}
				</ul>
			</section>

			<div class="flex min-w-0 flex-col gap-6">
				<section aria-labelledby="cam-issues">
					<h2 id="cam-issues" class="mb-3 text-lg font-extrabold">{t('cam.issues.title')}</h2>
					{#if !issues.length}
						<p class="rounded-2xl bg-paper p-5 text-sm text-slate ring-1 ring-rule">{t('cam.issues.none')}</p>
					{:else}
						<div class="mb-3 flex flex-wrap gap-2" aria-label={t('cam.issues.by_severity')}>
							{#each counts as c (c.severity)}
								<span class="inline-flex items-center gap-1.5 rounded-full bg-paper py-1 pr-3 pl-1 text-sm font-bold ring-1 ring-rule">
									<SeverityBadge severity={c.severity} />
									<span class="tabular">{formatNumber(c.n)}</span>
								</span>
							{/each}
						</div>
						<ul class="flex flex-col divide-y divide-rule rounded-2xl bg-paper px-4 ring-1 ring-rule">
							{#each issues as issue, i (i)}
								<li class="flex items-start gap-3 py-3">
									<SeverityBadge severity={issue.severity} />
									<div class="min-w-0">
										<p class="text-sm font-semibold">{issue.detail}</p>
										<p class="text-xs text-slate">{issue.camera} · {ago(issue.at, now)}</p>
									</div>
								</li>
							{/each}
						</ul>
					{/if}
				</section>

				<section aria-labelledby="cam-changes">
					<h2 id="cam-changes" class="mb-3 text-lg font-extrabold">{t('cam.changes.title')}</h2>
					{#if !changes.length}
						<p class="rounded-2xl bg-paper p-5 text-sm text-slate ring-1 ring-rule">
							{view.tables_updated_today === 1
								? t('cam.changes.earlier_one')
								: view.tables_updated_today
									? t('cam.changes.earlier', { n: formatNumber(view.tables_updated_today) })
									: t('cam.changes.none')}
						</p>
					{:else}
						<ul class="flex flex-col divide-y divide-rule rounded-2xl bg-paper px-4 ring-1 ring-rule">
							{#each changes as change, i (i)}
								<li class="flex items-baseline justify-between gap-3 py-3 text-sm">
									<span class="min-w-0 font-semibold">{actionText(change.text)}</span>
									<span class="shrink-0 text-xs text-slate">{ago(change.at, now)}</span>
								</li>
							{/each}
						</ul>
						{#if app.can('resources.status.view')}<a href="/app/floor-board" class="mt-2 inline-flex min-h-10 items-center text-sm font-bold text-accent-txt underline-offset-2 hover:underline">{t('cam.changes.floor')}</a>{/if}
					{/if}
				</section>
			</div>
		</div>
	{/if}
{/if}
