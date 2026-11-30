<script lang="ts">
	import { untrack } from 'svelte';
	import { percent, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { dateLabel, perUnit } from '../inventory/inventory.ts';
	import type { CostChange } from '../inventory/inventory.ts';
	import type { Bill, BillDesk, BillKind } from './bills.svelte.ts';
	import ExpenseDraft from './ExpenseDraft.svelte';
	import PurchaseDraft from './PurchaseDraft.svelte';

	// One uploaded bill: reading -> ready to check -> saved (or failed, with Try again). Opening it shows the form
	// for what it is, next to the bill itself on wide screens.
	let { bill, desk, ontoggle, onsaved }: { bill: Bill; desk: BillDesk; ontoggle: (bill: Bill) => void; onsaved: (bill: Bill) => void } = $props();

	type Tone = 'muted' | 'info' | 'warning' | 'danger' | 'success' | 'plain';
	const TONES: Record<Tone, string> = {
		muted: 'bg-surface text-ink-2',
		info: 'bg-info-100 text-info',
		warning: 'bg-warning-100 text-warning',
		danger: 'bg-danger-100 text-danger',
		success: 'bg-success-100 text-success',
		plain: 'bg-paper text-ink ring-1 ring-rule-2'
	};

	const canOpen = $derived((bill.status === 'ready' || bill.status === 'saving') && bill.kind !== 'not_a_bill');
	const isRead = $derived(!!bill.read);
	const kinds = $derived(([desk.canStock && 'stock_purchase', desk.canExpense && 'expense'] as const).filter(Boolean) as BillKind[]);
	const p = $derived(`bill-${bill.id}`);

	// Look again for "already entered" whenever what identifies the bill changes, or something was saved here.
	$effect(() => {
		void [desk.version, bill.kind, bill.supplier, bill.invoiceNumber, bill.read];
		untrack(() => {
			if (bill.read && bill.status !== 'saved') desk.checkPurchase(bill);
		});
	});
	$effect(() => {
		void [desk.version, bill.kind, bill.billNumber, bill.spentOn, bill.vendor, bill.read];
		untrack(() => {
			if (bill.read && bill.status !== 'saved') desk.checkExpense(bill);
		});
	});

	const title = $derived(isRead ? bill.title || t('bills.meta.no_vendor') : bill.name);
	const size = (bytes: number) => (bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`);
	const meta = $derived.by(() => {
		if (!isRead) return [bill.isPdf ? 'PDF' : '', size(bill.original.size)].filter(Boolean).join(' · ');
		const gst = bill.gstTotal;
		return [
			bill.date ? dateLabel(bill.date, { day: 'numeric', month: 'short', year: 'numeric' }) : t('bills.meta.no_date'),
			gst ? t('bills.meta.gst', { amount: rupees(gst) }) : ''
		]
			.filter(Boolean)
			.join(' · ');
	});

	const lineWords = (n: number) => (n === 1 ? t('bills.badge.lines_one') : t('bills.badge.lines', { n }));

	const chips = $derived.by(() => {
		const out: { text: string; tone: Tone; spin?: boolean }[] = [];
		const s = bill.status;
		if (s === 'queued') out.push({ text: t('bills.status.queued'), tone: 'muted' });
		else if (s === 'reading') out.push({ text: t('bills.status.reading'), tone: 'info', spin: true });
		else if (s === 'failed') out.push({ text: t('bills.status.failed'), tone: 'danger' });
		else if (s === 'saved' && bill.saved) {
			const sv = bill.saved;
			if (sv.purchase) out.push(sv.posted ? { text: t('bills.badge.saved_stock'), tone: 'success' } : { text: t('bills.badge.saved_draft'), tone: 'warning' });
			if (sv.expense)
				out.push(sv.expense.status === 'pending' ? { text: t('bills.badge.pending'), tone: 'warning' } : { text: t('bills.badge.saved_expense'), tone: 'success' });
		} else {
			if (bill.kind === 'not_a_bill') out.push({ text: t('bills.kind.not_a_bill'), tone: 'warning' });
			else if (bill.kind === 'stock_purchase') {
				const lines = lineWords(bill.lines.length);
				const n = bill.toMatch;
				out.push({ text: n ? t('bills.badge.stock_match', { lines, n }) : t('bills.badge.stock', { lines }), tone: n ? 'warning' : 'plain' });
				if (bill.duplicate) out.push({ text: t('bills.badge.already'), tone: 'danger' });
				if (!desk.canStock) out.push({ text: t('bills.badge.no_perm'), tone: 'warning' });
			} else {
				out.push({ text: t('bills.badge.expense', { group: t(`bills.group.${desk.mainOf(bill)}`) }), tone: 'plain' });
				if (bill.expenseDup) out.push({ text: t('bills.badge.maybe_dupe'), tone: 'warning' });
				if (!desk.canExpense) out.push({ text: t('bills.badge.no_perm'), tone: 'warning' });
			}
			if (s === 'saving') out.push({ text: t('bills.status.saving'), tone: 'info', spin: true });
			else if (bill.kind !== 'not_a_bill' && !desk.needsLook(bill)) out.push({ text: t('bills.status.ready'), tone: 'success' });
		}
		return out;
	});

	const ring = $derived(
		bill.open
			? 'ring-ink/25 shadow-lg'
			: bill.status === 'failed' || bill.duplicate
				? 'ring-danger/30'
				: bill.status === 'saved'
					? 'ring-success/30'
					: 'ring-rule'
	);

	const changeWords = (c: CostChange) =>
		t(c.change_pct >= 0 ? 'inv.pur.went_up' : 'inv.pur.went_down', {
			name: c.stock_item,
			pct: percent(Math.abs(c.change_pct)),
			old: perUnit(c.old_paise, c.unit),
			new: perUnit(c.new_paise, c.unit)
		});

	function fileAs(kind: BillKind) {
		desk.switchKind(bill, kind);
		ontoggle(bill);
	}

	let showBill = $state(false);
</script>

{#snippet thumb()}
	<span class="relative grid size-14 shrink-0 place-items-center overflow-hidden rounded-xl bg-wash ring-1 ring-rule sm:size-16">
		{#if bill.isImage}
			<img src={bill.url} alt="" class="size-full object-cover" />
		{:else}
			<span class="flex flex-col items-center text-danger" aria-hidden="true">
				<svg viewBox="0 0 24 24" class="size-6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"
					><path d="M7 3.75h7.25l4 4v11.5c0 .55-.45 1-1 1H7c-.55 0-1-.45-1-1V4.75c0-.55.45-1 1-1Z" /><path d="M14 3.75V8h4.25" /></svg
				>
				<span class="text-[0.625rem] leading-none font-extrabold tracking-wide">PDF</span>
			</span>
		{/if}
		{#if bill.status === 'saved'}
			<span class="absolute inset-0 grid place-items-center bg-success/70 text-paper" aria-hidden="true">
				<svg viewBox="0 0 20 20" class="size-7" fill="currentColor"><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.58l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg>
			</span>
		{/if}
	</span>
{/snippet}

{#snippet head()}
	{@render thumb()}
	<span class="flex min-w-0 flex-1 flex-col gap-0.5">
		<span class="flex items-start justify-between gap-3">
			<span class="line-clamp-2 min-w-0 font-bold [overflow-wrap:anywhere]">{title}</span>
			{#if isRead && bill.kind !== 'not_a_bill' && bill.total}<span class="shrink-0 font-extrabold tabular">{rupees(bill.total)}</span>{/if}
		</span>
		<span class="truncate text-sm text-slate">{meta}</span>
		<span class="mt-1.5 flex flex-wrap items-center gap-1.5">
			{#each chips as c, i (i)}
				<span class="inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs leading-snug font-bold {TONES[c.tone]}">
					{#if c.spin}<span class="size-3 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
					{c.text}
				</span>
			{/each}
		</span>
	</span>
{/snippet}

<li id={p} class="scroll-mt-20 overflow-clip rounded-2xl bg-paper ring-1 transition-shadow {ring}">
	<div class="flex items-start">
		{#if canOpen}
			<button
				type="button"
				class="flex min-w-0 flex-1 items-start gap-3 p-3 text-left transition hover:bg-wash/60 sm:p-4"
				aria-expanded={bill.open}
				aria-controls="{p}-form"
				onclick={() => ontoggle(bill)}
			>
				{@render head()}
				<span class="mt-1 grid size-8 shrink-0 place-items-center rounded-full text-ink-2 {bill.open ? 'bg-surface' : ''}" aria-hidden="true">
					<svg viewBox="0 0 20 20" class="size-4 transition {bill.open ? 'rotate-180' : ''}" fill="currentColor"
						><path d="M5.2 7.2a.75.75 0 0 1 1.06 0L10 10.94l3.74-3.74a.75.75 0 1 1 1.06 1.06l-4.27 4.27a.75.75 0 0 1-1.06 0L5.2 8.26a.75.75 0 0 1 0-1.06Z" /></svg
					>
				</span>
				<span class="sr-only">{bill.open ? t('bills.close') : t('bills.open')}</span>
			</button>
		{:else}
			<div class="flex min-w-0 flex-1 items-start gap-3 p-3 sm:p-4">{@render head()}</div>
			{#if bill.status === 'queued' || bill.status === 'reading'}
				<button
					type="button"
					class="m-1.5 grid size-11 shrink-0 place-items-center rounded-full text-slate transition hover:bg-surface hover:text-ink"
					aria-label={t('bills.remove_named', { name: bill.name })}
					onclick={() => desk.remove(bill)}
				>
					<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg>
				</button>
			{/if}
		{/if}
	</div>

	{#if bill.status === 'reading'}
		<div class="h-1 overflow-hidden bg-wash" role="progressbar" aria-label={t('bills.status.reading')}>
			<div class="progress h-full bg-accent"></div>
		</div>
		<p class="px-3 pb-2.5 text-xs text-slate sm:px-4">{t('bills.status.reading_hint')}</p>
	{/if}

	{#if bill.status === 'failed'}
		<div class="flex flex-col gap-2 border-t border-rule px-3 py-3 sm:px-4">
			<p class="text-sm text-danger" role="alert">{bill.error}</p>
			<div class="flex flex-wrap gap-2">
				{#if bill.errorKind === 'credits' && desk.canCredits}<Button class="min-h-11" variant="secondary" href="/app/settings/credits">{t('bills.top_up')}</Button>{/if}
				{#if bill.errorKind !== 'file'}<Button class="min-h-11" variant="secondary" onclick={() => desk.retry(bill)}>{t('bills.retry')}</Button>{/if}
				<Button class="min-h-11" variant="ghost" onclick={() => desk.remove(bill)}>{t('bills.remove')}</Button>
			</div>
		</div>
	{/if}

	{#if bill.status === 'ready' && bill.kind === 'not_a_bill'}
		<div class="flex flex-col gap-3 border-t border-rule px-3 py-3 sm:px-4">
			<p class="text-sm text-ink-2">{t('bills.not_bill.text')}</p>
			{#if kinds.length}
				<div class="flex flex-wrap items-center gap-2">
					<span class="text-sm font-semibold text-slate">{t('bills.not_bill.file_as')}</span>
					{#each kinds as k (k)}<Button class="min-h-11" variant="secondary" onclick={() => fileAs(k)}>{t(`bills.kind.${k}`)}</Button>{/each}
				</div>
			{/if}
			<div><Button class="min-h-11" variant="ghost" onclick={() => desk.remove(bill)}>{t('bills.remove')}</Button></div>
		</div>
	{/if}

	{#if bill.status === 'saved' && bill.saved}
		{@const sv = bill.saved}
		<div class="flex flex-col gap-2 border-t border-rule px-3 py-3 text-sm sm:px-4">
			{#if sv.purchase}
				<p class="font-semibold text-ink">
					{sv.posted ? t('bills.saved.stock', { amount: rupees(sv.purchase.total_paise) }) : t('bills.saved.draft', { amount: rupees(sv.purchase.total_paise) })}
				</p>
				{#each sv.costChanges.slice(0, 3) as c (c.stock_item)}<p class="text-ink-2">{changeWords(c)}</p>{/each}
				{#if sv.postProblem}
					<p class="text-warning">{t('bills.saved.post_failed', { reason: sv.postProblem })}</p>
					<div><Button class="min-h-11" variant="secondary" onclick={() => desk.postAgain(bill)}>{t('bills.pur.post_now')}</Button></div>
				{/if}
			{/if}
			{#if sv.expense}
				<p class="font-semibold text-ink">
					{sv.expense.status === 'pending'
						? t('bills.saved.pending', { amount: rupees(sv.expense.amount_paise) })
						: t('bills.saved.expense', { amount: rupees(sv.expense.amount_paise) })}
				</p>
			{/if}
			{#each sv.warnings as w (w)}<p class="text-warning">{w}</p>{/each}
			<div class="flex flex-wrap gap-x-4 gap-y-1">
				{#if sv.purchase}<a class="inline-flex min-h-11 items-center font-bold underline decoration-rule-2 underline-offset-4 hover:decoration-ink" href="/app/inventory?tab=purchases">{t('bills.saved.see_purchases')}</a>{/if}
				{#if sv.expense}<a class="inline-flex min-h-11 items-center font-bold underline decoration-rule-2 underline-offset-4 hover:decoration-ink" href="/app/money?tab=expenses">{t('bills.saved.see_expenses')}</a>{/if}
			</div>
		</div>
	{/if}

	{#if bill.open && canOpen}
		<div id="{p}-form" class="border-t border-rule">
			<div class="grid gap-5 p-3 sm:p-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-6">
				<!-- the bill itself, to check the numbers against -->
				<div class="min-w-0">
					<div class="hidden lg:sticky lg:top-20 lg:block">
						{#if bill.isImage}
							<a href={bill.url} target="_blank" rel="noopener" class="block" title={t('bills.see_full')}>
								<img src={bill.url} alt={t('bills.photo_alt', { name: bill.name })} class="max-h-[75vh] w-full rounded-xl bg-wash object-contain ring-1 ring-rule" />
							</a>
						{:else}
							<iframe src={bill.url} title={bill.name} class="h-[75vh] w-full rounded-xl bg-wash ring-1 ring-rule"></iframe>
						{/if}
					</div>
					<div class="lg:hidden">
						{#if bill.isImage}
							<button type="button" class="inline-flex min-h-11 items-center gap-2 text-sm font-bold text-ink-2 underline decoration-rule-2 underline-offset-4" aria-expanded={showBill} onclick={() => (showBill = !showBill)}>
								{showBill ? t('bills.hide_bill') : t('bills.see_bill')}
							</button>
							{#if showBill}<img src={bill.url} alt={t('bills.photo_alt', { name: bill.name })} class="mt-2 w-full rounded-xl bg-wash object-contain ring-1 ring-rule" />{/if}
						{:else}
							<a href={bill.url} target="_blank" rel="noopener" class="inline-flex min-h-11 items-center text-sm font-bold text-ink-2 underline decoration-rule-2 underline-offset-4">{t('bills.open_pdf')}</a>
						{/if}
					</div>
				</div>

				<div class="flex min-w-0 flex-col gap-4">
					<p class="flex items-start gap-2 rounded-xl bg-accent-100 p-3 text-sm font-semibold text-accent-txt ring-1 ring-accent-200">
						<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
							><path d="M10 1.5l1.6 4.4 4.4 1.6-4.4 1.6L10 13.5l-1.6-4.4L4 7.5l4.4-1.6L10 1.5Zm5 10 .8 2.2 2.2.8-2.2.8L15 17.5l-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" /></svg
						>
						<span>{t('bills.ai_check')}</span>
					</p>

					{#if kinds.length > 1}
						<fieldset>
							<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('bills.kind.legend')}</legend>
							<div class="grid grid-cols-2 gap-1 rounded-xl bg-surface p-1">
								{#each kinds as k (k)}
									<button
										type="button"
										aria-pressed={bill.kind === k}
										disabled={bill.status === 'saving'}
										onclick={() => desk.switchKind(bill, k)}
										class="min-h-11 rounded-lg px-2 py-2 text-sm font-bold transition {bill.kind === k ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
									>{t(`bills.kind.${k}`)}</button>
								{/each}
							</div>
							<p class="mt-1.5 text-sm text-slate">{t(`bills.kind.hint_${bill.kind}`)}</p>
						</fieldset>
					{/if}
					{#if bill.read?.kind === 'stock_purchase' && !desk.canStock}<Notice kind="info">{t('bills.kind.no_stock_perm')}</Notice>{/if}
					{#if bill.kind === 'expense' && !desk.canExpense}<Notice kind="warning">{t('bills.kind.no_expense_perm')}</Notice>{/if}

					{#if bill.kind === 'stock_purchase'}
						<PurchaseDraft {bill} {desk} {onsaved} />
					{:else}
						<ExpenseDraft {bill} {desk} {onsaved} />
					{/if}
				</div>
			</div>
		</div>
	{/if}
</li>

<style>
	/* Reading takes 5 to 15 seconds: the bar eases towards the end and waits there. */
	.progress {
		width: 4%;
		animation: reading 14s cubic-bezier(0.15, 0.6, 0.3, 1) forwards;
	}
	@keyframes reading {
		to {
			width: 92%;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.progress {
			animation: none;
			width: 50%;
			opacity: 0.6;
		}
	}
</style>
