<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import {
		dateLabel,
		daysLeft,
		nextDelivery,
		nextDeliveryText,
		qty,
		roundRupees,
		run,
		sayProblem,
		type Purchase,
		type PurchaseOrder,
		type Suggestion
	} from './inventory.ts';
	import LoadFailed from './LoadFailed.svelte';
	import ReceiveSheet from './ReceiveSheet.svelte';
	import StateBadge from './StateBadge.svelte';
	import type { StockData } from './stock.svelte.ts';
	import SupplierSheet from './SupplierSheet.svelte';

	// What to order now (by supplier), and the purchase orders: send on WhatsApp, mark received, cancel.
	let { location, data, onreceived }: { location: string; data: StockData; onreceived: (purchase: Purchase) => void } = $props();

	type Filter = 'open' | 'received' | 'cancelled' | 'all';
	const FILTERS: Filter[] = ['open', 'received', 'cancelled', 'all'];
	const statusTone: Record<string, string> = {
		draft: 'bg-surface text-ink-2',
		sent: 'bg-info-100 text-info',
		part: 'bg-warning-100 text-warning',
		received: 'bg-success-100 text-success',
		cancelled: 'bg-surface text-slate'
	};

	const canManage = $derived(app.can('inventory.stock.manage'));

	let suggestions = $state<Suggestion[]>([]);
	let sugState = $state<'loading' | 'ready' | 'error'>('loading');
	let sugProblem = $state('');
	let orders = $state<PurchaseOrder[]>([]);
	let ordState = $state<'loading' | 'ready' | 'error'>('loading');
	let ordProblem = $state('');
	let filter = $state<Filter>('open');
	let busy = $state<string | null>(null);
	let errors = $state<Record<string, string>>({});
	let notice = $state('');
	let copied = $state<string | null>(null);
	let confirmCancel = $state<string | null>(null);
	let seq = 0;

	let supplierOpen = $state(false);
	let supplierId = $state<string | null>(null);
	let receiveOpen = $state(false);
	let receiving = $state<PurchaseOrder | null>(null);

	/** Still to come in: not received in full and not cancelled. */
	const isLive = (o: PurchaseOrder) => o.status === 'draft' || o.status === 'sent' || o.status === 'part';

	async function loadSuggestions(loc: string) {
		const mine = ++seq;
		const res = await run(api.GET('/api/inventory/orders/suggestions/', { params: { query: { location: loc } } }));
		if (mine !== seq) return;
		if (res.data) {
			suggestions = res.data as unknown as Suggestion[];
			sugState = 'ready';
		} else {
			sugProblem = sayProblem(res.problem);
			sugState = 'error';
		}
	}

	async function loadOrders() {
		const res = await run(api.GET('/api/inventory/orders/'));
		if (res.data) {
			orders = res.data;
			ordState = 'ready';
		} else {
			ordProblem = sayProblem(res.problem);
			ordState = 'error';
		}
	}

	$effect(() => {
		const loc = location;
		untrack(() => {
			sugState = 'loading';
			ordState = orders.length ? ordState : 'loading';
			notice = '';
			loadSuggestions(loc);
			loadOrders();
			data.loadSuppliers();
		});
	});

	const here = $derived(orders.filter((o) => o.location === location));
	const shown = $derived(
		here.filter((o) => (filter === 'all' ? true : filter === 'open' ? isLive(o) : o.status === filter))
	);
	const openFor = (supplier: string | null) => here.filter((o) => o.supplier === supplier && isLive(o));

	function put(order: PurchaseOrder) {
		const i = orders.findIndex((o) => o.id === order.id);
		if (i === -1) orders = [order, ...orders];
		else orders[i] = order;
	}

	async function create(group: Suggestion) {
		if (!group.supplier || busy) return;
		busy = `s:${group.supplier}`;
		errors[`s:${group.supplier}`] = '';
		const res = await run(api.POST('/api/inventory/orders/from-suggestions/', { body: { supplier: group.supplier, location } }));
		busy = null;
		if (!res.data) {
			errors[`s:${group.supplier}`] = sayProblem(res.problem);
			return;
		}
		put(res.data);
		filter = 'open';
		notice = t('inv.po.created', { number: res.data.number, name: res.data.supplier_name });
		await tick();
		document.getElementById(`po-${res.data.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
	}

	async function act(order: PurchaseOrder, action: 'sent' | 'cancel') {
		busy = `${action}:${order.id}`;
		errors[order.id] = '';
		const path = { id: order.id };
		const res =
			action === 'sent'
				? await run(api.POST('/api/inventory/orders/{id}/sent/', { params: { path } }))
				: await run(api.POST('/api/inventory/orders/{id}/cancel/', { params: { path } }));
		busy = null;
		confirmCancel = null;
		if (!res.data) {
			errors[order.id] = sayProblem(res.problem);
			return;
		}
		put(res.data);
		if (action === 'cancel') notice = t('inv.po.cancelled', { number: order.number });
	}

	/** Opens WhatsApp with the message ready (in the click, so the browser allows it), then marks it sent. */
	function sendWhatsApp(order: PurchaseOrder) {
		window.open(order.whatsapp_url, '_blank', 'noopener,noreferrer');
		if (order.status === 'draft') act(order, 'sent');
	}

	async function copy(order: PurchaseOrder) {
		errors[order.id] = '';
		try {
			await navigator.clipboard.writeText(order.message);
			copied = order.id;
			setTimeout(() => {
				if (copied === order.id) copied = null;
			}, 2500);
		} catch {
			errors[order.id] = t('inv.po.copy_failed');
		}
	}

	/** What came may be less than ordered: the sheet asks, line by line, then the draft purchase opens. */
	function receive(order: PurchaseOrder) {
		errors[order.id] = '';
		receiving = order;
		receiveOpen = true;
	}

	function received(purchase: Purchase) {
		loadOrders();
		onreceived(purchase);
	}

	function addPhone(order: PurchaseOrder) {
		supplierId = order.supplier;
		supplierOpen = true;
	}
</script>

<div class="flex flex-col gap-8">

	<section aria-labelledby="re-now" aria-busy={sugState === 'loading'}>
		<h2 id="re-now" class="mb-1 text-lg font-extrabold">{t('inv.re.title')}</h2>
		<p class="mb-3 text-sm text-slate">{t('inv.re.intro')}</p>
		{#if sugState === 'loading' && !suggestions.length}
			<div class="grid grid-cols-1 gap-3 lg:grid-cols-2" aria-hidden="true">
				{#each [0, 1] as i (i)}<div class="h-40 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
			</div>
			<p class="sr-only" role="status">{t('common.loading')}</p>
		{:else if sugState === 'error'}
			<LoadFailed message={sugProblem} onretry={() => ((sugState = 'loading'), loadSuggestions(location))} />
		{:else if !suggestions.length}
			<p class="flex items-center gap-3 rounded-2xl bg-success-100 p-4 font-semibold text-success">
				<svg viewBox="0 0 20 20" class="size-5 shrink-0" fill="currentColor" aria-hidden="true"
					><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
				>
				{t('inv.re.nothing')}
			</p>
		{:else}
			<ul class="grid grid-cols-1 items-start gap-3 lg:grid-cols-2">
				{#each suggestions as g (g.supplier ?? 'none')}
					{@const key = `s:${g.supplier}`}
					{@const already = openFor(g.supplier)}
					<li class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
						<div class="mb-2 flex items-start justify-between gap-3">
							<div class="min-w-0">
								<h3 class="truncate text-lg font-extrabold">{g.supplier ? g.supplier_name : t('inv.re.no_supplier')}</h3>
								<p class="text-sm text-slate">{g.lines.length === 1 ? t('inv.re.items_one') : t('inv.re.items', { n: formatNumber(g.lines.length) })}</p>
								{#if g.supplier}
									{@const next = nextDeliveryText(nextDelivery(data.supplier(g.supplier)))}
									{#if next}<p class="mt-0.5 text-sm font-semibold text-info">{next}</p>{/if}
								{/if}
							</div>
							{#if g.total_paise}<p class="shrink-0 font-extrabold tabular">{t('inv.about', { amount: roundRupees(g.total_paise) })}</p>{/if}
						</div>
						<ul class="divide-y divide-rule">
							{#each g.lines as ln (ln.stock_item)}
								<li class="flex items-center justify-between gap-3 py-2">
									<span class="min-w-0">
										<span class="block font-semibold">{ln.name} · <span class="tabular">{qty(ln.qty, ln.unit)}</span></span>
										<span class="block text-sm text-slate">{[daysLeft(ln.days_left), ln.pack_name].filter(Boolean).join(' · ')}</span>
									</span>
									<StateBadge state={ln.state} />
								</li>
							{/each}
						</ul>
						{#if errors[key]}<div class="mt-3"><Notice kind="danger">{errors[key]}</Notice></div>{/if}
						{#if !g.supplier}
							<p class="mt-3 text-sm text-slate">{t('inv.re.set_supplier')}</p>
						{:else if canManage}
							{#if already.length}<p class="mt-3 text-sm font-semibold text-info">{t('inv.re.already', { number: already.map((o) => `#${o.number}`).join(', ') })}</p>{/if}
							<div class="mt-3">
								<Button variant={already.length ? 'secondary' : 'primary'} loading={busy === key} disabled={!!busy} onclick={() => create(g)}>
									{already.length ? t('inv.re.create_another') : t('inv.re.create')}
								</Button>
							</div>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}
	</section>

	<section aria-labelledby="re-orders">
		<h2 id="re-orders" class="mb-3 text-lg font-extrabold">{t('inv.po.title')}</h2>
		{#if notice}<div class="mb-3"><Notice kind="success">{notice}</Notice></div>{/if}
		<div class="mb-4 flex flex-wrap gap-2" role="group" aria-label={t('inv.po.filter')}>
			{#each FILTERS as f (f)}
				<button
					type="button"
					aria-pressed={filter === f}
					onclick={() => (filter = f)}
					class="min-h-11 rounded-full px-4 py-1.5 text-sm font-bold ring-1 transition {filter === f ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
				>{t(`inv.po.filter_${f}`)}</button>
			{/each}
		</div>

		{#if ordState === 'loading' && !orders.length}
			<p class="text-slate" role="status">{t('common.loading')}</p>
		{:else if ordState === 'error' && !orders.length}
			<LoadFailed message={ordProblem} onretry={() => ((ordState = 'loading'), loadOrders())} />
		{:else if !shown.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{filter === 'open' ? t('inv.po.empty_open') : t('inv.po.empty')}</p>
		{:else}
			<ul class="grid grid-cols-1 items-start gap-3 lg:grid-cols-2">
				{#each shown as o (o.id)}
					{@const live = isLive(o)}
					<li id="po-{o.id}" class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
						<div class="flex items-start justify-between gap-3">
							<div class="min-w-0">
								<h3 class="font-extrabold"><span class="tabular">#{o.number}</span> · {o.supplier_name}</h3>
								<p class="text-sm text-slate">
									{[t('inv.po.made', { date: dateLabel(o.created_at) }), o.expected_on && live ? t('inv.po.expected', { date: dateLabel(o.expected_on, { weekday: 'short', day: 'numeric', month: 'short' }) }) : '']
										.filter(Boolean)
										.join(' · ')}
								</p>
							</div>
							<span class="shrink-0 rounded-full px-2.5 py-1 text-xs font-bold {statusTone[o.status] ?? statusTone.draft}">{t(`inv.po.status.${o.status}`)}</span>
						</div>
						<ul class="text-sm">
							{#each o.lines as ln (ln.stock_item)}
								<li class="flex justify-between gap-3 py-0.5">
									<span class="min-w-0 truncate">{ln.stock_item_name}</span>
									<span class="shrink-0 font-semibold tabular">{qty(ln.qty, ln.unit)}</span>
								</li>
							{/each}
						</ul>
						{#if o.total_paise}<p class="text-sm font-bold">{t('inv.po.total', { amount: rupees(o.total_paise) })}</p>{/if}
						{#if live}
							<details class="group rounded-xl bg-wash">
								<summary class="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 px-3 text-sm font-bold">
									{t('inv.po.message')}
									<svg viewBox="0 0 20 20" class="size-4 transition group-open:rotate-180" fill="currentColor" aria-hidden="true"><path d="M5.2 7.2a.75.75 0 0 1 1.06 0L10 10.94l3.74-3.74a.75.75 0 1 1 1.06 1.06l-4.27 4.27a.75.75 0 0 1-1.06 0L5.2 8.26a.75.75 0 0 1 0-1.06Z" /></svg>
								</summary>
								<p class="px-3 pb-3 text-sm whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere]">{o.message}</p>
							</details>
							{#if errors[o.id]}<Notice kind="danger">{errors[o.id]}</Notice>{/if}
							{#if canManage}
								<div class="flex flex-wrap gap-2">
									{#if o.whatsapp_url}
										<Button onclick={() => sendWhatsApp(o)} disabled={!!busy}>
											<svg viewBox="0 0 24 24" class="size-4" fill="currentColor" aria-hidden="true"
												><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2Zm5.3 14.1c-.2.6-1.3 1.2-1.8 1.2-.5.1-1 .2-3.3-.7-2.8-1.1-4.5-4-4.7-4.2-.1-.2-1.1-1.5-1.1-2.9s.7-2 1-2.3c.2-.3.5-.3.7-.3h.5c.2 0 .4 0 .6.5l.9 2.1c.1.2.1.4 0 .5l-.4.6-.4.4c-.1.1-.3.3-.1.6.2.3.8 1.3 1.7 2.1 1.2 1 2.1 1.3 2.4 1.5.3.1.5.1.6-.1l.9-1.1c.2-.3.4-.2.6-.1l2 1c.3.1.5.2.5.3.1.2.1.7-.1 1.3Z" /></svg
											>
											{t('inv.po.whatsapp')}
										</Button>
									{:else}
										<Button variant="secondary" class="max-w-full !whitespace-normal" onclick={() => addPhone(o)}>{t('inv.po.add_phone', { name: o.supplier_name })}</Button>
									{/if}
									<Button variant="secondary" onclick={() => copy(o)}>{copied === o.id ? t('common.copied') : t('inv.po.copy')}</Button>
									{#if o.status === 'draft'}
										<Button variant="ghost" loading={busy === `sent:${o.id}`} disabled={!!busy} onclick={() => act(o, 'sent')}>{t('inv.po.mark_sent')}</Button>
									{/if}
								</div>
								<div class="flex flex-wrap gap-2 border-t border-rule pt-3">
									<Button variant="secondary" disabled={!!busy} onclick={() => receive(o)}>{o.status === 'part' ? t('inv.po.receive_rest') : t('inv.po.receive')}</Button>
									{#if o.status === 'part'}
										<!-- part-received orders can't be cancelled; what is still due can be received later -->
									{:else if confirmCancel === o.id}
										<span class="flex flex-wrap items-center gap-2">
											<span class="text-sm font-semibold">{t('inv.po.cancel_ask', { number: o.number })}</span>
											<Button variant="danger" loading={busy === `cancel:${o.id}`} disabled={!!busy && busy !== `cancel:${o.id}`} onclick={() => act(o, 'cancel')}>{t('inv.po.cancel_yes')}</Button>
											<Button variant="ghost" onclick={() => (confirmCancel = null)}>{t('inv.po.keep')}</Button>
										</span>
									{:else}
										<Button variant="ghost" disabled={!!busy} onclick={() => (confirmCancel = o.id)}>{t('inv.po.cancel')}</Button>
									{/if}
								</div>
								<p class="text-xs text-slate">{t('inv.po.receive_hint')}</p>
							{/if}
						{/if}
					</li>
				{/each}
			</ul>
		{/if}
	</section>
</div>

<SupplierSheet bind:open={supplierOpen} {supplierId} balance={null} {data} start="edit" onsaved={loadOrders} />
<ReceiveSheet bind:open={receiveOpen} order={receiving} onreceived={received} />
