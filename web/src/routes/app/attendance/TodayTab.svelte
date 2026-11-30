<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { formatNumber } from '#lib/format.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { addDays, clockLabel, dayLabel, duration, timeOf, today, type BoardShift, type BoardStatus } from './attendance.ts';

	type Row = components['schemas']['BoardRow'];
	type Chip = 'not_in' | 'absent' | 'late' | 'in' | 'on_leave';

	let date = $state(today());
	let rows = $state<Row[]>([]);
	let loading = $state(true);
	let error = $state('');
	let updatedAt = $state('');
	let filter = $state<Chip | null>(null);

	const isToday = $derived(date === today());
	const multiLocation = $derived((app.session?.locations.length ?? 0) > 1);

	const match: Record<Chip, (r: Row) => boolean> = {
		not_in: (r) => r.status === 'not_in',
		absent: (r) => r.status === 'absent',
		late: (r) => r.late_minutes > 0,
		in: (r) => (date === today() ? r.clocked_in : !!r.first_in),
		on_leave: (r) => r.status === 'on_leave'
	};
	const tone: Record<Chip, string> = {
		not_in: 'bg-danger-100 text-danger ring-danger/30',
		absent: 'bg-danger-100 text-danger ring-danger/30',
		late: 'bg-warning-100 text-warning ring-warning/30',
		in: 'bg-success-100 text-success ring-success/30',
		on_leave: 'bg-info-100 text-info ring-info/30'
	};
	const chips = $derived(
		(['not_in', 'absent', 'late', 'in', 'on_leave'] as Chip[])
			.map((key) => ({ key, count: rows.filter(match[key]).length }))
			.filter((c) => (c.key === 'not_in' ? isToday || c.count > 0 : c.key === 'absent' ? c.count > 0 : true))
	);
	const shown = $derived(filter ? rows.filter(match[filter]) : rows);

	const badge: Record<BoardStatus, string> = {
		not_in: 'bg-danger-100 text-danger',
		absent: 'bg-danger-100 text-danger',
		late: 'bg-warning-100 text-warning',
		in: 'bg-success-100 text-success',
		due: 'bg-wash text-ink-2 ring-1 ring-rule',
		out: 'bg-surface text-ink-2',
		on_leave: 'bg-info-100 text-info',
		off: 'bg-surface text-slate'
	};

	function chipLabel(key: Chip): string {
		if (key === 'in') return isToday ? t('att.chip.in_now') : t('att.chip.came_in');
		return t(`att.chip.${key}`);
	}

	function statusText(r: Row): string {
		const status = r.status as BoardStatus;
		const shift = r.shift as BoardShift | null;
		if (status === 'late') return t('att.st.late', { length: duration(r.late_minutes) });
		if (status === 'due' && shift) return t('att.st.due', { time: clockLabel(shift.start) });
		return t(`att.st.${status in badge ? status : 'off'}`);
	}

	async function load() {
		const day = date;
		if (!day) return;
		const { data, error: err } = await api.GET('/api/people/board/', { params: { query: { date: day } } });
		if (day !== date) return; // the day changed while this was loading
		loading = false;
		if (err || !data) {
			error = readError(err).message || t('common.error');
			return;
		}
		error = '';
		rows = data;
		updatedAt = new Date().toISOString();
	}

	// New day -> load it; today's board refreshes itself every minute.
	$effect(() => {
		const day = date;
		if (!day) return;
		untrack(() => {
			loading = true;
			filter = null;
			load();
		});
		if (day !== today()) return;
		const timer = setInterval(load, 60_000);
		return () => clearInterval(timer);
	});
</script>

