<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import LoadError from './LoadError.svelte';
	import ExpenseForm from './ExpenseForm.svelte';
	import ExpenseRow from './ExpenseRow.svelte';
	import MonthPicker from './MonthPicker.svelte';
	import ReasonSheet from './ReasonSheet.svelte';
	import { call, categoryLabel, dayLabel, problem, receiptForm, receiptPhoto, type Expense, type Kind, type Status } from './money.ts';

	// Every expense in a month: totals, filters, a list by day, adding one (with the AI receipt reader),
	// the accountant's CSV and cancelling with a reason.
	let { location, month = $bindable(), onchange }: { location: string; month: string; onchange: () => void } = $props();

	type Note = { kind: 'success' | 'warning' | 'danger'; text: string };

	let list = $state<Expense[]>([]);
	let loading = $state(true);
	let error = $state('');
	let note = $state<Note | null>(null);
	let kindFilter = $state<'' | Kind>('');
	let statusFilter = $state<'' | Status>('');
	let formOpen = $state(false);
	let voiding = $state<Expense | null>(null);
	let voidOpen = $state(false);
	let downloading = $state(false);
	let uploading = $state<string | null>(null);
	let seq = 0;

	const canManage = $derived(app.can('money.expenses.manage'));
	const canClaim = $derived(app.can('money.claims.submit') || canManage);
	const canApprove = $derived(app.can('money.expenses.approve'));
	const kinds = $derived<Kind[]>([...(canManage ? (['bill'] as Kind[]) : []), ...(canClaim ? (['claim'] as Kind[]) : [])]);
	const multi = $derived((app.session?.locations.length ?? 0) > 1 && !location);

	async function load(m: string, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await call(api.GET('/api/money/expenses/', { params: { query: { month: m, ...(loc ? { location: loc } : {}) } } }));
		if (mine !== seq) return;
		loading = false;
		if (res.data) {
			list = res.data;
			error = '';
		} else error = problem(res);
	}

	$effect(() => {
		const m = month;
		const loc = location;
		untrack(() => load(m, loc));
	});

	const reload = () => load(month, location);

	const totals = $derived.by(() => {
		let spent = 0;
		let gst = 0;
		let pending = 0;
		let pendingAmount = 0;
		for (const e of list) {
			if (e.status === 'approved') {
				spent += e.amount_paise;
				gst += e.gst_paise ?? 0;
			} else if (e.status === 'pending') {
				pending += 1;
				pendingAmount += e.amount_paise;
			}
		}
		return { spent, gst, pending, pendingAmount };
	});

	const shown = $derived(list.filter((e) => (!kindFilter || (e.kind ?? 'bill') === kindFilter) && (!statusFilter || e.status === statusFilter)));
	const days = $derived.by(() => {
		const out: { day: string; items: Expense[]; total: number }[] = [];
		for (const e of shown) {
			let group = out.find((g) => g.day === e.spent_on);
			if (!group) {
				group = { day: e.spent_on, items: [], total: 0 };
				out.push(group);
			}
			group.items.push(e);
			if (e.status === 'approved') group.total += e.amount_paise;
		}
		return out.sort((a, b) => (a.day < b.day ? 1 : -1));
	});

	const KINDS: ('' | Kind)[] = ['', 'bill', 'claim', 'petty'];
	const STATUSES: ('' | Status)[] = ['', 'pending', 'approved', 'rejected', 'void'];

	function saved(e: Expense, warning: string) {
		note = warning ? { kind: 'warning', text: warning } : { kind: 'success', text: t(e.status === 'pending' ? 'money.saved_pending' : 'money.saved') };
		if (e.spent_on.slice(0, 7) !== month) month = e.spent_on.slice(0, 7);
		else reload();
		onchange();
	}

	function askVoid(e: Expense) {
		voiding = e;
		voidOpen = true;
	}

	async function confirmVoid(reason: string): Promise<string> {
		if (!voiding) return '';
		const res = await call(api.POST('/api/money/expenses/{id}/void/', { params: { path: { id: voiding.id } }, body: { reason } }));
		if (!res.data) return problem(res);
		note = { kind: 'success', text: t('money.voided') };
		reload();
		onchange();
		return '';
	}

	async function attach(e: Expense, event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		uploading = e.id;
		const ready = await receiptPhoto(file);
		const res = await call(api.POST('/api/money/expenses/{id}/receipt/', { params: { path: { id: e.id } }, body: receiptForm(ready) }));
		uploading = null;
		if (!res.data) {
			note = { kind: 'danger', text: problem(res) };
			return;
		}
		const updated = res.data;
		list = list.map((x) => (x.id === updated.id ? updated : x));
		note = { kind: 'success', text: t('money.receipt_added') };
	}

	async function download() {
		downloading = true;
		note = null;
		const res = await call(api.GET('/api/money/expenses/export/', { params: { query: { month } }, parseAs: 'blob' }));
		downloading = false;
		if (!(res.data instanceof Blob)) {
			note = { kind: 'danger', text: problem(res) };
			return;
		}
		const url = URL.createObjectURL(res.data);
		const a = document.createElement('a');
		a.href = url;
		a.download = `expenses-${month}.csv`;
		document.body.appendChild(a);
		a.click();
		a.remove();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}

	const canVoid = (e: Expense) => canApprove && e.status !== 'void';
	const hasActions = (e: Expense) => canAttach(e) || canVoid(e);
	const canAttach = (e: Expense) => !e.receipt_url && e.status !== 'void' && e.status !== 'rejected' && (canManage || (e.kind === 'claim' && e.status === 'pending'));
