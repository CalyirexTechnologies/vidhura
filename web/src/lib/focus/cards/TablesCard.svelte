<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { floorTitle } from '../titles.ts';
	import { inr, list, num, obj, str, tn, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// "How are the tables?": guests, tables in use and free, then each seated table with how long it has been seated
	// (warmer the longer) and its bill so far; checklists and cleaning waiting underneath, and today's proof photos.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const proof = $derived(obj(data.proof_photos));
	const proofTotals = $derived(obj(proof.totals));
	/** Each state's count and colour: missing and late first, the good news after. */
	const PROOF = [
		['missing', 'var(--focus-hot)'],
		['late', 'var(--focus-gold)'],
		['waiting', 'rgba(255,255,255,0.35)'],
		['added_later', 'rgba(255,255,255,0.55)'],
		['on_time', 'var(--focus-amber)']
	] as const;
	const proofStates = $derived(PROOF.map(([key, color]) => ({ key, color, count: num(proofTotals[key]) ?? 0 })).filter((s) => s.count > 0));
	/** The lists still short of photos (missing or late), named. */
	const proofShort = $derived(
		list(proof.lists)
			.filter((l) => (num(l.missing) ?? 0) + (num(l.late) ?? 0) > 0)
			.slice(0, 4)
	);
	const outlets = $derived(new Set(list(proof.lists).map((l) => str(l.outlet))).size);

	const now = $derived(obj(data.tables_now));
	const floors = $derived(list(now.floors));
	const overdue = $derived(num(data.checklists_overdue) ?? 0);
	const cleaning = $derived(num(data.cleanups_waiting) ?? 0);
	/** Seated a long time reads warmer: under 45 minutes calm, up to 90 amber, beyond that red-orange. */
	const warmth = (minutes: number) => (minutes >= 90 ? 'var(--focus-hot)' : minutes >= 45 ? 'var(--focus-gold)' : 'rgba(255,255,255,0.35)');
	const minutes = (m: number) => (m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : t('focus.tables.min', { minutes: formatNumber(m) }));
</script>

<Frame title={floorTitle()} {onclose}>
	<div class="flex flex-wrap items-end gap-x-5 gap-y-2">
		<div>
			<p class="focus-hero">{formatNumber(num(now.guests) ?? 0)}</p>
			<p class="text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.tables.guests_label')}</p>
		</div>
		<div class="mb-1 flex flex-wrap gap-2">
			<span class="focus-chip">{t('focus.tables.in_use', { count: formatNumber(num(now.in_use) ?? 0) })}</span>
			<span class="focus-chip focus-chip-quiet">{t('focus.tables.free', { count: formatNumber(num(now.free) ?? 0) })}</span>
		</div>
	</div>

	{#each floors as floor, f (f)}
		{@const seated = list(floor.seated)}
		<section class="mt-4">
			<h3 class="flex items-baseline justify-between gap-2 focus-sub">
				<span>{str(floor.floor)}</span>
				{#if num(floor.open_bills_rupees)}<span class="font-normal text-[var(--focus-mute)] normal-case">{t('focus.tables.open_bills', { amount: inr(num(floor.open_bills_rupees)) })}</span>{/if}
			</h3>
			{#if seated.length}
				<ul class="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3">
					{#each seated as table, i (i)}
						{@const m = num(table.minutes) ?? 0}
						<li class="relative overflow-hidden rounded-xl bg-white/[0.05] p-2.5 ring-1 ring-white/[0.08] ring-inset">
							<span class="absolute inset-y-0 left-0 w-[3px]" style="background: {warmth(m)}" aria-hidden="true"></span>
							<p class="truncate text-sm font-semibold text-white">{str(table.table)}</p>
							<p class="text-xs text-[var(--focus-ink-2)] tabular-nums">{tn('focus.tables.guests', num(table.guests) ?? 0)} · {minutes(m)}</p>
							<p class="text-xs text-[var(--focus-mute)] tabular-nums">{inr(num(table.bill_rupees))}</p>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="mt-1 text-sm text-[var(--focus-mute)]">{t('focus.tables.none_seated')}</p>
			{/if}
		</section>
	{/each}

	{#if overdue || cleaning}
		<div class="mt-4 flex flex-wrap gap-2">
			{#if cleaning}<span class="focus-chip"><span class="size-2 rounded-full bg-[var(--focus-gold)]" aria-hidden="true"></span>{tn('focus.tables.cleanups_waiting', cleaning)}</span>{/if}
			{#if overdue}<span class="focus-chip"><span class="size-2 rounded-full bg-[var(--focus-hot)]" aria-hidden="true"></span>{tn('focus.tables.checklists_overdue', overdue)}</span>{/if}
		</div>
	{/if}

	{#if data.proof_photos}
		<!-- Today's proof photos: on time, late, missing, still to come; the lists short of photos by name. -->
		<section class="mt-4">
			<h3 class="focus-sub">{t('focus.tables.proof')}</h3>
			{#if proofStates.length}
				<div class="mt-2 flex flex-wrap gap-2">
					{#each proofStates as s (s.key)}
						<span class="focus-chip"><span class="size-2 rounded-full" style:background={s.color} aria-hidden="true"></span>{t(`focus.proof.${s.key}`, { count: formatNumber(s.count) })}</span>
					{/each}
				</div>
				{#if proofShort.length}
					<ul class="mt-2.5 space-y-1.5">
						{#each proofShort as l, i (i)}
							<li class="flex items-baseline justify-between gap-3 text-sm">
								<span class="min-w-0 truncate text-white">{str(l.list)}{#if outlets > 1}<span class="text-[var(--focus-mute)]">{` · ${str(l.outlet)}`}</span>{/if}</span>
								<span class="shrink-0 text-xs text-[var(--focus-hot)] tabular-nums">
									{[num(l.missing) ? t('focus.proof.missing', { count: formatNumber(num(l.missing) ?? 0) }) : '', num(l.late) ? t('focus.proof.late', { count: formatNumber(num(l.late) ?? 0) }) : '']
										.filter(Boolean)
										.join(' · ')}
								</span>
							</li>
						{/each}
					</ul>
				{/if}
			{:else}
				<p class="mt-1 text-sm text-[var(--focus-mute)]">{t('focus.proof.none')}</p>
			{/if}
		</section>
	{/if}
</Frame>
