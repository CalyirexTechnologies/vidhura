<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import ProgressRing from './ProgressRing.svelte';
	import { clock, closeToDeadline, dueLabel, proofOf, type Task } from './todo.ts';

	// One list or task on the To-do screen: how far it has got, when it is due, and anything to notice.
	let {
		task,
		showLocation = false,
		canSignOff = false,
		signing = false,
		now,
		onopen,
		onsignoff
	}: { task: Task; showLocation?: boolean; canSignOff?: boolean; signing?: boolean; now: number; onopen: () => void; onsignoff: () => void } = $props();

	const open = $derived(task.status === 'open');
	const done = $derived(task.items.filter((i) => i.done).length);
	const waitingSignOff = $derived(!open && !!task.needs_signoff && !task.signed_off_at);
	const critical = $derived(task.items.some((i) => i.problem && i.critical));
	/** Proof photos still to take on an open list: when they are due, or that the time has gone. */
	const proof = $derived(open ? proofOf(task, now) : null);
	const photosDue = $derived(!!proof && proof.missing > 0);
</script>

<li class="overflow-hidden rounded-2xl bg-paper ring-1 {task.overdue ? 'ring-danger/40' : 'ring-rule'}">
	<button onclick={onopen} class="flex min-h-[4.5rem] w-full items-center gap-3 p-4 text-left transition hover:bg-wash">
		<ProgressRing {done} total={task.items.length} finished={!open} alert={task.overdue} />
		<span class="min-w-0 flex-1">
			<span class="block font-bold leading-snug {open ? '' : 'text-ink-2'}">{task.title}</span>
			<span class="block text-sm text-slate">
				{#if !open && task.done_by_name}{t('todo.done_by', { name: task.done_by_name, time: clock(task.done_at) })}
				{:else if task.due_at}{dueLabel(task)}
				{:else}{t('cl.any_time')}{/if}{showLocation ? ` · ${task.location_name}` : ''}
			</span>
			{#if task.overdue || task.late || task.problems || task.kind === 'cleanup' || waitingSignOff || task.signed_off_at || photosDue || (task.link && open)}
				<span class="mt-1.5 flex flex-wrap gap-1.5">
					{#if task.overdue}<span class="chip bg-danger-100 text-danger">{t('cl.chip.overdue')}</span>{/if}
					{#if task.link && open}<span class="chip bg-info-100 text-info">{t('lic.todo.chip')}</span>{/if}
					{#if task.late}<span class="chip bg-warning-100 text-warning">{t('cl.chip.late')}</span>{/if}
					{#if proof && photosDue}
						{#if proof.closed}<span class="chip bg-danger-100 text-danger">{t('proof.chip.missing')}</span>
						{:else if closeToDeadline(proof)}<span class="chip bg-warning-100 text-warning">{t('proof.min_left_photos', { n: proof.minutesLeft ?? 0 })}</span>
						{:else}<span class="chip bg-surface text-ink-2">{t('proof.by', { time: proof.by })}</span>{/if}
					{/if}
					{#if task.problems}
						<span class="chip bg-danger-100 text-danger">
							{critical ? '⚠ ' : ''}{t(task.problems === 1 ? 'cl.chip.problem' : 'cl.chip.problems', { count: task.problems })}
						</span>
					{/if}
					{#if task.kind === 'cleanup' && open}<span class="chip bg-warning-100 text-warning">{t('todo.cleanup')}</span>{/if}
					{#if waitingSignOff}<span class="chip bg-info-100 text-info">{t('cl.chip.waiting_signoff')}</span>{/if}
					{#if task.signed_off_at}<span class="chip bg-success-100 text-success">✓ {t('cl.chip.signed_off')}</span>{/if}
				</span>
			{/if}
		</span>
		<svg viewBox="0 0 20 20" class="size-5 shrink-0 text-slate" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
			><path d="m8 5 5 5-5 5" /></svg
		>
	</button>
	{#if waitingSignOff && canSignOff}
		<div class="flex items-center justify-between gap-3 border-t border-rule bg-wash px-4 py-2.5">
			<span class="text-sm text-ink-2">{t('cl.signoff_needed')}</span>
			<Button variant="secondary" loading={signing} onclick={onsignoff} class="min-h-11">{t('cl.sign_off')}</Button>
		</div>
	{/if}
</li>

<style>
	.chip {
		display: inline-flex;
		align-items: center;
		border-radius: 999px;
		padding: 0.125rem 0.55rem;
		font-size: 0.75rem;
		font-weight: 700;
		line-height: 1.25rem;
	}
</style>
