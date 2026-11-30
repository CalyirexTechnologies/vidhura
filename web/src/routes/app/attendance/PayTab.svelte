<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import PaySheet from './PaySheet.svelte';
	import { call, maths, monthLabel, problem, shiftMonth, thisMonth, type PayProfile, type PayRow, type Payroll } from './pay.ts';

	// The month's salaries from attendance: what each person has earned (with the maths in one line), paying the
	// unpaid ones into Expenses, and setting how each person is paid.
	const canPay = $derived(app.can('money.expenses.manage') && app.can('people.pay.view'));
	const canSet = $derived(app.can('people.members.manage'));

	let month = $state(thisMonth());
	let data = $state<Payroll | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(m: string) {
		const mine = ++seq;
		loading = true;
		const res = await call(api.GET('/api/people/payroll/', { params: { query: { month: m } } }));
		if (mine !== seq) return;
		loading = false;
		if (res.data) {
			data = res.data as unknown as Payroll;
			error = '';
		} else error = problem(res);
	}

	$effect(() => {
		const m = month;
		untrack(() => {
			paidNote = null;
			load(m);
		});
	});

	// ---- who is paid how (for the edit sheet and the people with no pay set) ----
	type Person = { id: string; name: string; role: string };
	let profiles = $state<PayProfile[]>([]);
	let team = $state<Person[]>([]);

	async function loadSetup() {
		if (!canSet) return;
		const [p, m] = await Promise.all([call(api.GET('/api/people/pay/')), call(api.GET('/api/members/'))]);
		if (p.data) profiles = p.data as PayProfile[];
		if (m.data) {
			team = m.data
				.filter((x) => (x.status ?? 'active') === 'active')
				.map((x) => ({ id: x.id, name: String(x.user.name ?? '') || (x.title ?? ''), role: String(x.role.name ?? '') }));
		}
	}

	$effect(() => {
		if (canSet) untrack(loadSetup);
	});

	const unset = $derived(team.filter((p) => !profiles.some((x) => x.membership === p.id)));

	let sheetOpen = $state(false);
	let editing = $state<{ id: string; name: string } | null>(null);
	const editingProfile = $derived(editing ? (profiles.find((p) => p.membership === editing!.id) ?? null) : null);

	function edit(id: string, name: string) {
		editing = { id, name };
		sheetOpen = true;
	}

	function afterSave() {
		loadSetup();
		load(month);
	}

	// ---- paying ----
	let confirming = $state<PayRow[] | null>(null);
	let confirmOpen = $state(false);
	let paying = $state(false);
	let payError = $state('');
	let paidNote = $state<{ n: number; total: number } | null>(null);

	const unpaid = $derived((data?.people ?? []).filter((r) => !r.paid && r.earned_paise > 0));
	const confirmTotal = $derived((confirming ?? []).reduce((s, r) => s + r.earned_paise, 0));

	function ask(rows: PayRow[]) {
		confirming = rows;
		payError = '';
		confirmOpen = true;
	}

	async function pay() {
		if (!confirming?.length) return;
		paying = true;
		payError = '';
		const res = await call(api.POST('/api/people/payroll/', { body: { month, members: confirming.map((r) => r.membership_id) } }));
		paying = false;
		if (res.data) {
			const body = res.data as unknown as { paid: PayRow[]; total_paise: number };
			paidNote = { n: body.paid.length, total: body.total_paise };
			confirmOpen = false;
			load(month);
		} else payError = problem(res);
	}

	const current = $derived(month === thisMonth());
</script>