<div class="mb-4 flex flex-wrap items-center gap-2">
	<div class="flex items-center gap-1">
		<button type="button" class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface" aria-label={t('att.prev_day')} onclick={() => (date = addDays(date || today(), -1))}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.27-5.27a.75.75 0 0 1 0-1.06l5.27-5.27a.75.75 0 0 1 1.06 0Z" /></svg>
		</button>
		<label class="sr-only" for="att-board-date">{t('att.date')}</label>
		<input id="att-board-date" type="date" class="input w-auto py-2 tabular" bind:value={date} />
		<button type="button" class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface" aria-label={t('att.next_day')} onclick={() => (date = addDays(date || today(), 1))}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M7.2 15.8a.75.75 0 0 1 0-1.06L11.94 10 7.2 5.26a.75.75 0 1 1 1.06-1.06l5.27 5.27a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 0 1-1.06 0Z" /></svg>
		</button>
	</div>
	<span class="text-sm font-semibold text-ink-2">{date ? (isToday ? t('att.today_is', { date: dayLabel(date, { weekday: 'long', day: 'numeric', month: 'long' }) }) : dayLabel(date, { weekday: 'long', day: 'numeric', month: 'long' })) : ''}</span>
	{#if !isToday}
		<button type="button" class="min-h-10 rounded-lg px-3 text-sm font-bold text-accent-txt hover:bg-accent-100" onclick={() => (date = today())}>{t('att.go_today')}</button>
	{/if}
</div>

{#if loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if error && !rows.length}
	<Notice kind="danger">{error}</Notice>
	<div class="mt-3"><Button variant="secondary" onclick={() => ((loading = true), load())}>{t('common.retry')}</Button></div>
{:else}
	{#if error}<div class="mb-3"><Notice kind="warning">{t('att.board_stale')}</Notice></div>{/if}

	<div class="mb-4 flex flex-wrap gap-2" role="group" aria-label={t('att.filter')}>
		{#each chips as chip (chip.key)}
			<button
				type="button"
				aria-pressed={filter === chip.key}
				onclick={() => (filter = filter === chip.key ? null : chip.key)}
				class="flex min-h-11 items-center gap-2 rounded-full px-4 py-1.5 text-sm font-bold ring-1 transition {tone[chip.key]} {filter === chip.key ? '!ring-2 !ring-ink' : ''}"
			>
				<span class="text-lg leading-none tabular">{formatNumber(chip.count)}</span>
				<span>{chipLabel(chip.key)}</span>
			</button>
		{/each}
	</div>

	{#if !rows.length}
		<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('att.board_empty')}</p>
	{:else if !shown.length}
		<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('att.filter_empty')}</p>
	{:else}
		<ul class="grid gap-2 xl:grid-cols-2">
			{#each shown as r (r.member_id)}
				{@const shift = r.shift as BoardShift | null}
				{@const status = r.status as BoardStatus}
				<li class="rounded-2xl bg-paper p-4 ring-1 {status === 'not_in' ? 'ring-danger/40' : 'ring-rule'}">
					<div class="flex items-start justify-between gap-3">
						<div class="min-w-0">
							<p class="truncate font-bold">{r.name}</p>
							<p class="truncate text-sm text-slate">{r.role}{multiLocation && r.location ? ` · ${r.location}` : ''}</p>
						</div>
						<span class="shrink-0 rounded-full px-2.5 py-1 text-xs font-bold whitespace-nowrap {badge[status] ?? badge.off}">{statusText(r)}</span>
					</div>
					<dl class="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
						<div>
							<dt class="text-xs text-slate">{t('att.col.shift')}</dt>
							<dd class="font-semibold tabular">{shift ? `${clockLabel(shift.start)} – ${clockLabel(shift.end)}` : t('att.no_shift')}</dd>
						</div>
						<div>
							<dt class="text-xs text-slate">{t('att.col.first_in')}</dt>
							<dd class="flex items-center gap-1 font-semibold tabular">
								{r.first_in ? clockLabel(r.first_in) : '—'}
								{#if r.selfie}
									<svg viewBox="0 0 20 20" class="size-3.5 text-slate" fill="currentColor" aria-hidden="true"><path d="M7.4 3.5a1 1 0 0 0-.86.5l-.7 1.2H4A2 2 0 0 0 2 7.2v7.3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.2a2 2 0 0 0-2-2h-1.84l-.7-1.2a1 1 0 0 0-.86-.5H7.4ZM10 14a3.2 3.2 0 1 1 0-6.4 3.2 3.2 0 0 1 0 6.4Z" /></svg>
									<span class="sr-only">{t('att.with_photo')}</span>
								{/if}
							</dd>
						</div>
						<div>
							<dt class="text-xs text-slate">{t('att.col.last_out')}</dt>
							<dd class="font-semibold tabular">{r.last_out && !r.clocked_in ? clockLabel(r.last_out) : '—'}</dd>
						</div>
						<div>
							<dt class="text-xs text-slate">{t('att.col.worked')}</dt>
							<dd class="font-semibold tabular">{r.minutes_worked || r.first_in ? duration(r.minutes_worked) : '—'}</dd>
						</div>
					</dl>
					{#if r.late_minutes > 0 && status !== 'late'}
						<p class="mt-2 text-xs font-semibold text-warning">{t('att.came_late', { length: duration(r.late_minutes) })}</p>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}

	{#if isToday && updatedAt}
		<p class="mt-4 text-xs text-slate">{t('att.updated', { time: timeOf(updatedAt) })}</p>
	{/if}
{/if}
