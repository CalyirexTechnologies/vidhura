<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, mmss, problem, shownStatus, type PackKey, type Purchase } from './credits.ts';

	// Paying for a pack: a UPI QR, a countdown, "Waiting for payment…" (asked every 3 s while the sheet is open), then
	// the new balance and invoice number. Closing only stops asking: the QR stays valid, so a late payment still lands.
	let {
		open = $bindable(false),
		sandbox = false,
		balance,
		onchange
	}: { open?: boolean; sandbox?: boolean; balance: string | null; onchange: () => void } = $props();

	let purchase = $state<Purchase | null>(null);
	let packKey = $state<PackKey | null>(null);
	let credits = $state(0);
	let starting = $state(false);
	let error = $state('');
	let simulating = $state(false);
	let cancelling = $state(false);
	let clock = $state(Date.now());
	let reported = ''; // the purchase whose payment was already passed on to the page

	/** Start a new purchase of a pack. */
	export async function buy(key: PackKey, amount: number) {
		packKey = key;
		credits = amount;
		purchase = null;
		error = '';
		open = true;
		starting = true;
		const res = await call(api.POST('/api/credits/buy/', { body: { pack: key } }));
		starting = false;
		if (!res.data) {
			error = problem(res);
			return;
		}
		clock = Date.now();
		purchase = res.data;
		onchange(); // the waiting purchase shows in the history, so it can be picked up again
	}

	/** Show a purchase that is still waiting (or check one again). */
	export function resume(p: Purchase) {
		packKey = p.pack as PackKey;
		credits = p.credits;
		error = '';
		clock = Date.now();
		purchase = p;
		open = true;
		check(p.id);
	}

	async function check(id: string) {
		if (document.hidden) return;
		const res = await call(api.GET('/api/credits/purchases/{id}/', { params: { path: { id } } }));
		if (res.data && purchase?.id === id) purchase = res.data;
	}

	async function act(action: 'cancel' | 'simulate') {
		const p = purchase;
		if (!p) return;
		error = '';
		if (action === 'simulate') simulating = true;
		else cancelling = true;
		const res = await call(api.POST('/api/credits/purchases/{id}/', { params: { path: { id: p.id }, query: { action } } }));
		simulating = false;
		cancelling = false;
		if (res.data && purchase?.id === p.id) purchase = res.data;
		else if (!res.data) error = problem(res);
		if (action === 'cancel') onchange();
	}

	// While it waits: ask every 3 seconds and count down. Stops when the sheet closes or the payment ends.
	$effect(() => {
		if (!open || purchase?.status !== 'pending') return;
		const id = purchase.id;
		const poll = setInterval(() => check(id), 3000);
		const tick = setInterval(() => (clock = Date.now()), 1000);
		return () => {
			clearInterval(poll);
			clearInterval(tick);
		};
	});

	// Paid: the credits are already added by the server; reload the balance and history once.
	$effect(() => {
		const p = purchase;
		if (p?.status !== 'paid' || reported === p.id) return;
		reported = p.id;
		onchange();
	});

	const secondsLeft = $derived(purchase?.expires_at ? Math.max(0, Math.ceil((Date.parse(purchase.expires_at) - clock) / 1000)) : null);
	const status = $derived(purchase ? shownStatus(purchase, clock) : null);
	const title = $derived(t('credits.pay.title', { n: formatNumber(purchase?.credits ?? credits) }));
</script>