<div class="mb-5 flex flex-wrap items-center justify-between gap-3">
	<div class="flex flex-wrap items-center gap-2" role="group" aria-label={t('att.pay.month')}>
		<div class="flex items-center gap-1">
			<button type="button" class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface" aria-label={t('att.pay.prev_month')} onclick={() => (month = shiftMonth(month, -1))}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.27-5.27a.75.75 0 0 1 0-1.06l5.27-5.27a.75.75 0 0 1 1.06 0Z" /></svg>
			</button>
			<p class="min-w-36 px-2 text-center font-bold" aria-live="polite">{monthLabel(month)}</p>
			<button type="button" class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface disabled:opacity-40" aria-label={t('att.pay.next_month')} disabled={current} onclick={() => (month = shiftMonth(month, 1))}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M7.2 15.8a.75.75 0 0 1 0-1.06L11.94 10 7.2 5.26a.75.75 0 1 1 1.06-1.06l5.27 5.27a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 0 1-1.06 0Z" /></svg>
			</button>
		</div>
		{#if !current}
			<button type="button" class="min-h-10 rounded-lg px-2 text-sm font-bold text-accent-txt hover:bg-accent-100" onclick={() => (month = thisMonth())}>{t('att.pay.this_month')}</button>
		{/if}
	</div>
	{#if canPay && unpaid.length}
		<Button onclick={() => ask(unpaid)}>{t('att.pay.pay_all', { amount: rupees(data?.unpaid_paise ?? 0) })}</Button>
	{/if}
</div>

{#if paidNote}
	<div class="mb-4">
		<Notice kind="success">
			{paidNote.n === 1 ? t('att.pay.paid_one', { amount: rupees(paidNote.total) }) : t('att.pay.paid_n', { amount: rupees(paidNote.total), n: formatNumber(paidNote.n) })}
			{#if app.can('money.expenses.view')}<a href="/app/money?tab=expenses" class="ml-1 font-bold underline underline-offset-2">{t('att.pay.see_expenses')}</a>{/if}
		</Notice>
	</div>
{/if}

{#if loading && !data}
	<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
		<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
		<div class="h-32 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
	</div>
{:else if error && !data}
	<Notice kind="danger">
		{error}
		<button type="button" class="ml-1 min-h-8 font-bold underline underline-offset-2" onclick={() => load(month)}>{t('common.retry')}</button>
	</Notice>
{:else if data}
	{#if error}<div class="mb-3"><Notice kind="warning">{error}</Notice></div>{/if}
	<div class="flex flex-col gap-5 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<div class="grid grid-cols-2 gap-3">
			<div class="flex min-h-24 flex-col justify-between gap-1 rounded-2xl bg-paper p-4 ring-1 ring-rule">
				<span class="text-sm font-semibold text-slate">{t('att.pay.total', { month: monthLabel(month, { month: 'long' }) })}</span>
				<span class="text-2xl font-extrabold tabular">{rupees(data.total_paise)}</span>
				<span class="text-xs text-slate">{data.people.length === 1 ? t('att.pay.people_one') : t('att.pay.people_n', { n: formatNumber(data.people.length) })}</span>
			</div>
			<div class="flex min-h-24 flex-col justify-between gap-1 rounded-2xl bg-paper p-4 ring-1 {data.unpaid_paise ? 'ring-warning/40' : 'ring-rule'}">
				<span class="text-sm font-semibold text-slate">{t('att.pay.unpaid')}</span>
				<span class="text-2xl font-extrabold tabular">{rupees(data.unpaid_paise)}</span>
				<span class="text-xs text-slate">{data.unpaid_paise ? t('att.pay.unpaid_hint') : t('att.pay.all_paid')}</span>
			</div>
		</div>

		{#if current}<p class="text-sm text-slate">{t('att.pay.so_far')}</p>{/if}

		{#if !data.people.length}
			<p class="rounded-2xl bg-paper p-6 text-slate ring-1 ring-rule">{canSet ? t('att.pay.none_set') : t('att.pay.none')}</p>
		{:else}
			<ul class="grid gap-2 xl:grid-cols-2">
				{#each data.people as r (r.membership_id)}
					<li class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule">
						<div class="flex items-start justify-between gap-3">
							<div class="min-w-0">
								<p class="truncate font-bold">{r.name}</p>
								<p class="truncate text-sm text-slate">{r.role} · {t(`att.pay.basis.${r.basis}`)}</p>
							</div>
							<div class="shrink-0 text-right">
								<p class="text-xl font-extrabold tabular">{rupees(r.earned_paise)}</p>
								{#if r.paid}
									<span class="inline-flex items-center gap-1 rounded-full bg-success-100 px-2.5 py-0.5 text-xs font-bold text-success">
										<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg>
										{t('att.pay.paid')}
									</span>
								{:else}
									<span class="inline-flex rounded-full bg-warning-100 px-2.5 py-0.5 text-xs font-bold text-warning">{t('att.pay.not_paid')}</span>
								{/if}
							</div>
						</div>
						<p class="text-sm text-ink-2 tabular">{maths(r)}</p>
						{#if r.late_days}<p class="-mt-2 text-xs font-semibold text-warning">{r.late_days === 1 ? t('att.pay.late_one') : t('att.pay.late_n', { n: formatNumber(r.late_days) })}</p>{/if}
						{#if (canPay && !r.paid && r.earned_paise > 0) || canSet || (r.paid && app.can('money.expenses.view'))}
							<div class="flex flex-wrap gap-2">
								{#if canPay && !r.paid && r.earned_paise > 0}
									<Button variant="secondary" onclick={() => ask([r])}>{t('att.pay.pay_one', { amount: rupees(r.earned_paise) })}</Button>
								{/if}
								{#if canSet}<Button variant="ghost" onclick={() => edit(r.membership_id, r.name)}>{t('att.pay.edit')}</Button>{/if}
								{#if r.paid && app.can('money.expenses.view')}
									<a href="/app/money?tab=expenses" class="inline-flex min-h-10 items-center px-2 text-sm font-bold text-accent-txt underline-offset-2 hover:underline">{t('att.pay.in_expenses')}</a>
								{/if}
							</div>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}

		{#if canSet && unset.length}
			<section aria-labelledby="pay-unset">
				<h2 id="pay-unset" class="mb-1 text-lg font-extrabold">{t('att.pay.unset_title')}</h2>
				<p class="mb-3 text-sm text-slate">{t('att.pay.unset_intro')}</p>
				<ul class="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
					{#each unset as p (p.id)}
						<li class="flex items-center justify-between gap-3 rounded-2xl bg-paper px-4 py-3 ring-1 ring-rule">
							<span class="min-w-0">
								<span class="block truncate font-semibold">{p.name}</span>
								<span class="block truncate text-sm text-slate">{p.role}</span>
							</span>
							<Button variant="secondary" onclick={() => edit(p.id, p.name)}>{t('att.pay.set')}</Button>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	</div>
{/if}

<PaySheet bind:open={sheetOpen} person={editing} profile={editingProfile} onsaved={afterSave} />

<Sheet bind:open={confirmOpen} title={t('att.pay.confirm_title')}>
	<div class="flex flex-col gap-4">
		<p class="text-lg font-bold">
			{(confirming?.length ?? 0) === 1
				? t('att.pay.confirm_one', { amount: rupees(confirmTotal), name: confirming?.[0]?.name ?? '' })
				: t('att.pay.confirm_n', { amount: rupees(confirmTotal), n: formatNumber(confirming?.length ?? 0) })}
		</p>
		<p class="text-sm text-slate">{t('att.pay.confirm_hint', { month: monthLabel(month) })}</p>
		{#if confirming && confirming.length > 1}
			<ul class="flex flex-col divide-y divide-rule text-sm">
				{#each confirming as r (r.membership_id)}
					<li class="flex justify-between gap-3 py-2"><span class="min-w-0 truncate">{r.name}</span><span class="shrink-0 font-semibold tabular">{rupees(r.earned_paise)}</span></li>
				{/each}
			</ul>
		{/if}
		{#if payError}<Notice kind="danger">{payError}</Notice>{/if}
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (confirmOpen = false)}>{t('common.cancel')}</Button>
			<Button loading={paying} onclick={pay}>{t('att.pay.confirm_yes')}</Button>
		</div>
	</div>
</Sheet>
