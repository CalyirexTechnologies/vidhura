<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { SEVERITY_ORDER, actionText, confidenceLabel, kindLabel, loopLabel, ruleLabel, whenOf, type Check, type TableState } from './cameras.ts';
	import SeverityBadge from './SeverityBadge.svelte';
	import TestBadge from './TestBadge.svelte';

	// What the AI saw in one frame: the scene in a sentence, people and queue, each table, problems, dress-code and
	// hygiene rule breaks (with the kept frame when there is one), and what Vidhura changed because of it.
	let { check, showCamera = false, latest = false }: { check: Check; showCamera?: boolean; latest?: boolean } = $props();

	const tableTone: Record<TableState, string> = {
		in_use: 'bg-info-100 text-info',
		needs_cleaning: 'bg-warning-100 text-warning',
		clean_empty: 'bg-surface text-ink-2'
	};

	const issues = $derived([...check.issues].sort((a, b) => (SEVERITY_ORDER[a.severity] ?? 3) - (SEVERITY_ORDER[b.severity] ?? 3)));
	const violations = $derived([...check.violations].sort((a, b) => Number(!!b.alert) - Number(!!a.alert) || b.confidence - a.confidence));
	const clear = $derived(!issues.length && !violations.some((v) => v.alert));
</script>

<article class="rounded-2xl bg-paper p-5 ring-1 {latest ? 'ring-accent-200' : 'ring-rule'}">
	<div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
		<p class="text-xs font-semibold text-slate">
			{#if showCamera}<span class="font-bold text-ink-2">{check.camera_name}</span>{' · '}{/if}{whenOf(check.created_at)}
			{#if check.loop_position_sec !== null && check.loop_position_sec !== undefined}{' · '}{t('cam.video.at', { at: loopLabel(check.loop_position_sec) })}{/if}
		</p>
		<span class="flex items-center gap-2">
			{#if check.is_test}<TestBadge small />{/if}
			{#if latest}<span class="text-xs font-bold text-accent-txt">{t('cam.check.latest')}</span>{/if}
		</span>
	</div>
	<p class="mt-1.5 text-lg leading-snug font-extrabold">{check.summary || t('cam.check.no_summary')}</p>

	{#if (check.people ?? null) !== null || check.queue}
		<dl class="mt-3 flex flex-wrap gap-2 text-sm">
			{#if (check.people ?? null) !== null}
				<div class="flex items-baseline gap-1.5 rounded-lg bg-wash px-3 py-1.5">
					<dt class="text-slate">{t('cam.check.people')}</dt>
					<dd class="font-extrabold tabular">{formatNumber(check.people ?? 0)}</dd>
				</div>
			{/if}
			{#if check.queue}
				<div class="flex items-baseline gap-1.5 rounded-lg px-3 py-1.5 {check.queue >= 5 ? 'bg-warning-100 text-warning' : 'bg-wash'}">
					<dt class={check.queue >= 5 ? '' : 'text-slate'}>{t('cam.check.queue')}</dt>
					<dd class="font-extrabold tabular">{formatNumber(check.queue)}</dd>
				</div>
			{/if}
		</dl>
	{/if}

	{#if violations.length}
		<h3 class="mt-4 mb-2 text-sm font-bold text-ink-2">{t('cam.check.violations')}</h3>
		{#if check.frame_url}
			<a href={check.frame_url} target="_blank" rel="noopener" class="mb-3 block overflow-hidden rounded-xl bg-band">
				<img src={check.frame_url} alt={t('cam.alerts.shot_alt')} class="aspect-video w-full object-contain" loading="lazy" />
			</a>
		{/if}
		<ul class="flex flex-col gap-2">
			{#each violations as v, i (i)}
				<li class="flex items-start gap-2.5 text-sm {v.alert ? '' : 'opacity-60'}">
					<SeverityBadge severity={v.severity} />
					<span class="min-w-0 pt-0.5">
						<span class="font-semibold">{ruleLabel(v.rule)}:</span>
						{v.person}, {v.detail}
						<span class="text-xs whitespace-nowrap text-slate">· {confidenceLabel(v.confidence)}{v.alert ? '' : ` · ${t('cam.check.not_sure')}`}</span>
					</span>
				</li>
			{/each}
		</ul>
	{/if}

	{#if check.tables.length}
		<h3 class="mt-4 mb-2 text-sm font-bold text-ink-2">{t('cam.check.tables')}</h3>
		<ul class="flex flex-wrap gap-2">
			{#each check.tables as table, i (i)}
				<li class="inline-flex max-w-full items-center gap-2 rounded-lg bg-wash py-1 pr-1 pl-3 text-sm">
					<span class="min-w-0 font-semibold break-words">{table.name}</span>
					<span class="shrink-0 rounded-md px-2 py-0.5 text-xs font-bold {tableTone[table.state] ?? 'bg-surface text-slate'}">{t(`cam.table.${table.state}`)}</span>
				</li>
			{/each}
		</ul>
	{/if}

	{#if issues.length}
		<h3 class="mt-4 mb-2 text-sm font-bold text-ink-2">{t('cam.check.issues')}</h3>
		<ul class="flex flex-col gap-2">
			{#each issues as issue, i (i)}
				<li class="flex items-start gap-2.5 text-sm">
					<SeverityBadge severity={issue.severity} />
					<span class="min-w-0 pt-0.5"><span class="font-semibold">{kindLabel(issue.kind)}:</span> {issue.detail}</span>
				</li>
			{/each}
		</ul>
	{:else if clear}
		<p class="mt-4 flex items-center gap-1.5 text-sm font-semibold text-ink-2">
			<svg viewBox="0 0 20 20" class="size-4 text-accent" fill="currentColor" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg>
			{t('cam.check.no_issues')}
		</p>
	{/if}

	{#if check.actions.length}
		<h3 class="mt-4 mb-2 text-sm font-bold text-ink-2">{t('cam.check.actions')}</h3>
		<ul class="flex flex-col gap-1 text-sm">
			{#each check.actions as action, i (i)}
				<li class="flex items-start gap-2">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-accent" fill="currentColor" aria-hidden="true"><path d="M3 10a.75.75 0 0 1 .75-.75h10.64l-3.22-3.22a.75.75 0 1 1 1.06-1.06l4.5 4.5a.75.75 0 0 1 0 1.06l-4.5 4.5a.75.75 0 1 1-1.06-1.06l3.22-3.22H3.75A.75.75 0 0 1 3 10Z" /></svg>
					<span class="min-w-0">{actionText(action)}</span>
				</li>
			{/each}
		</ul>
	{/if}
</article>
