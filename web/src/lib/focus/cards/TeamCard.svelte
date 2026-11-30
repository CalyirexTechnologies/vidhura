<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { list, num, obj, str, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// "Who is in today?": counts by status, then each person with their time in or how late they are.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const ORDER = ['not_in', 'late', 'in', 'due', 'out', 'on_leave', 'absent', 'off'];
	const TONE: Record<string, string> = {
		not_in: 'var(--focus-hot)',
		absent: 'var(--focus-hot)',
		late: 'var(--focus-gold)',
		in: 'var(--focus-amber)',
		due: 'var(--focus-mute)',
		out: 'var(--focus-mute)',
		on_leave: 'var(--focus-mute)',
		off: 'var(--focus-faint)'
	};
	const counts = $derived(
		Object.entries(obj(data.counts))
			.map(([status, n]) => ({ status, n: num(n) ?? 0 }))
			.filter((c) => c.n > 0)
			.sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status))
	);
	const people = $derived(list(data.people).filter((p) => str(p.status) !== 'off'));
	const initials = (name: string) =>
		name
			.split(/\s+/)
			.filter(Boolean)
			.slice(0, 2)
			.map((w) => [...w][0]?.toUpperCase() ?? '')
			.join('');
	const statusLabel = (s: string) => t(`focus.team.${['in', 'late', 'not_in', 'out', 'on_leave', 'absent', 'due', 'off'].includes(s) ? s : 'in'}`);
	function when(p: Data): string {
		const s = str(p.status);
		const late = num(p.late_minutes) ?? 0;
		const first = str(p.first_in);
		const shift = obj(p.shift);
		if (s === 'late' && late) return t('focus.team.late_by', { minutes: formatNumber(late) });
		if ((s === 'in' || s === 'out') && first) return t('focus.team.since', { time: first });
		if ((s === 'not_in' || s === 'due') && str(shift.start)) return t('focus.team.shift', { start: str(shift.start) });
		return '';
	}
</script>

<Frame title={t('focus.v.team_today')} {onclose} urgent={counts.some((c) => c.status === 'not_in' || c.status === 'absent')}>
	{#if counts.length}
		<div class="flex flex-wrap gap-2">
			{#each counts as c (c.status)}
				<span class="focus-chip">
					<span class="size-2 rounded-full" style="background: {TONE[c.status] ?? 'var(--focus-mute)'}" aria-hidden="true"></span>
					<span class="font-semibold text-white tabular-nums">{formatNumber(c.n)}</span>
					{statusLabel(c.status)}
				</span>
			{/each}
		</div>
	{/if}
	{#if people.length}
		<ul class="mt-3 divide-y divide-white/[0.06]">
			{#each people.slice(0, 7) as p, i (i)}
				<li class="flex items-center gap-3 py-2.5">
					<span class="grid size-9 shrink-0 place-items-center rounded-full bg-white/[0.08] text-xs font-semibold text-[var(--focus-ink-2)] ring-1 ring-white/10" aria-hidden="true"
						>{initials(str(p.name))}</span
					>
					<div class="min-w-0 flex-1 leading-tight">
						<p class="truncate text-sm font-medium text-white">{str(p.name)}</p>
						<p class="truncate text-xs text-[var(--focus-mute)]">{str(p.role)}</p>
					</div>
					<div class="shrink-0 text-right leading-tight">
						<p class="inline-flex items-center gap-1.5 text-[0.8125rem] font-medium text-white">
							<span class="size-1.5 rounded-full" style="background: {TONE[str(p.status)] ?? 'var(--focus-mute)'}" aria-hidden="true"></span>
							{statusLabel(str(p.status))}
						</p>
						{#if when(p)}<p class="text-xs text-[var(--focus-mute)] tabular-nums">{when(p)}</p>{/if}
					</div>
				</li>
			{/each}
		</ul>
		{#if people.length > 7}<p class="pt-1 text-xs text-[var(--focus-mute)]">{t('focus.att.more', { count: people.length - 7 })}</p>{/if}
	{:else}
		<p class="text-sm text-[var(--focus-ink-2)]">{t('focus.team.nobody')}</p>
	{/if}
</Frame>
