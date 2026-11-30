<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { page } from '$app/state';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { attempts, newKey, sendOnce } from '#lib/api/idempotency.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatDateTime, formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { modeLabel, modesFor, ORDER_MODES } from '#lib/receipt/modes.ts';
	import { asReceipt, type Receipt as ReceiptData } from '#lib/receipt/types.ts';
	import SendBill from '#lib/sales/SendBill.svelte';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Receipt from '#lib/ui/Receipt.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	type Order = components['schemas']['OrderOut'];
	type Refund = components['schemas']['RefundOut'];
	type Method = components['schemas']['PaymentMethodEnum'];
	type Filter = '' | 'paid' | 'open' | 'void';
	type Message = { kind: 'success' | 'info' | 'danger'; text: string };
	type Result = { error?: unknown; response: Response } | null;
	type Line = Order['lines'][number];
	type RefundBody = components['schemas']['RefundInRequest'];
	/** Taken off a bill after the kitchen had it. */
	type Cut = { name: string; qty: number; reason: string; by_name?: string; at?: string };

	const METHODS: Method[] = ['cash', 'upi', 'card', 'udhaar', 'other'];
	const FILTERS: Filter[] = ['', 'paid', 'open', 'void'];
	const REFUND_BY = ['amount', 'lines'] as const;
	// Wide screens get table columns; narrower screens get two-line cards from the same markup.
	const COLS = 'xl:grid-cols-[14rem_4.5rem_minmax(0,1fr)_minmax(0,9rem)_7rem_9rem]';

	const isoDay = (d: Date) =>
		`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
	const today = () => isoDay(new Date());
	function shiftDay(day: string, by: number): string {
		const d = new Date(`${day}T12:00:00`);
		d.setDate(d.getDate() + by);
		return isoDay(d);
	}

	const canView = $derived(app.can('sales.orders.view') || app.can('sales.orders.view_own'));
	const canApprove = $derived(app.can('sales.refund.approve'));
	const canRefund = $derived(canApprove || app.can('sales.refund.request'));
	const canSell = $derived(app.can('sales.checkout.use'));
	const locations = $derived(app.session?.locations ?? []);

	let day = $state(today());
	let filter = $state<Filter>('');
	// Order type (counter, takeaway…). The list endpoint has no type filter, so this filters the day's bills on screen.
	let typeFilter = $state('');
	let location = $state('');
	let orders = $state<Order[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let loadError = $state('');
	let pageNotice = $state<Message | null>(null);

	let pending = $state<Refund[]>([]);
	let deciding = $state('');

	// Bill detail sheet
	let open = $state(false);
	let current = $state<Order | null>(null);
	let receipt = $state<ReceiptData | null>(null);
	let receiptError = $state('');
	let mode = $state<'view' | 'refund' | 'cancel'>('view');
	let form = $state({ amount: '', method: 'cash' as Method, reason: '' });
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let sheetNotice = $state<Message | null>(null);
	let busy = $state(false);
	// One key per refund attempt (a retry after a dropped connection reuses it), one per refund being approved.
	const refundKeys = attempts();
	const approveKeys = new Map<string, string>();
	// Refund by item: how many of each line, and whether they go back in stock (products yes, services no, by default).
	let refundBy = $state<'amount' | 'lines'>('amount');
	let lineQty = $state<Record<string, number>>({});
	let restockChoice = $state<boolean | null>(null);
	// A cashier may cancel their own paid bill for this many minutes (billing setting; the server has the final say).
	let selfVoidMinutes = $state(5);

	const isToday = $derived(day === today());
	const dayLabel = $derived.by(() => {
		if (day === today()) return t('orders.today');
		if (day === shiftDay(today(), -1)) return t('orders.yesterday');
		return new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short' }).format(
			new Date(`${day}T12:00:00`)
		);
	});
	const ofType = $derived(typeFilter ? orders.filter((o) => (o.mode ?? 'counter') === typeFilter) : orders);
	const shown = $derived(filter ? ofType.filter((o) => o.status === filter) : ofType);
	/** The business's own order types, plus any type found on the day's bills. */
	const typeOptions = $derived.by(() => {
		const seen = new Set<string>([...modesFor(app.template), ...orders.map((o) => o.mode ?? 'counter')]);
		if (typeFilter) seen.add(typeFilter);
		return ORDER_MODES.filter((m) => seen.has(m));
	});
	const paidOrders = $derived(orders.filter((o) => o.status === 'paid'));
	const sales = $derived(paidOrders.reduce((sum, o) => sum + (o.total_paise ?? 0) - (o.refunded_paise ?? 0), 0));
	const refunded = $derived(paidOrders.reduce((sum, o) => sum + (o.refunded_paise ?? 0), 0));
	const heldCount = $derived(orders.filter((o) => o.status === 'open').length);
	const sheetTitle = $derived(
		current ? (current.bill_number ? t('orders.bill', { number: current.bill_number }) : t('orders.held_bill')) : ''
	);

	const count = (f: Filter) => (f ? ofType.filter((o) => o.status === f).length : ofType.length);
	const time = (iso: string | null | undefined) =>
		iso ? new Intl.DateTimeFormat(i18n.locale, { timeStyle: 'short' }).format(new Date(iso)) : '';
	const methods = (o: Order) => [...new Set(o.payments.map((p) => p.method))].map((m) => t(`pay.${m}`)).join(' + ');
	const customer = (o: Order) =>
		`${o.customer_name || t('orders.walk_in')}${o.resource_name ? ` · ${o.resource_name}` : ''}${o.mode && o.mode !== 'counter' ? ` · ${modeLabel(o.mode)}` : ''}`;
	const billLabel = (o: Order) => o.bill_number || (o.status === 'open' ? t('orders.held') : '—');
	const pendingPaise = (o: Order) =>
		o.refunds.filter((r) => r.status === 'requested').reduce((sum, r) => sum + r.amount_paise, 0);
	const leftToRefund = (o: Order) =>
		Math.max(0, (o.total_paise ?? 0) - (o.refunded_paise ?? 0) - pendingPaise(o));
	/** Within the self-cancel window after payment, with no refund on it. Whose bill it is, the server checks. */
	const freshPaid = (o: Order) =>
		o.status === 'paid' &&
		selfVoidMinutes > 0 &&
		!!o.paid_at &&
		Date.now() - Date.parse(o.paid_at) <= selfVoidMinutes * 60_000 &&
		!o.refunds.some((r) => r.status !== 'rejected');
	const canCancel = (o: Order) => o.status !== 'void' && (canApprove || o.status === 'open' || (canSell && freshPaid(o)));

	/** How much of each line has already gone back (refunds not turned down). */
	function refundedQty(o: Order): Record<string, number> {
		const out: Record<string, number> = {};
		for (const r of o.refunds) {
			if (r.status === 'rejected') continue;
			for (const l of (Array.isArray(r.lines) ? r.lines : []) as { line_id: string; qty: number | string }[]) {
				out[l.line_id] = (out[l.line_id] ?? 0) + Number(l.qty);
			}
		}
		return out;
	}
	const lineLeft = (o: Order, l: Line) => Math.max(0, Number(l.qty ?? 1) - (refundedQty(o)[l.id] ?? 0));
	const refundable = (o: Order) => o.lines.filter((l) => lineLeft(o, l) > 0);
	const picked = $derived(current ? refundable(current).filter((l) => (lineQty[l.id] ?? 0) > 0) : []);
	const restock = $derived(restockChoice ?? (picked.length ? picked : (current?.lines ?? [])).some((l) => (l.kind || 'product') !== 'service'));
	/** A guide only: the server works out the exact amount for the lines. */
	const linesAmount = $derived(
		picked.reduce((sum, l) => sum + Math.round(((l.total_paise ?? 0) / Math.max(Number(l.qty ?? 1), 0.001)) * (lineQty[l.id] ?? 0)), 0)
	);
	const cutsOf = (o: Order): Cut[] => (Array.isArray(o.cancellations) ? (o.cancellations as Cut[]) : []);
	const refundLines = (r: Refund) => ((Array.isArray(r.lines) ? r.lines : []) as { name: string; qty: number | string }[]).map((l) => `${formatNumber(Number(l.qty), 3)} × ${l.name}`).join(', ');

	/** Typed rupees -> paise. null when empty, NaN when it is not an amount. */
	function parseMoney(text: string): number | null {
		const clean = text.replace(/[₹,\s]/g, '');
		if (!clean) return null;
		return /^\d+(\.\d{1,2})?$/.test(clean) ? Math.round(Number(clean) * 100) : NaN;
	}

	// ---- loading -----------------------------------------------------------------------------------------------

	const query = () => ({ date: day, location: location || undefined });

	let ticket = 0;
	async function load(params = query(), quiet = false) {
		if (!canView) return;
		const mine = ++ticket;
		if (!quiet) refreshing = true;
		// The whole day comes back; the status chips filter on screen so the day strip stays whole.
		const res = await api.GET('/api/orders/', { params: { query: params } }).catch(() => null);
		if (mine !== ticket) return;
		loading = false;
		refreshing = false;
		if (!res?.data) {
			if (!quiet) loadError = t('common.error');
			return;
		}
		loadError = '';
		orders = res.data;
	}

	async function loadPending() {
		if (!canApprove) return;
		// The server reads ?status= but the generated schema does not list it yet, hence the cast.
		const res = await api
			.GET('/api/refunds/', { params: { query: { status: 'requested' } as never } })
			.catch(() => null);
		if (res?.data) pending = res.data.filter((r) => r.status === 'requested');
	}

	$effect(() => {
		const params = query();
		untrack(() => load(params));
	});

	$effect(() => {
		if (!pageNotice || pageNotice.kind === 'danger') return;
		const timer = setTimeout(() => (pageNotice = null), 6000);
		return () => clearTimeout(timer);
	});

	async function loadSettings() {
		const res = await api.GET('/api/sales/settings/').catch(() => null);
		if (typeof res?.data?.self_void_minutes === 'number') selfVoidMinutes = res.data.self_void_minutes;
	}

	onMount(() => {
		loadPending();
		if (canSell) loadSettings();
		// Other screens can link straight to a bill: /app/orders?order=<id>
		const id = page.url.searchParams.get('order');
		if (id) openById(id);
		// Today's list keeps itself fresh while it is open.
		const timer = setInterval(() => {
			if (day === today() && !busy) {
				load(query(), true);
				loadPending();
			}
		}, 60_000);
		return () => clearInterval(timer);
	});

	// ---- bill detail -------------------------------------------------------------------------------------------

	function openOrder(order: Order) {
		current = order;
		receipt = null;
		receiptError = '';
		mode = 'view';
		fields = {};
		formError = '';
		sheetNotice = null;
		open = true;
		loadReceipt(order.id);
	}

	async function loadReceipt(id: string) {
		const res = await api.GET('/api/orders/{id}/receipt/', { params: { path: { id } } }).catch(() => null);
		if (current?.id !== id) return;
		if (res?.data) {
			receipt = asReceipt(res.data.receipt);
			receiptError = '';
		} else {
			receiptError = t('orders.receipt_failed');
		}
	}

	async function openById(id: string) {
		const res = await api.GET('/api/orders/{id}/', { params: { path: { id } } }).catch(() => null);
		if (res?.data) openOrder(res.data);
		else pageNotice = { kind: 'danger', text: t('orders.not_found') };
	}

	/** After a change: the bill, its receipt, the day list and the approvals panel all move together. */
	async function refreshAfterChange(id: string) {
		const [res] = await Promise.all([
			api.GET('/api/orders/{id}/', { params: { path: { id } } }).catch(() => null),
			loadReceipt(id),
			load(query(), true),
			loadPending()
		]);
		if (res?.data && current?.id === id) current = res.data;
	}

	function refusal(res: Result): string {
		if (res?.response.status === 403) {
			fields = {};
			// The server says why (for example: past the minutes a cashier may cancel their own bill).
			return readError(res.error).message || t('orders.ask_manager');
		}
		const parsed = readError(res?.error);
		fields = parsed.fields;
		return parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
	}

	function startRefund() {
		if (!current) return;
		form = { amount: String(leftToRefund(current) / 100), method: current.payments[0]?.method ?? 'cash', reason: '' };
		refundBy = 'amount';
		lineQty = {};
		restockChoice = null;
		fields = {};
		formError = '';
		sheetNotice = null;
		mode = 'refund';
	}

	function startCancel() {
		form.reason = '';
		fields = {};
		formError = '';
		sheetNotice = null;
		mode = 'cancel';
	}

	async function submitRefund(event: SubmitEvent) {
		event.preventDefault();
		if (!current) return;
		const order = current;
		const left = leftToRefund(order);
		const byLines = refundBy === 'lines';
		const amount = parseMoney(form.amount);
		formError = '';
		if (byLines && !picked.length) {
			fields = { lines: t('orders.refund_pick_lines') };
			return;
		}
		if (!byLines && (amount === null || Number.isNaN(amount) || amount <= 0 || amount > left)) {
			fields = { amount_paise: t('orders.refund_bad_amount', { amount: rupees(left) }) };
			return;
		}
		if (!form.reason.trim()) {
			fields = { reason: t('orders.reason_needed') };
			return;
		}
		fields = {};
		busy = true;
		const body: RefundBody = byLines
			? { lines: picked.map((l) => ({ line: l.id, qty: String(lineQty[l.id]) })), restock, method: form.method, reason: form.reason.trim() }
			: { amount_paise: amount ?? 0, method: form.method, reason: form.reason.trim(), restock: false };
		const key = refundKeys.keyFor({ order: order.id, ...body });
		const res = await sendOnce(key, (headers) => api.POST('/api/orders/{id}/refund/', { params: { path: { id: order.id } }, body, headers })).catch(() => null);
		busy = false;
		if (!res?.data) {
			formError = res ? refusal(res) : t('orders.offline');
			return;
		}
		refundKeys.done();
		sheetNotice =
			res.data.status === 'approved'
				? { kind: 'success', text: t('orders.refund_done', { number: res.data.credit_note_number ?? '' }) }
				: { kind: 'info', text: t('orders.refund_requested') };
		mode = 'view';
		await refreshAfterChange(order.id);
	}

	async function submitCancel(event: SubmitEvent) {
		event.preventDefault();
		if (!current) return;
		const order = current;
		formError = '';
		if (!form.reason.trim()) {
			fields = { reason: t('orders.reason_needed') };
			return;
		}
		fields = {};
		busy = true;
		const res = await api
			.POST('/api/orders/{id}/void/', { params: { path: { id: order.id } }, body: { reason: form.reason.trim() } })
			.catch(() => null);
		busy = false;
		if (!res?.data) {
			formError = refusal(res);
			return;
		}
		current = res.data;
		sheetNotice = { kind: 'success', text: t('orders.cancel_done') };
		mode = 'view';
		await refreshAfterChange(order.id);
	}

	// ---- refunds to approve ------------------------------------------------------------------------------------

	async function decide(refund: Refund, approve: boolean) {
		deciding = refund.id;
		pageNotice = null;
		const opts = { params: { path: { id: refund.id } } };
		let key = approveKeys.get(refund.id);
		if (approve && !key) {
			key = newKey();
			approveKeys.set(refund.id, key);
		}
		const res = approve
			? await sendOnce(key!, (headers) => api.POST('/api/refunds/{id}/approve/', { ...opts, headers })).catch(() => null)
			: await api.POST('/api/refunds/{id}/reject/', opts).catch(() => null);
		deciding = '';
		const status = res?.response.status;
		if (!res?.data) {
			pageNotice = {
				kind: 'danger',
				text: !res ? t('orders.offline') : status === 403 ? t('orders.ask_manager') : readError(res.error).message || t('common.error')
			};
		} else {
			approveKeys.delete(refund.id);
			pageNotice = approve
				? { kind: 'success', text: t('orders.approved', { number: res.data.credit_note_number ?? '' }) }
				: { kind: 'info', text: t('orders.rejected') };
		}
		if (open && current?.id === refund.order) await refreshAfterChange(refund.order);
		else await Promise.all([loadPending(), load(query(), true)]);
	}
</script>

{#snippet badges(o: Order)}
	{#if o.status === 'void'}
		<span class="rounded-full bg-danger-100 px-2 py-0.5 text-xs font-bold whitespace-nowrap text-danger">{t('orders.status.void')}</span>
	{:else if o.status === 'open'}
		<span class="rounded-full bg-info-100 px-2 py-0.5 text-xs font-bold whitespace-nowrap text-info">{t('orders.status.open')}</span>
	{:else if (o.total_paise ?? 0) > 0 && (o.refunded_paise ?? 0) >= (o.total_paise ?? 0)}
		<span class="rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold whitespace-nowrap text-warning">{t('orders.fully_refunded')}</span>
	{:else if o.refunded_paise}
		<span class="rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold whitespace-nowrap text-warning tabular">
			{t('orders.refunded_amount', { amount: rupees(o.refunded_paise) })}
		</span>
	{:else}
		<span class="rounded-full bg-success-100 px-2 py-0.5 text-xs font-bold whitespace-nowrap text-success">{t('orders.status.paid')}</span>
	{/if}
	{#if pendingPaise(o)}
		<span class="rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold whitespace-nowrap text-warning">{t('orders.refund_waiting')}</span>
	{/if}
{/snippet}

{#snippet chevron(direction: 'left' | 'right')}
	<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true">
		{#if direction === 'left'}
			<path fill-rule="evenodd" d="M12.8 4.7a.75.75 0 0 1 0 1.06L8.56 10l4.24 4.24a.75.75 0 1 1-1.06 1.06l-4.77-4.77a.75.75 0 0 1 0-1.06l4.77-4.77a.75.75 0 0 1 1.06 0Z" clip-rule="evenodd" />
		{:else}
			<path fill-rule="evenodd" d="M7.2 4.7a.75.75 0 0 1 1.06 0l4.77 4.77a.75.75 0 0 1 0 1.06l-4.77 4.77a.75.75 0 1 1-1.06-1.06L11.44 10 7.2 5.76a.75.75 0 0 1 0-1.06Z" clip-rule="evenodd" />
		{/if}
	</svg>
{/snippet}

<PageHeader eyebrow={app.session?.tenant.name} title={t('nav.orders')} intro={t('orders.intro')} />

{#if !canView}
	<Notice kind="warning">{t('orders.no_access')}</Notice>
{:else}
	{#if pageNotice}<div class="mb-4"><Notice kind={pageNotice.kind}>{pageNotice.text}</Notice></div>{/if}

	<div class="mb-4 flex flex-wrap items-center gap-2">
		<div class="flex items-center gap-1">
			<button
				type="button"
				class="grid size-10 place-items-center rounded-lg bg-paper text-ink-2 ring-1 ring-rule-2 transition hover:bg-surface"
				aria-label={t('orders.prev_day')}
				onclick={() => (day = shiftDay(day, -1))}
			>
				{@render chevron('left')}
			</button>
			<input
				type="date"
				class="input w-auto tabular"
				aria-label={t('orders.date')}
				max={today()}
				value={day}
				onchange={(e) => (day = (e.currentTarget as HTMLInputElement).value || today())}
			/>
			<button
				type="button"
				class="grid size-10 place-items-center rounded-lg bg-paper text-ink-2 ring-1 ring-rule-2 transition hover:bg-surface disabled:cursor-not-allowed disabled:opacity-40"
				aria-label={t('orders.next_day')}
				disabled={day >= today()}
				onclick={() => (day = shiftDay(day, 1))}
			>
				{@render chevron('right')}
			</button>
		</div>
		{#if !isToday}<Button variant="ghost" onclick={() => (day = today())}>{t('orders.today')}</Button>{/if}
		{#if locations.length > 1}
			<select class="input w-auto max-w-full" aria-label={t('orders.location')} bind:value={location}>
				<option value="">{t('common.all_locations')}</option>
				{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
			</select>
		{/if}
		{#if typeOptions.length > 1}
			<select class="input w-auto max-w-full {typeFilter ? 'font-bold ring-ink' : ''}" aria-label={t('orders.type')} bind:value={typeFilter}>
				<option value="">{t('orders.type_all')}</option>
				{#each typeOptions as m (m)}<option value={m}>{modeLabel(m)}</option>{/each}
			</select>
		{/if}
	</div>

	<section class="mb-5 grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-3" aria-label={dayLabel}>
		<div class="col-span-2 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:col-span-1">
			<p class="eyebrow">{t('orders.strip.sales')} · {dayLabel}</p>
			<p class="mt-1 text-2xl font-extrabold tabular">{rupees(sales)}</p>
			{#if refunded}<p class="text-sm text-slate tabular">{t('orders.strip.after_refunds', { amount: rupees(refunded) })}</p>{/if}
		</div>
		<div class="rounded-2xl bg-paper p-4 ring-1 ring-rule">
			<p class="eyebrow">{t('orders.strip.paid')}</p>
			<p class="mt-1 text-2xl font-extrabold tabular">{formatNumber(paidOrders.length)}</p>
		</div>
		<div class="rounded-2xl bg-paper p-4 ring-1 ring-rule">
			<p class="eyebrow">{t('orders.strip.held')}</p>
			<p class="mt-1 text-2xl font-extrabold tabular {heldCount ? 'text-info' : ''}">{formatNumber(heldCount)}</p>
		</div>
	</section>

	{#if canApprove && pending.length}
		<section class="mb-6 rounded-2xl bg-warning-100 p-4 ring-1 ring-warning/30" aria-labelledby="approve-title">
			<h2 id="approve-title" class="font-extrabold text-ink">{t('orders.approve_title')} · {pending.length}</h2>
			<p class="text-sm text-ink-2">{t('orders.approve_intro')}</p>
			<ul class="mt-3 flex flex-col gap-2">
				{#each pending as r (r.id)}
					<li class="flex flex-wrap items-center gap-3 rounded-xl bg-paper p-3 ring-1 ring-rule">
						<div class="min-w-0 flex-1 basis-56">
							<p class="flex items-baseline justify-between gap-3">
								<button
									type="button"
									class="truncate font-bold tabular underline decoration-rule-2 underline-offset-4 hover:decoration-ink"
									aria-label={t('orders.open_bill', { number: r.bill_number })}
									onclick={() => openById(r.order)}
								>
									{r.bill_number}
								</button>
								<span class="font-extrabold tabular">{rupees(r.amount_paise)}</span>
							</p>
							<p class="text-sm text-slate">
								{t(`pay.${r.method}`)} · {formatDateTime(r.created_at)}{r.reason ? ` · ${r.reason}` : ''}
							</p>
						</div>
						<div class="flex gap-2">
							<Button variant="ghost" disabled={!!deciding} loading={deciding === r.id} onclick={() => decide(r, false)}>{t('orders.reject')}</Button>
							<Button disabled={!!deciding} onclick={() => decide(r, true)}>{t('orders.approve')}</Button>
						</div>
					</li>
				{/each}
			</ul>
		</section>
	{/if}

	<div class="mb-3 flex flex-wrap gap-2" role="group" aria-label={t('orders.filter')}>
		{#each FILTERS as f (f)}
			<button
				type="button"
				aria-pressed={filter === f}
				onclick={() => (filter = f)}
				class="inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-bold ring-1 transition {filter === f ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
			>
				{t(`orders.filter.${f || 'all'}`)}
				<span class="tabular {filter === f ? 'text-paper/70' : 'text-slate'}">{count(f)}</span>
			</button>
		{/each}
	</div>

	{#if loading}
		<p class="text-slate">{t('common.loading')}</p>
	{:else if loadError}
		<div class="flex flex-col items-start gap-3">
			<Notice kind="danger">{loadError}</Notice>
			<Button variant="secondary" onclick={() => load()}>{t('common.retry')}</Button>
		</div>
	{:else if !shown.length}
		<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">
			{orders.length ? t('orders.empty_filter') : t('orders.empty')}
		</p>
	{:else}
		<div class="overflow-hidden rounded-2xl bg-paper ring-1 ring-rule transition-opacity {refreshing ? 'opacity-60' : ''}" aria-busy={refreshing}>
			<div class="hidden gap-x-4 bg-surface/60 px-4 py-2.5 text-xs font-semibold text-slate uppercase xl:grid {COLS}">
				<span>{t('orders.col.bill')}</span>
				<span>{t('orders.col.time')}</span>
				<span>{t('orders.col.customer')}</span>
				<span>{t('orders.col.paid_by')}</span>
				<span class="text-right">{t('orders.col.total')}</span>
				<span>{t('orders.col.status')}</span>
			</div>
			<ul class="divide-y divide-rule">
				{#each shown as o (o.id)}
					<li>
						<button
							type="button"
							onclick={() => openOrder(o)}
							class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 px-4 py-3 text-left transition hover:bg-wash {COLS}"
						>
							<!-- bill and time: top left on phones -->
							<!-- the whole bill number on one line (smaller on phones); the time moves down if it has to -->
							<span class="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5 xl:contents">
								<span class="flex min-w-0 items-baseline gap-1.5">
									<span class="text-sm font-bold whitespace-nowrap tabular sm:text-base xl:truncate {o.status === 'void' ? 'text-slate' : ''}">{billLabel(o)}</span>
									{#if o.token}
										<!-- "#12" on phones, "Token 12" on wide screens -->
										<span class="shrink-0 self-center rounded-md bg-ink px-1.5 py-0.5 text-xs font-extrabold whitespace-nowrap text-paper tabular {o.status === 'void' ? 'opacity-50' : ''}"
											><span class="xl:hidden" aria-hidden="true">#{o.token}</span><span class="sr-only xl:not-sr-only">{t('orders.token', { token: o.token })}</span></span
										>
									{/if}
								</span>
								<span class="text-sm whitespace-nowrap text-slate tabular">{time(o.paid_at ?? o.created_at)}</span>
							</span>
							<!-- customer and payment: bottom left on phones -->
							<span class="col-start-1 row-start-2 flex min-w-0 items-baseline gap-1.5 text-sm text-slate xl:contents">
								<span class="truncate xl:text-ink-2">{customer(o)}</span>
								{#if o.payments.length}
									<span class="truncate"><span class="mr-1.5 xl:hidden" aria-hidden="true">·</span>{methods(o)}</span>
								{:else}
									<span class="hidden xl:block"></span>
								{/if}
							</span>
							<!-- total: top right on phones -->
							<span class="col-start-2 row-start-1 text-right font-extrabold whitespace-nowrap tabular xl:col-start-auto xl:row-start-auto {o.status === 'void' ? 'text-slate line-through' : ''}">
								{rupees(o.total_paise)}
							</span>
							<!-- status: bottom right on phones -->
							<span class="col-start-2 row-start-2 flex flex-wrap justify-end gap-1 xl:col-start-auto xl:row-start-auto xl:justify-start">
								{@render badges(o)}
							</span>
						</button>
					</li>
				{/each}
			</ul>
		</div>
	{/if}
{/if}

<Sheet bind:open title={sheetTitle}>
	{#if current}
		{@const o = current}
		<div class="flex flex-col gap-4">
			{#if sheetNotice}<Notice kind={sheetNotice.kind}>{sheetNotice.text}</Notice>{/if}

			<div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate">
				{@render badges(o)}
				{#if o.token}<span class="rounded-md bg-ink px-2 py-0.5 text-sm font-extrabold text-paper tabular">{t('orders.token', { token: o.token })}</span>{/if}
				<span class="tabular">{formatDateTime(o.paid_at ?? o.created_at)}</span>
				{#if o.mode}<span>· {modeLabel(o.mode)}</span>{/if}
				{#if locations.length > 1}<span>· {o.location_name}</span>{/if}
				{#if o.cashier}<span>· {t('orders.billed_by', { name: o.cashier })}</span>{/if}
			</div>

			{#if mode === 'view'}
				<div class="flex flex-wrap gap-2">
					{#if o.status === 'open' && canSell}
						<Button href={`/app/sell?order=${o.id}`}>{t('orders.continue')}</Button>
					{/if}
					{#if receipt}
						<Button variant="secondary" onclick={() => window.print()}>{t('receipt.print')}</Button>
					{/if}
					{#if o.status === 'paid' && canRefund && leftToRefund(o) > 0}
						<Button variant="secondary" onclick={startRefund}>{t('orders.refund')}</Button>
					{/if}
					{#if canCancel(o)}
						<Button variant="danger" onclick={startCancel}>{t('orders.cancel_bill')}</Button>
					{/if}
				</div>
				{#if o.status === 'paid'}
					<SendBill
						order={{
							id: o.id,
							status: o.status,
							customer: o.customer,
							customer_phone: receipt?.customer.phone,
							customer_name: o.customer_name,
							bill_number: o.bill_number,
							total_paise: o.total_paise
						}}
						onsent={() => refreshAfterChange(o.id)}
					/>
				{/if}
			{:else if mode === 'refund'}
				<form class="flex flex-col gap-4 rounded-xl bg-wash p-4" onsubmit={submitRefund} novalidate>
					<h3 class="text-lg font-extrabold">{t('orders.refund')}</h3>
					{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
					{#if refundable(o).length}
						<div class="grid grid-cols-2 gap-1 rounded-xl bg-surface p-1" role="radiogroup" aria-label={t('orders.refund_by')}>
							{#each REFUND_BY as by (by)}
								<button
									type="button"
									role="radio"
									aria-checked={refundBy === by}
									class="min-h-10 rounded-lg px-3 text-sm font-bold transition {refundBy === by ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
									onclick={() => ((refundBy = by), (fields = {}))}
								>
									{t(`orders.refund_by.${by}`)}
								</button>
							{/each}
						</div>
					{/if}
					{#if refundBy === 'lines'}
						<fieldset class="flex flex-col gap-2">
							<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('orders.refund_lines')}</legend>
							<ul class="divide-y divide-rule rounded-xl bg-paper ring-1 ring-rule">
								{#each refundable(o) as l (l.id)}
									{@const left = lineLeft(o, l)}
									{@const n = lineQty[l.id] ?? 0}
									<li class="flex items-center justify-between gap-3 px-3 py-2">
										<div class="min-w-0">
											<p class="truncate font-semibold">{l.name}</p>
											<p class="text-sm text-slate tabular">{t('orders.refund_line_left', { qty: formatNumber(left, 3), amount: rupees(l.total_paise) })}</p>
										</div>
										<div class="flex shrink-0 items-center rounded-lg bg-paper ring-1 ring-rule-2">
											<button
												type="button"
												class="grid size-10 place-items-center rounded-l-lg text-lg font-bold hover:bg-wash disabled:opacity-40"
												disabled={n <= 0}
												aria-label={t('orders.refund_less', { name: l.name })}
												onclick={() => (lineQty[l.id] = Math.max(0, n - 1))}>−</button
											>
											<span class="min-w-8 text-center font-bold tabular" aria-live="polite">{formatNumber(n, 3)}</span>
											<button
												type="button"
												class="grid size-10 place-items-center rounded-r-lg text-lg font-bold hover:bg-wash disabled:opacity-40"
												disabled={n >= left}
												aria-label={t('orders.refund_more', { name: l.name })}
												onclick={() => (lineQty[l.id] = Math.min(left, n + 1))}>+</button
											>
										</div>
									</li>
								{/each}
							</ul>
							{#if fields.lines}<p class="text-sm text-danger" role="alert">{fields.lines}</p>{/if}
							{#if picked.length}<p class="text-sm font-semibold text-ink-2 tabular">{t('orders.refund_about', { amount: rupees(linesAmount) })}</p>{/if}
						</fieldset>
						<label class="flex min-h-11 cursor-pointer items-center gap-3">
							<input type="checkbox" class="size-5 shrink-0 accent-ink" checked={restock} onchange={(e) => (restockChoice = e.currentTarget.checked)} />
							<span>
								<span class="block font-semibold">{t('orders.restock')}</span>
								<span class="block text-sm text-slate">{t('orders.restock_hint')}</span>
							</span>
						</label>
					{:else}
						<Field
							id="refund-amount"
							label={t('orders.refund_amount')}
							hint={t('orders.refund_left', { amount: rupees(leftToRefund(o)) })}
							error={fields.amount_paise}
						>
							<input
								id="refund-amount"
								class="input tabular"
								inputmode="decimal"
								autocomplete="off"
								bind:value={form.amount}
								aria-invalid={fields.amount_paise ? 'true' : undefined}
							/>
						</Field>
					{/if}
					<Field id="refund-method" label={t('orders.refund_method')} error={fields.method}>
						<select id="refund-method" class="input" bind:value={form.method}>
							{#each METHODS as m (m)}<option value={m}>{t(`pay.${m}`)}</option>{/each}
						</select>
					</Field>
					<Field id="refund-reason" label={t('orders.refund_reason')} error={fields.reason}>
						<textarea
							id="refund-reason"
							class="input"
							rows="2"
							maxlength="200"
							bind:value={form.reason}
							aria-invalid={fields.reason ? 'true' : undefined}
						></textarea>
					</Field>
					<div class="flex flex-wrap justify-end gap-2">
						<Button variant="ghost" onclick={() => (mode = 'view')}>{t('common.back')}</Button>
						<Button type="submit" loading={busy}>{t('orders.refund_submit')}</Button>
					</div>
				</form>
			{:else}
				<form class="flex flex-col gap-4 rounded-xl bg-danger-100/50 p-4" onsubmit={submitCancel} novalidate>
					<h3 class="text-lg font-extrabold">{t('orders.cancel_bill')}</h3>
					{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
					<Field id="cancel-reason" label={t('orders.cancel_reason')} error={fields.reason}>
						<textarea
							id="cancel-reason"
							class="input"
							rows="2"
							maxlength="200"
							bind:value={form.reason}
							aria-invalid={fields.reason ? 'true' : undefined}
						></textarea>
					</Field>
					<div class="flex flex-wrap justify-end gap-2">
						<Button variant="ghost" onclick={() => (mode = 'view')}>{t('common.back')}</Button>
						<Button type="submit" variant="danger" loading={busy}>{t('orders.cancel_confirm')}</Button>
					</div>
				</form>
			{/if}

			{#if o.refunds.length}
				<section>
					<h3 class="eyebrow mb-2">{t('orders.refunds')}</h3>
					<ul class="divide-y divide-rule rounded-xl ring-1 ring-rule">
						{#each o.refunds as r (r.id)}
							<li class="flex items-start justify-between gap-3 px-3 py-2.5 text-sm">
								<div class="min-w-0">
									<p class="font-semibold">{t(`orders.refund.${r.status ?? 'requested'}`)} · {t(`pay.${r.method}`)}</p>
									<p class="text-slate">
										{r.credit_note_number ? `${t('orders.credit_note', { number: r.credit_note_number })} · ` : ''}{r.reason}
									</p>
									{#if refundLines(r)}<p class="text-slate">{refundLines(r)}{r.restock ? ` · ${t('orders.restocked')}` : ''}</p>{/if}
								</div>
								<span class="font-bold whitespace-nowrap tabular {r.status === 'rejected' ? 'text-slate line-through' : ''}">{rupees(r.amount_paise)}</span>
							</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if cutsOf(o).length}
				<section>
					<h3 class="eyebrow mb-2">{t('orders.cuts')}</h3>
					<ul class="divide-y divide-rule rounded-xl ring-1 ring-rule">
						{#each cutsOf(o) as c, i (i)}
							<li class="px-3 py-2.5 text-sm">
								<p class="font-semibold"><span class="tabular">{formatNumber(c.qty, 3)} ×</span> {c.name} · {tFirst([`cancel.${c.reason}`], c.reason)}</p>
								<p class="text-slate">{[c.by_name, c.at ? time(c.at) : ''].filter(Boolean).join(' · ')}</p>
							</li>
						{/each}
					</ul>
				</section>
			{/if}

			<div class="rounded-xl bg-wash p-3 print:hidden">
				{#if receipt}
					<Receipt {receipt} />
				{:else if receiptError}
					<Notice kind="danger">{receiptError}</Notice>
				{:else}
					<p class="p-6 text-center text-slate">{t('common.loading')}</p>
				{/if}
			</div>
		</div>
	{/if}
</Sheet>

{#if open && receipt}
	<!-- The printer gets this copy: the sheet is fixed and scrolls, which would cut the bill short on paper. -->
	<div class="hidden print:block" aria-hidden="true"><Receipt {receipt} /></div>
{/if}
