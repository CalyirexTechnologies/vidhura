<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import LoadError from './LoadError.svelte';
	import ExpenseRow from './ExpenseRow.svelte';
	import ReasonSheet from './ReasonSheet.svelte';
	import { call, categoryLabel, problem, type Expense } from './money.ts';

	// Claims and bills that need a yes or no, and approved claims still to be paid back.
	let { location, onchange }: { location: string; onchange: () => void } = $props();

	type Note = { kind: 'success' | 'danger'; text: string };

	let pending = $state<Expense[]>([]);
	let toPay = $state<Expense[]>([]);
	let loading = $state(true);
	let error = $state('');
	let note = $state<Note | null>(null);
	let acting = $state<string | null>(null);
	let rejecting = $state<Expense | null>(null);
	let rejectOpen = $state(false);
	let seq = 0;

	const multi = $derived((app.session?.locations.length ?? 0) > 1 && !location);

	async function load(loc: string) {
		const mine = ++seq;
		const where = loc ? { location: loc } : {};
		const [a, b] = await Promise.all([
			call(api.GET('/api/money/expenses/', { params: { query: { status: 'pending', ...where } } })),
			call(api.GET('/api/money/expenses/', { params: { query: { kind: 'claim', status: 'approved', ...where } } }))
		]);
		if (mine !== seq) return;
		loading = false;
		if (a.data) pending = [...a.data].sort((x, y) => (x.created_at < y.created_at ? -1 : 1));
		if (b.data) toPay = b.data.filter((e) => !e.paid_back_at);
		error = !a.data ? problem(a) : !b.data ? problem(b) : '';
	}

	$effect(() => {
		const loc = location;
		untrack(() => load(loc));
	});

	const summary = (e: Expense) => `${categoryLabel(e.category_name, e.main)} · ${rupees(e.amount_paise)}${e.created_by_name ? ` · ${e.created_by_name}` : ''}`;

	async function approve(e: Expense) {
		note = null;
		acting = e.id;
		const res = await call(api.POST('/api/money/expenses/{id}/decide/', { params: { path: { id: e.id } }, body: { approve: true, reason: '' } }));
		acting = null;
		note = res.data ? { kind: 'success', text: t('money.approved_note', { what: summary(e) }) } : { kind: 'danger', text: problem(res) };
		await load(location);
		onchange();
	}

	function askReject(e: Expense) {
		rejecting = e;
		rejectOpen = true;
	}

	async function confirmReject(reason: string): Promise<string> {
		const e = rejecting;
		if (!e) return '';
		const res = await call(api.POST('/api/money/expenses/{id}/decide/', { params: { path: { id: e.id } }, body: { approve: false, reason } }));
		if (!res.data) return problem(res);
		note = { kind: 'success', text: t('money.rejected_note', { what: summary(e) }) };
		await load(location);
		onchange();
		return '';
	}

	async function payBack(e: Expense) {
		note = null;
		acting = e.id;
		const res = await call(api.POST('/api/money/expenses/{id}/pay-back/', { params: { path: { id: e.id } } }));
		acting = null;
		note = res.data ? { kind: 'success', text: t('money.paid_back_note', { name: e.created_by_name || t('money.someone'), amount: rupees(e.amount_paise) }) } : { kind: 'danger', text: problem(res) };
		await load(location);
		onchange();
	}

	const owed = $derived(toPay.reduce((s, e) => s + e.amount_paise, 0));
</script>

{#snippet decideActions(e: Expense)}
	{#if e.mine && e.kind === 'claim'}
		<p class="text-slate mt-1.5 mb-1.5 text-sm sm:ml-auto">{t('money.own_claim')}</p>
	{:else}
		<div class="mt-1.5 mb-1.5 grid w-full grid-cols-2 gap-2 sm:ml-auto sm:w-auto">
			<Button variant="danger" disabled={acting === e.id} onclick={() => askReject(e)}>{t('money.reject')}</Button>
			<Button loading={acting === e.id} onclick={() => approve(e)}>{t('money.approve')}</Button>
		</div>
	{/if}
{/snippet}

{#snippet payActions(e: Expense)}
	<div class="mt-1.5 mb-1.5 w-full sm:ml-auto sm:w-auto">
		<Button class="w-full" loading={acting === e.id} onclick={() => payBack(e)}>{t('money.mark_paid_back')}</Button>
	</div>
{/snippet}

{#if note}<div class="mb-4"><Notice kind={note.kind}>{note.text}</Notice></div>{/if}
{#if error}<div class="mb-4"><LoadError message={error} onretry={() => load(location)} /></div>{/if}

{#if loading}
	<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
		{#each [0, 1] as i (i)}<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
{:else if !(error && !pending.length && !toPay.length)}
	<div class="flex flex-col gap-8">
		<section aria-labelledby="money-waiting">
			<h2 id="money-waiting" class="eyebrow mb-1">{t('money.approvals.waiting')} · {formatNumber(pending.length)}</h2>
			<p class="mb-3 text-sm text-slate">{t('money.approvals.waiting_intro')}</p>
			{#if !pending.length}
				<p class="rounded-2xl bg-paper p-6 text-center text-slate ring-1 ring-rule">{t('money.approvals.none')}</p>
			{:else}
				<ul class="divide-y divide-rule rounded-2xl bg-paper ring-1 ring-rule">
					{#each pending as e (e.id)}<ExpenseRow expense={e} showDate showPerson showLocation={multi} actions={decideActions} />{/each}
				</ul>
			{/if}
		</section>

		<section aria-labelledby="money-to-pay">
			<div class="mb-1 flex items-baseline justify-between gap-3">
				<h2 id="money-to-pay" class="eyebrow">{t('money.approvals.to_pay')} · {formatNumber(toPay.length)}</h2>
				{#if owed}<span class="text-sm font-bold tabular">{rupees(owed)}</span>{/if}
			</div>
			<p class="mb-3 text-sm text-slate">{t('money.approvals.to_pay_intro')}</p>
			{#if !toPay.length}
				<p class="rounded-2xl bg-paper p-6 text-center text-slate ring-1 ring-rule">{t('money.approvals.none_to_pay')}</p>
			{:else}
				<ul class="divide-y divide-rule rounded-2xl bg-paper ring-1 ring-rule">
					{#each toPay as e (e.id)}<ExpenseRow expense={e} showDate showPerson showLocation={multi} actions={payActions} />{/each}
				</ul>
			{/if}
		</section>
	</div>
{/if}

<ReasonSheet
	bind:open={rejectOpen}
	title={t('money.reject_title')}
	summary={rejecting ? summary(rejecting) : ''}
	label={t('money.reject_why')}
	hint={t('money.reject_hint')}
	confirm={t('money.reject')}
	onconfirm={confirmReject}
/>
