<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { list, num, obj, str, tn, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// "What's pending on today's checklists, and which proof photos are missing?": how much is done (a ring), each list
	// with its steps done, overdue ones first and named as overdue, proof photos missing, who it is for; then the
	// tables waiting to be cleaned, and the floor in one line. A task just added shows as New.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const done = $derived(num(data.checklists_done) ?? 0);
	const open = $derived(num(data.checklists_open) ?? 0);
	const overdue = $derived(num(data.checklists_overdue) ?? 0);
	const total = $derived(done + open);
	const share = $derived(total ? done / total : 0);
	const lists = $derived(list(data.lists_today));
	const outlets = $derived(new Set(lists.map((l) => str(l.outlet))).size);
	const proof = $derived(obj(obj(data.proof_photos).totals));
	const missing = $derived(num(proof.missing) ?? 0);
	const late = $derived(num(proof.late) ?? 0);
	const waitingPhotos = $derived(num(proof.waiting) ?? 0);
	const onTime = $derived((num(proof.on_time) ?? 0) + (num(proof.added_later) ?? 0));
	const toClean = $derived(list(data.waiting_to_clean_now));
	const now = $derived(obj(data.tables_now));
	const score = $derived(num(obj(data.checklist_score_7_days).score));
	const SHOWN = 6;
	const R = 40;
	const C = 2 * Math.PI * R;
	const isNew = (at: unknown) => {
		const ms = Date.parse(str(at));
		return Number.isFinite(ms) && Date.now() - ms < 15 * 60_000;
	};
	const span = (m: number) => (m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : t('focus.tables.min', { minutes: formatNumber(m) }));
</script>

<Frame title={t('focus.check.title')} {onclose} urgent={overdue > 0 || missing > 0}>
	<!-- Done of all, as a ring and in words. -->
	<div class="flex items-center gap-5">
		<div class="relative size-[5.75rem] shrink-0">
			<svg viewBox="0 0 100 100" class="size-full -rotate-90" aria-hidden="true">
				<circle cx="50" cy="50" r={R} fill="none" stroke="rgb(255 255 255 / 0.1)" stroke-width="9" />
				<circle
					class="check-ring"
					cx="50"
					cy="50"
					r={R}
					fill="none"
					stroke="var(--focus-amber)"
					stroke-width="9"
					stroke-linecap="round"
					stroke-dasharray={C}
					stroke-dashoffset={C * (1 - share)}
					opacity={share > 0 ? 1 : 0}
				/>
			</svg>
			<p class="absolute inset-0 grid place-items-center text-[1.375rem] font-semibold tracking-tight text-white tabular-nums">{Math.round(share * 100)}%</p>
		</div>
		<div class="min-w-0">
			<p class="text-[1.25rem] leading-snug font-semibold tracking-tight text-white">
				{total ? t('focus.check.done_of', { done: formatNumber(done), total: formatNumber(total) }) : t('focus.check.all_done')}
			</p>
			<p class="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[0.8125rem]">
				{#if open}<span class="text-[var(--focus-ink-2)]">{t('focus.check.open', { count: formatNumber(open) })}</span>{/if}
				{#if overdue}<span class="font-semibold text-[var(--focus-hot)]">{t('focus.check.overdue', { count: formatNumber(overdue) })}</span>{/if}
			</p>
			{#if score !== null}<p class="mt-1 text-xs text-[var(--focus-mute)]">{t('focus.check.week_score', { score: formatNumber(score) })}</p>{/if}
		</div>
	</div>

	{#if lists.length}
		<h3 class="mt-5 focus-sub">{t('focus.check.lists')}</h3>
		<ul class="mt-1 divide-y divide-white/[0.06]">
			{#each lists.slice(0, SHOWN) as l, i (i)}
				{@const isDone = l.done === true}
				{@const isLate = l.overdue === true}
				{@const steps = num(l.steps) ?? 0}
				{@const stepsDone = num(l.steps_done) ?? 0}
				{@const photosMissing = num(l.photos_missing) ?? 0}
				<li class="flex items-start gap-3 py-2.5">
					<!-- Done, overdue or still open, as an icon beside the words that say it. -->
					<svg viewBox="0 0 20 20" class="mt-0.5 size-[1.125rem] shrink-0" fill="none" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
						{#if isDone}
							<circle cx="10" cy="10" r="8" fill="var(--focus-amber)" stroke="var(--focus-amber)" /><path d="m6.3 10.3 2.5 2.4 5-5.2" stroke="#1b1815" stroke-width="2" />
						{:else if isLate}
							<circle cx="10" cy="10" r="8" stroke="var(--focus-hot)" /><path d="M10 5.8V10l2.6 1.6" stroke="var(--focus-hot)" />
						{:else}
							<circle cx="10" cy="10" r="8" stroke="rgb(255 255 255 / 0.3)" />
						{/if}
					</svg>
					<div class="min-w-0 flex-1">
						<p class="line-clamp-2 text-sm leading-snug {isDone ? 'text-[var(--focus-ink-2)]' : 'text-white'}">
							{str(l.list)}{#if outlets > 1}<span class="text-[var(--focus-mute)]">{` · ${str(l.outlet)}`}</span>{/if}
							{#if isNew(l.created_at)}<span
									class="ml-1 inline-block rounded-full bg-[var(--focus-amber)]/15 px-1.5 py-px align-[1px] text-[0.625rem] font-semibold tracking-wide text-[var(--focus-amber)] uppercase"
									>{t('focus.check.new')}</span
								>{/if}
						</p>
						<p class="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--focus-mute)]">
							{#if isDone}<span>{t('focus.check.done_word')}</span>{:else if isLate}<span class="font-semibold text-[var(--focus-hot)]">{t('focus.check.overdue_word')}</span>{/if}
							{#if str(l.due) && !isDone}<span class="tabular-nums">{t('focus.check.due', { time: str(l.due) })}</span>{/if}
							{#if str(l.for)}<span>{t('focus.check.for', { who: str(l.for) })}</span>{/if}
							{#if photosMissing}
								<span class="inline-flex items-center gap-1 rounded-full bg-[var(--focus-hot)]/15 px-2 py-0.5 font-medium text-[var(--focus-hot)]">
									<svg viewBox="0 0 20 20" class="size-3" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
										><path d="M3 7.5A1.5 1.5 0 0 1 4.5 6h2l1.2-1.8h4.6L13.5 6h2A1.5 1.5 0 0 1 17 7.5v7A1.5 1.5 0 0 1 15.5 16h-11A1.5 1.5 0 0 1 3 14.5z" /><circle cx="10" cy="10.8" r="2.6" /></svg
									>
									{t('focus.check.proof_missing')}{photosMissing > 1 ? ` × ${formatNumber(photosMissing)}` : ''}
								</span>
							{/if}
						</p>
					</div>
					{#if steps > 1}
						<div class="w-12 shrink-0 pt-0.5 text-right">
							<p class="text-xs text-[var(--focus-ink-2)] tabular-nums">{formatNumber(stepsDone)}/{formatNumber(steps)}</p>
							<div class="mt-1 h-1 overflow-hidden rounded-full bg-white/10" aria-hidden="true">
								<div class="h-full rounded-full {isLate && !isDone ? 'bg-[var(--focus-hot)]' : 'bg-[var(--focus-amber)]'}" style:width="{(stepsDone / steps) * 100}%"></div>
							</div>
						</div>
					{/if}
				</li>
			{/each}
		</ul>
		{#if lists.length > SHOWN}<p class="pt-1 text-xs text-[var(--focus-mute)]">{t('focus.att.more', { count: lists.length - SHOWN })}</p>{/if}
	{/if}

	{#if data.proof_photos}
		<!-- Proof photos today, in words: missing first. -->
		<div class="mt-4 flex flex-wrap items-center gap-2">
			<span class="mr-1 text-xs font-semibold tracking-wide text-[var(--focus-mute)] uppercase">{t('focus.check.photos')}</span>
			{#if missing}<span class="focus-chip font-semibold" style="color: var(--focus-hot)">{t('focus.proof.missing', { count: formatNumber(missing) })}</span>{/if}
			{#if late}<span class="focus-chip" style="color: var(--focus-gold)">{t('focus.proof.late', { count: formatNumber(late) })}</span>{/if}
			{#if waitingPhotos}<span class="focus-chip">{t('focus.proof.waiting', { count: formatNumber(waitingPhotos) })}</span>{/if}
			{#if onTime}<span class="focus-chip focus-chip-quiet">{t('focus.proof.on_time', { count: formatNumber(onTime) })}</span>{/if}
			{#if !missing && !late && !waitingPhotos && !onTime}<span class="text-xs text-[var(--focus-mute)]">{t('focus.proof.none')}</span>{/if}
		</div>
	{/if}

	{#if toClean.length}
		<h3 class="mt-5 focus-sub">{t('focus.check.to_clean')}</h3>
		<div class="mt-2 flex flex-wrap gap-2">
			{#each toClean as w, i (i)}
				<span class="focus-chip {w.overdue ? 'ring-1 ring-[var(--focus-hot)]/50' : ''}">
					<span class="font-semibold text-white">{str(w.table)}</span>
					<span class="text-[var(--focus-mute)] tabular-nums">{span(num(w.minutes) ?? 0)}</span>
					{#if w.overdue}<span class="font-semibold text-[var(--focus-hot)]">{t('focus.check.overdue_word')}</span>{/if}
				</span>
			{/each}
		</div>
	{/if}

	{#if Object.keys(now).length}
		<p class="mt-4 border-t border-white/[0.06] pt-3 text-xs text-[var(--focus-mute)] tabular-nums">
			{[tn('focus.tables.guests', num(now.guests) ?? 0), t('focus.tables.in_use', { count: formatNumber(num(now.in_use) ?? 0) }), t('focus.tables.free', { count: formatNumber(num(now.free) ?? 0) })].join(' · ')}
		</p>
	{/if}
</Frame>

<style>
	.check-ring {
		transition: stroke-dashoffset 0.9s cubic-bezier(0.22, 0.8, 0.2, 1);
	}
	@media (prefers-reduced-motion: reduce) {
		.check-ring {
			transition: none;
		}
	}
</style>