</script>

{#snippet rowActions(e: Expense)}
	{#if canAttach(e)}
		<label class="-ml-2 inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-lg px-2 text-sm font-bold text-ink-2 hover:bg-surface focus-within:ring-4 focus-within:ring-accent/20 {uploading === e.id ? 'pointer-events-none opacity-60' : ''}">
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M15.62 3.38a2.75 2.75 0 0 0-3.89 0L5.27 9.84a4.25 4.25 0 0 0 6.01 6.01l4.24-4.24a.75.75 0 1 1 1.06 1.06l-4.24 4.24a5.75 5.75 0 0 1-8.13-8.13l6.46-6.46a4.25 4.25 0 0 1 6.01 6.01l-6.36 6.36a2.75 2.75 0 0 1-3.89-3.89l5.9-5.9a.75.75 0 1 1 1.06 1.06l-5.9 5.9a1.25 1.25 0 0 0 1.77 1.77l6.36-6.36a2.75 2.75 0 0 0 0-3.89Z" clip-rule="evenodd" /></svg>
			{uploading === e.id ? t('money.uploading') : t('money.add_receipt')}
			<input type="file" accept="image/*,application/pdf" class="sr-only" onchange={(ev) => attach(e, ev)} aria-label={`${t('money.add_receipt')}: ${categoryLabel(e.category_name, e.main)}`} />
		</label>
	{/if}
	{#if canVoid(e)}
		<button type="button" class="-mr-2 ml-auto min-h-10 rounded-lg px-2 text-sm font-semibold text-slate hover:bg-danger-100 hover:text-danger" onclick={() => askVoid(e)}>{t('money.void')}</button>
	{/if}
{/snippet}

<div class="mb-5 flex flex-wrap items-center justify-between gap-3">
	<MonthPicker bind:month />
	<div class="grid w-full gap-2 sm:flex sm:w-auto sm:flex-row-reverse">
		{#if kinds.length}<Button onclick={() => (formOpen = true)}>{t('money.add_expense')}</Button>{/if}
		{#if canManage}
			<!-- many bills at once: Vidhura reads each and files it as an expense or a stock purchase -->
			<Button variant="secondary" href="/app/bills?back={encodeURIComponent('/app/money?tab=expenses')}">
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M9.25 13.25a.75.75 0 0 0 1.5 0V5.66l2.47 2.47a.75.75 0 1 0 1.06-1.06l-3.75-3.75a.75.75 0 0 0-1.06 0L5.72 7.07a.75.75 0 0 0 1.06 1.06l2.47-2.47v7.59Z" /><path d="M3.5 12.75a.75.75 0 0 0-1.5 0v2.5A2.75 2.75 0 0 0 4.75 18h10.5A2.75 2.75 0 0 0 18 15.25v-2.5a.75.75 0 0 0-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5Z" /></svg>
				{t('bills.upload')}
			</Button>
		{/if}
		<Button variant="secondary" loading={downloading} onclick={download}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M10.75 2.75a.75.75 0 0 0-1.5 0v8.69L6.28 8.47a.75.75 0 0 0-1.06 1.06l4.25 4.25a.75.75 0 0 0 1.06 0l4.25-4.25a.75.75 0 1 0-1.06-1.06l-2.97 2.97V2.75Z" /><path d="M3.5 12.75a.75.75 0 0 0-1.5 0v2.5A2.75 2.75 0 0 0 4.75 18h10.5A2.75 2.75 0 0 0 18 15.25v-2.5a.75.75 0 0 0-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5Z" /></svg>
			{t('money.csv')}
		</Button>
	</div>
</div>

{#if note}<div class="mb-4"><Notice kind={note.kind}>{note.text}</Notice></div>{/if}
{#if error && list.length}<div class="mb-4"><LoadError message={error} onretry={reload} /></div>{/if}

<ul class="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-3">
	<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
		<p class="text-sm text-slate">{t('money.total.spent')}</p>
		<p class="mt-1 text-xl font-extrabold tabular [overflow-wrap:anywhere]">{loading && !list.length ? '…' : rupees(totals.spent)}</p>
	</li>
	<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
		<p class="text-sm text-slate">{t('money.total.gst')}</p>
		<p class="mt-1 text-xl font-extrabold tabular [overflow-wrap:anywhere]">{loading && !list.length ? '…' : rupees(totals.gst)}</p>
	</li>
	<li class="col-span-2 min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:col-span-1">
		<p class="text-sm text-slate">{t('money.total.pending')}</p>
		<p class="mt-1 text-xl font-extrabold tabular [overflow-wrap:anywhere] {totals.pending ? 'text-warning' : ''}">
			{loading && !list.length ? '…' : formatNumber(totals.pending)}
			{#if totals.pending}<span class="text-sm font-semibold text-slate">· {rupees(totals.pendingAmount)}</span>{/if}
		</p>
	</li>
</ul>

<div class="mb-4 flex flex-col gap-2">
	<div class="flex flex-wrap gap-1.5" role="group" aria-label={t('money.filter.kind')}>
		{#each KINDS as k (k)}
			<button type="button" aria-pressed={kindFilter === k} onclick={() => (kindFilter = k)} class="min-h-10 rounded-full px-3.5 text-sm font-bold ring-1 {kindFilter === k ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}">
				{k ? t(`money.filter.kind.${k}`) : t('money.filter.all_kinds')}
			</button>
		{/each}
	</div>
	<div class="flex flex-wrap gap-1.5" role="group" aria-label={t('money.filter.status')}>
		{#each STATUSES as s (s)}
			<button type="button" aria-pressed={statusFilter === s} onclick={() => (statusFilter = s)} class="min-h-10 rounded-full px-3.5 text-sm font-bold ring-1 {statusFilter === s ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}">
				{s ? t(`money.filter.status.${s}`) : t('money.filter.all_statuses')}
			</button>
		{/each}
	</div>
</div>

{#if loading && !list.length}
	<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
		{#each [0, 1, 2] as i (i)}<div class="h-20 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
{:else if error && !list.length}
	<LoadError message={error} onretry={reload} />
{:else if !list.length}
	<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{t('money.empty_month')}</p>
		{#if kinds.length}<Button onclick={() => (formOpen = true)}>{t('money.add_expense')}</Button>{/if}
	</div>
{:else if !shown.length}
	<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{t('money.empty_filter')}</p>
		<Button variant="secondary" onclick={() => ((kindFilter = ''), (statusFilter = ''))}>{t('money.show_all')}</Button>
	</div>
{:else}
	<div class="flex flex-col gap-4 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		{#each days as g (g.day)}
			<section aria-label={dayLabel(g.day, { weekday: 'long', day: 'numeric', month: 'long' })}>
				<div class="mb-1.5 flex items-baseline justify-between gap-3 px-1">
					<h2 class="eyebrow">{dayLabel(g.day)}</h2>
					{#if g.total}<span class="text-sm font-semibold text-slate tabular">{rupees(g.total)}</span>{/if}
				</div>
				<ul class="divide-y divide-rule rounded-2xl bg-paper ring-1 ring-rule">
					{#each g.items as e (e.id)}
						<ExpenseRow expense={e} showLocation={multi} showPerson={e.kind === 'claim' || e.status === 'pending'} actions={hasActions(e) ? rowActions : undefined} />
					{/each}
				</ul>
			</section>
		{/each}
	</div>
{/if}

<ExpenseForm bind:open={formOpen} {kinds} {location} onsaved={saved} />

<ReasonSheet
	bind:open={voidOpen}
	title={t('money.void_title')}
	summary={voiding ? `${categoryLabel(voiding.category_name, voiding.main)} · ${rupees(voiding.amount_paise)}${voiding.vendor ? ` · ${voiding.vendor}` : ''}` : ''}
	label={t('money.void_why')}
	hint={t('money.void_hint')}
	required
	confirm={t('money.void_confirm')}
	onconfirm={confirmVoid}
/>
