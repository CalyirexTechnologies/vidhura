<script lang="ts">
	import type { Snippet } from 'svelte';
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { categoryLabel, dayLabel, isoDate, type Expense } from './money.ts';

	// One expense as a list row: what it was for, who was paid, how much, and where it stands.
	let {
		expense: e,
		showLocation = false,
		showDate = false,
		showPerson = false,
		mine = false,
		hideKind = false,
		actions
	}: {
		expense: Expense;
		showLocation?: boolean;
		showDate?: boolean;
		showPerson?: boolean;
		mine?: boolean;
		hideKind?: boolean;
		actions?: Snippet<[Expense]>;
	} = $props();

	const kind = $derived(e.kind ?? 'bill');
	const dead = $derived(e.status === 'void' || e.status === 'rejected');

	type Badge = { text: string; tone: string };
	const badges = $derived.by(() => {
		const out: Badge[] = [];
		if (kind === 'claim' && !mine) out.push({ text: t('money.kind.claim'), tone: 'bg-info-100 text-info' });
		if (kind === 'petty' && !hideKind) out.push({ text: t('money.kind.petty'), tone: 'bg-surface text-ink-2' });
		if (e.status === 'pending') out.push({ text: t('money.status.pending'), tone: 'bg-warning-100 text-warning' });
		else if (e.status === 'rejected') out.push({ text: t('money.status.rejected'), tone: 'bg-danger-100 text-danger' });
		else if (e.status === 'void') out.push({ text: t('money.status.void'), tone: 'bg-surface text-slate' });
		else if (kind === 'claim' && e.paid_back_at) out.push({ text: t('money.status.paid_back'), tone: 'bg-success-100 text-success' });
		else if (kind === 'claim') out.push({ text: t(mine ? 'money.status.approved_unpaid' : 'money.status.to_pay_back'), tone: 'bg-warning-100 text-warning' });
		if (e.recurring) out.push({ text: t('money.kind.regular'), tone: 'bg-surface text-ink-2' });
		return out;
	});

	const details = $derived(
		[
			showDate ? dayLabel(e.spent_on) : '',
			e.vendor,
			showLocation ? e.location_name : '',
			kind === 'bill' && e.paid_by ? t(`money.paid.${e.paid_by}`) : ''
		].filter(Boolean)
	);
</script>

<li class="flex flex-col gap-1.5 px-4 py-3 {dead ? 'opacity-70' : ''}">
	<div class="flex items-start justify-between gap-3">
		<div class="min-w-0">
			<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
				<p class="font-bold [overflow-wrap:anywhere]">{categoryLabel(e.category_name, e.main)}</p>
				{#each badges as b (b.text)}
					<span class="rounded-full px-2 py-0.5 text-xs font-bold whitespace-nowrap {b.tone}">{b.text}</span>
				{/each}
			</div>
			{#if details.length}<p class="mt-0.5 text-sm text-ink-2 [overflow-wrap:anywhere]">{details.join(' · ')}</p>{/if}
		</div>
		<div class="shrink-0 text-right">
			<p class="font-extrabold tabular {dead ? 'line-through' : ''}">{rupees(e.amount_paise)}</p>
			{#if e.gst_paise}<p class="text-xs text-slate tabular">{t('money.incl_gst', { amount: rupees(e.gst_paise) })}</p>{/if}
		</div>
	</div>
	{#if e.note}<p class="text-sm text-slate [overflow-wrap:anywhere]">{e.note}</p>{/if}
	{#if showPerson && e.created_by_name}
		<p class="text-sm text-slate">{t(kind === 'claim' ? 'money.claimed_by' : 'money.added_by', { name: e.created_by_name, date: dayLabel(isoDate(new Date(e.created_at))) })}</p>
	{/if}
	{#if e.status === 'void' && e.void_reason}
		<p class="text-sm text-slate">{t('money.void_reason', { reason: e.void_reason })}</p>
	{:else if e.status === 'rejected' && e.void_reason}
		<p class="text-sm text-danger">{t('money.reject_reason', { reason: e.void_reason })}</p>
	{/if}
	{#if e.receipt_url || actions}
		<div class="-mb-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
			{#if e.receipt_url}
				<a href={e.receipt_url} target="_blank" rel="noopener" class="-ml-2 inline-flex min-h-10 items-center gap-1.5 rounded-lg px-2 text-sm font-bold text-ink-2 underline decoration-rule-2 underline-offset-4 hover:bg-surface">
					<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M5 2.75A1.75 1.75 0 0 1 6.75 1h6.5A1.75 1.75 0 0 1 15 2.75v14.5a.75.75 0 0 1-1.16.63L12 16.7l-1.84 1.18a.75.75 0 0 1-.82 0L7.5 16.7l-1.34.86A.75.75 0 0 1 5 17V2.75Zm3 3a.75.75 0 0 0 0 1.5h4a.75.75 0 0 0 0-1.5H8Zm0 3a.75.75 0 0 0 0 1.5h4a.75.75 0 0 0 0-1.5H8Z" /></svg>
					{t('money.receipt')}
				</a>
			{/if}
			{@render actions?.(e)}
		</div>
	{/if}
</li>
