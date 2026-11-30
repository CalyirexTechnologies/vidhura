<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { qty, qtyInput, readNumber, run, sayProblem, unitName, type Purchase, type PurchaseOrder } from './inventory.ts';

	// "Mark received": what actually came, line by line, prefilled with what is still due. Less than due leaves the
	// order partly received, to receive the rest later. Then the draft purchase opens to check against the bill.
	let { open = $bindable(false), order, onreceived }: { open?: boolean; order: PurchaseOrder | null; onreceived: (purchase: Purchase) => void } = $props();

	type Row = { stock_item: string; name: string; unit: string; ordered: number; got: number; due: number; qty: string };

	let rows = $state<Row[]>([]);
	/** A delivery on this order that is already waiting to be checked: open that rather than make another. */
	let waiting = $state<Purchase | null>(null);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let errors = $state<Record<string, string>>({});
	let saving = $state(false);

	const round = (n: number) => Math.round(n * 1000) / 1000;

	async function prepare(po: PurchaseOrder) {
		status = 'loading';
		problem = '';
		errors = {};
		waiting = null;
		// What earlier deliveries against this order brought in (posted purchases), and any draft still to check.
		const res = await run(api.GET('/api/inventory/purchases/', { params: { query: { supplier: po.supplier } } }));
		if (po.id !== order?.id) return;
		if (!res.data) {
			problem = sayProblem(res.problem);
			status = 'error';
			return;
		}
		const got = new Map<string, number>();
		for (const p of res.data.filter((x) => x.order === po.id)) {
			if (p.status === 'draft') waiting ??= p;
			if (p.status !== 'posted') continue;
			for (const ln of p.lines) got.set(ln.stock_item, (got.get(ln.stock_item) ?? 0) + Number(ln.qty));
		}
		rows = po.lines.map((ln) => {
			const g = round(got.get(ln.stock_item) ?? 0);
			const due = Math.max(0, round(Number(ln.qty) - g));
			return { stock_item: ln.stock_item, name: ln.stock_item_name, unit: ln.unit, ordered: Number(ln.qty), got: g, due, qty: qtyInput(due) };
		});
		status = 'ready';
	}

	$effect(() => {
		if (!open || !order) return;
		const po = order;
		untrack(() => prepare(po));
	});

	const dueRows = $derived(rows.filter((r) => r.due > 0));

	function fill(all: boolean) {
		for (const r of rows) r.qty = all ? qtyInput(r.due) : r.due > 0 ? '0' : r.qty;
		errors = {};
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (!order || saving) return;
		const bad: Record<string, string> = {};
		const lines: { stock_item: string; qty: number; due: number }[] = [];
		for (const r of dueRows) {
			const n = readNumber(r.qty) ?? 0;
			if (Number.isNaN(n) || n < 0) bad[r.stock_item] = t('inv.rcv.bad');
			else if (n > r.due + 1e-9) bad[r.stock_item] = t('inv.rcv.too_much', { qty: qty(r.due, r.unit) });
			else lines.push({ stock_item: r.stock_item, qty: round(n), due: r.due });
		}
		errors = bad;
		problem = '';
		if (Object.keys(bad).length) return;
		if (!lines.some((l) => l.qty > 0)) {
			problem = t('inv.rcv.nothing');
			return;
		}
		// Everything that was due came: send no lines ("receive everything still due"); otherwise just what came.
		const everything = lines.every((l) => Math.abs(l.qty - l.due) < 1e-9);
		const body = everything ? {} : { lines: lines.filter((l) => l.qty > 0).map(({ stock_item, qty: q }) => ({ stock_item, qty: q })) };
		saving = true;
		const res = await run(api.POST('/api/inventory/orders/{id}/receive/', { params: { path: { id: order.id } }, body }));
		saving = false;
		if (!res.data) {
			problem = sayProblem(res.problem);
			return;
		}
		open = false;
		onreceived(res.data);
	}

	function openWaiting() {
		if (!waiting) return;
		const p = waiting;
		open = false;
		onreceived(p);
	}
</script>

<Sheet bind:open title={order ? t('inv.rcv.title', { number: order.number }) : ''}>
	{#if order}
		{#if status === 'loading'}
			<p class="text-slate" role="status">{t('common.loading')}</p>
		{:else if status === 'error'}
			<div class="flex flex-col items-start gap-3">
				<Notice kind="danger">{problem}</Notice>
				<Button variant="secondary" onclick={() => order && prepare(order)}>{t('common.retry')}</Button>
			</div>
		{:else if waiting}
			<div class="flex flex-col gap-4">
				<Notice kind="info">{t('inv.rcv.waiting')}</Notice>
				<div class="flex justify-end"><Button onclick={openWaiting}>{t('inv.rcv.open_waiting')}</Button></div>
			</div>
		{:else}
			<form class="flex flex-col gap-4" onsubmit={submit} novalidate>
				<p class="text-sm text-ink-2">{t('inv.rcv.intro', { name: order.supplier_name })}</p>
				<ul class="divide-y divide-rule rounded-xl ring-1 ring-rule">
					{#each rows as r (r.stock_item)}
						<li class="flex items-center justify-between gap-3 px-3 py-3 {r.due <= 0 ? 'opacity-60' : ''}">
							<span class="min-w-0">
								<span class="block font-semibold [overflow-wrap:anywhere]">{r.name}</span>
								<span class="block text-sm text-slate">
									{r.due <= 0
										? t('inv.rcv.all_in')
										: r.got > 0
											? t('inv.rcv.due_after', { ordered: qty(r.ordered, r.unit), got: qty(r.got, r.unit), due: qty(r.due, r.unit) })
											: t('inv.rcv.ordered', { qty: qty(r.ordered, r.unit) })}
								</span>
								{#if errors[r.stock_item]}<span class="block text-sm font-semibold text-danger" role="alert">{errors[r.stock_item]}</span>{/if}
							</span>
							{#if r.due > 0}
								<span class="flex shrink-0 items-center gap-1.5">
									<input
										id="rcv-{r.stock_item}"
										class="input w-24 text-right tabular"
										inputmode="decimal"
										autocomplete="off"
										aria-label={t('inv.rcv.arrived_for', { name: r.name })}
										bind:value={r.qty}
										aria-invalid={errors[r.stock_item] ? 'true' : undefined}
									/>
									<span class="w-8 text-sm text-slate">{unitName(r.unit)}</span>
								</span>
							{/if}
						</li>
					{/each}
				</ul>
				{#if dueRows.length > 1}
					<div class="flex flex-wrap gap-2">
						<Button variant="ghost" onclick={() => fill(true)}>{t('inv.rcv.fill_all')}</Button>
						<Button variant="ghost" onclick={() => fill(false)}>{t('inv.rcv.fill_none')}</Button>
					</div>
				{/if}
				{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
				<p class="text-xs text-slate">{t('inv.rcv.hint')}</p>
				<div class="flex flex-wrap justify-end gap-2">
					<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
					<Button type="submit" loading={saving}>{t('inv.rcv.save')}</Button>
				</div>
			</form>
		{/if}
	{/if}
</Sheet>
