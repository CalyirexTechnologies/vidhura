<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { Score } from './todo.ts';

	// How well the lists were kept over the last week: on time, late, missed, and problems found.
	let { score }: { score: Score | null } = $props();

	const segments = [
		{ key: 'on_time', bar: 'bg-success' },
		{ key: 'late', bar: 'bg-warning' },
		{ key: 'missed', bar: 'bg-danger' }
	] as const;
</script>

<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="score-title">
	<div class="flex items-baseline justify-between gap-3">
		<h2 id="score-title" class="text-lg font-bold">{t('cl.score.title')}</h2>
		<span class="text-sm text-slate">{t('cl.score.days', { count: score?.days ?? 7 })}</span>
	</div>

	{#if !score}
		<p class="mt-3 text-sm text-slate">{t('common.loading')}</p>
	{:else if score.score === null}
		<p class="mt-3 text-sm text-slate">{t('cl.score.none')}</p>
	{:else}
		<div class="mt-3 flex items-end gap-3">
			<span class="text-4xl leading-none font-extrabold tracking-tight tabular">{formatNumber(score.score)}%</span>
			<span class="pb-1 text-sm leading-snug text-ink-2">{t('cl.score.on_time_of', { count: score.runs })}</span>
		</div>

		<ul class="mt-5 flex flex-col gap-4">
			{#each score.checklists as row (row.checklist)}
				<li>
					<div class="flex items-baseline justify-between gap-3">
						<span class="min-w-0 truncate font-semibold">{row.checklist}</span>
						<span class="text-sm font-bold text-ink-2 tabular">{row.score === null ? '—' : `${formatNumber(row.score)}%`}</span>
					</div>
					<div class="mt-1.5 flex h-2 gap-0.5 overflow-hidden rounded-full bg-surface" aria-hidden="true">
						{#each segments as s (s.key)}
							{#if row[s.key]}
								<span class="{s.bar} h-full first:rounded-l-full last:rounded-r-full" style="flex:{row[s.key]} 0 0" title="{t(`cl.score.${s.key}`)}: {row[s.key]}"></span>
							{/if}
						{/each}
					</div>
					<p class="mt-1 text-xs text-slate">
						{t('cl.score.line', { on_time: row.on_time, late: row.late, missed: row.missed })}{#if row.problems}{' · '}<span class="font-semibold text-danger">{t(row.problems === 1 ? 'cl.chip.problem' : 'cl.chip.problems', { count: row.problems })}</span>{/if}
					</p>
				</li>
			{/each}
		</ul>

		{#if score.people.length}
			<h3 class="eyebrow mt-6 mb-2">{t('cl.score.people')}</h3>
			<ul class="divide-y divide-rule">
				{#each score.people as p (p.person)}
					<li class="flex items-baseline justify-between gap-3 py-2 text-sm">
						<span class="min-w-0 truncate font-semibold">{p.person}</span>
						<span class="shrink-0 text-slate tabular">
							{t('cl.score.person_done', { count: p.done })}{#if p.late}{' · '}<span class="text-warning">{t('cl.score.person_late', { count: p.late })}</span>{/if}
						</span>
					</li>
				{/each}
			</ul>
		{/if}
	{/if}
</section>
