<script lang="ts">
	// One table on the board: its name and state, the seats under it, who serves it and the running bill.
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { duration, firstName, guestsText, kindLabel, seatsFor, sinceText, usesSeats, type Table } from './floor.ts';
	import CameraBadge from './CameraBadge.svelte';
	import Seats from './Seats.svelte';

	let {
		table,
		drift = 0,
		setup = false,
		onclick
	}: { table: Table; /** seconds since the board was loaded */ drift?: number; setup?: boolean; onclick?: () => void } = $props();

	const waiting = $derived(table.status === 'needs_cleaning' || table.status === 'cleaning');
	const overdue = $derived(waiting && table.cleaning_overdue);
	const tone = $derived(overdue ? 'danger' : table.status === 'ready' ? 'success' : table.status === 'in_use' ? 'info' : 'warning');
	const look: Record<string, string> = {
		success: 'bg-success-100/70 ring-success/25 hover:ring-success/50',
		info: 'bg-info-100 ring-info/30 hover:ring-info/55',
		warning: 'bg-warning-100 ring-warning/35 hover:ring-warning/60',
		danger: 'bg-danger-100 ring-danger/45 hover:ring-danger/70'
	};
	const ink: Record<string, string> = { success: 'text-success', info: 'text-info', warning: 'text-warning', danger: 'text-danger' };

	const minutes = $derived.by(() => {
		if (table.status === 'in_use') return (table.seated_minutes ?? Math.floor(table.seconds_in_status / 60)) + Math.floor(drift / 60);
		if (waiting) return Math.floor((table.seconds_in_status + drift) / 60);
		return null;
	});
	const timeLabel = $derived(minutes === null ? '' : sinceText(table.status, minutes));
	const withNames = $derived(table.joined_to_name || table.joined.join(', '));
	const seats = $derived(table.seats.length ? table.seats : seatsFor(table.capacity, 0));
	const people = $derived(table.status === 'in_use' && !table.joined_to && table.guests ? guestsText(table.guests) : '');
	const waiter = $derived(firstName(table.waiter_name));
</script>

<svelte:element
	this={onclick ? 'button' : 'div'}
	type={onclick ? 'button' : undefined}
	class="flex h-full w-full flex-col gap-3 rounded-2xl p-3.5 text-left ring-1 transition select-none sm:p-4 {look[tone]} {onclick ? 'active:scale-[0.98]' : ''}"
	aria-haspopup={onclick ? 'dialog' : undefined}
	role={onclick ? undefined : 'group'}
	{onclick}
>
	<div class="flex w-full items-start justify-between gap-2">
		<div class="min-w-0">
			<p class="truncate text-base leading-tight font-extrabold text-ink sm:text-lg">{table.name}</p>
			<p class="mt-1 inline-flex items-center gap-1.5 text-xs font-bold {ink[tone]}">
				<span class="size-2 shrink-0 rounded-full bg-current {table.status === 'cleaning' ? 'animate-pulse' : ''}" aria-hidden="true"></span>
				{t(`floor.status.${table.status}`)}
			</p>
		</div>
		{#if setup}
			<span class="grid size-8 shrink-0 place-items-center rounded-full bg-paper/80 text-ink-2 ring-1 ring-rule-2" aria-hidden="true">
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor"><path d="M13.6 3.2a2 2 0 0 1 2.8 2.8l-.8.8-2.8-2.8.8-.8Zm-1.9 1.9 2.8 2.8-7.7 7.7-3.3.6.6-3.3 7.6-7.8Z" /></svg>
			</span>
			<span class="sr-only">{t('common.edit')}</span>
		{:else if minutes !== null}
			<span class="shrink-0 pt-0.5 text-sm font-bold tabular {ink[tone]}"><span class="sr-only">{timeLabel}</span><span aria-hidden="true">{duration(minutes)}</span></span>
		{/if}
	</div>

	{#if usesSeats(table)}
		<div class="flex w-full justify-center py-0.5"><Seats {seats} {tone} /></div>
	{/if}

	<div class="mt-auto flex w-full flex-col gap-1">
		{#if setup || table.status === 'ready' || waiting}
			<p class="text-xs font-semibold text-slate">
				{usesSeats(table) ? t('floor.seats_n', { count: formatNumber(table.capacity) }) : kindLabel(table.kind)}
			</p>
		{:else}
			<div class="flex min-h-5 items-center justify-between gap-2 text-xs">
				<span class="min-w-0 truncate font-semibold text-ink-2">
					{[people, waiter].filter(Boolean).join(' · ')}
					{#if waiter}<span class="sr-only">{t('floor.served_by', { name: table.waiter_name })}</span>{/if}
				</span>
				{#if table.bill}
					<span class="shrink-0 text-sm font-extrabold text-ink tabular">{rupees(table.bill.total_paise)}</span>
				{/if}
			</div>
		{/if}
		{#if withNames && !setup}
			<p class="flex items-center gap-1 text-xs font-semibold text-ink-2">
				<svg viewBox="0 0 20 20" class="size-3.5 shrink-0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"
					><path d="M8.5 11.5a3 3 0 0 0 4.2 0l2.6-2.6a3 3 0 0 0-4.2-4.2l-.9.9M11.5 8.5a3 3 0 0 0-4.2 0l-2.6 2.6a3 3 0 0 0 4.2 4.2l.9-.9" /></svg
				>
				<span class="truncate">{t('floor.with', { names: withNames })}</span>
			</p>
		{/if}
		{#if !setup}<CameraBadge resourceId={table.id} />{/if}
		{#if overdue && !setup}
			<p class="flex items-center gap-1 text-xs font-bold text-danger">
				<svg viewBox="0 0 20 20" class="size-3.5 shrink-0" fill="currentColor" aria-hidden="true"
					><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
				>
				{t('floor.overdue')}
			</p>
		{/if}
	</div>
</svelte:element>