<Sheet bind:open {title}>
	<div class="flex flex-col gap-4">
		{#if starting}
			<p class="flex items-center justify-center gap-2 py-16 font-semibold text-slate" role="status">
				<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
				{t('credits.pay.starting')}
			</p>
		{:else if purchase && status === 'paid'}
			<div class="flex flex-col items-center gap-2 rounded-2xl bg-success-100 px-5 py-7 text-center text-success ring-1 ring-success/30" role="status">
				<svg viewBox="0 0 20 20" class="size-14" fill="currentColor" aria-hidden="true"
					><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
				>
				<p class="text-2xl font-extrabold">{t('credits.pay.done_title', { n: formatNumber(purchase.credits) })}</p>
				{#if balance !== null}<p class="text-lg font-bold text-ink tabular">{t('credits.pay.new_balance', { n: formatNumber(balance, 1) })}</p>{/if}
				<p class="text-sm font-semibold text-ink-2 tabular">{rupees(purchase.amount_paise)}</p>
			</div>
			<dl class="divide-y divide-rule rounded-2xl bg-paper text-sm ring-1 ring-rule">
				{#if purchase.invoice_number}
					<div class="flex items-center justify-between gap-3 px-4 py-3">
						<dt class="text-slate">{t('credits.invoice_label')}</dt>
						<dd class="font-bold tabular">{purchase.invoice_number}</dd>
					</div>
				{/if}
				{#if purchase.bank_reference}
					<div class="flex items-center justify-between gap-3 px-4 py-3">
						<dt class="text-slate">{t('credits.upi_ref')}</dt>
						<dd class="font-semibold tabular">{purchase.bank_reference}</dd>
					</div>
				{/if}
			</dl>
			<p class="text-sm text-slate">
				{t('credits.pay.filed')}
				{#if app.can('money.expenses.view')}<a href="/app/money?tab=expenses" class="font-bold text-ink underline underline-offset-2">{t('credits.see_expenses')}</a>{/if}
			</p>
			<Button class="min-h-12 w-full text-base" onclick={() => (open = false)}>{t('credits.pay.done')}</Button>
		{:else if purchase && status === 'pending'}
			<div class="flex flex-col items-center gap-2 text-center">
				{#if purchase.qr}
					<img
						src={purchase.qr}
						alt={t('credits.pay.qr_alt', { amount: rupees(purchase.amount_paise) })}
						class="aspect-square w-full max-w-72 rounded-2xl bg-white p-2 ring-1 ring-rule"
					/>
				{/if}
				<p class="mt-1 text-4xl font-extrabold tabular">{rupees(purchase.amount_paise)}</p>
				<p class="text-sm text-slate tabular">{t('credits.pay.incl_gst', { gst: rupees(purchase.gst_paise) })}</p>
				<p class="font-semibold">{t('credits.pay.scan')}</p>
				{#if secondsLeft !== null}
					<p class="rounded-full bg-surface px-3 py-1 text-sm font-semibold text-ink-2 tabular">{t('credits.pay.expires', { time: mmss(secondsLeft) })}</p>
				{/if}
				<p class="flex items-center gap-2 text-sm font-semibold text-slate" aria-live="polite">
					<span class="size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
					{t('credits.pay.waiting')}
				</p>
			</div>
			{#if sandbox}
				<div class="flex flex-col items-center gap-2 rounded-2xl border border-dashed border-warning/50 bg-warning-100 p-4 text-center">
					<span class="rounded-full bg-paper px-2 py-0.5 text-xs font-bold tracking-wide text-warning uppercase ring-1 ring-warning/30">{t('credits.pay.test')}</span>
					<p class="text-sm text-warning">{t('credits.pay.test_hint')}</p>
					<Button variant="secondary" class="min-h-11" loading={simulating} onclick={() => act('simulate')}>{t('credits.pay.simulate')}</Button>
				</div>
			{/if}
			<div class="flex flex-col items-center gap-1">
				<Button variant="ghost" class="min-h-11" loading={cancelling} onclick={() => act('cancel')}>{t('credits.pay.cancel')}</Button>
				<p class="text-center text-xs text-slate">{t('credits.pay.close_hint')}</p>
			</div>
		{:else if purchase && status}
			<Notice kind="warning">{t(`credits.pay.ended.${status}`)}</Notice>
			{#if packKey}
				<Button class="min-h-12 w-full text-base" onclick={() => packKey && buy(packKey, credits)}>{t('credits.pay.again')}</Button>
			{/if}
		{/if}

		{#if error}
			<Notice kind="danger">{error}</Notice>
			{#if !purchase && packKey}
				<Button variant="secondary" class="min-h-11" onclick={() => packKey && buy(packKey, credits)}>{t('common.retry')}</Button>
			{/if}
		{/if}
	</div>
</Sheet>
