<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { formatDateTime, percent, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import {
		dateLabel,
		fileForm,
		groupBy,
		paiseInput,
		perUnit,
		qty,
		qtyInput,
		readNumber,
		readPaise,
		run,
		sayProblem,
		today,
		unitName,
		type InvoiceRead,
		type PostResult,
		type Purchase
	} from './inventory.ts';
	import type { StockData } from './stock.svelte.ts';

	// One purchase. A draft is checked against the supplier's invoice (lines, quantities, amounts before GST, GST),
	// saved, then posted: stock goes in, costs update, the supplier is owed. A posted one can be reversed by the owner.
	let {
		purchase,
		read = null,
		photo = null,
		location,
		data,
		onclose
	}: {
		purchase: Purchase | null;
		read?: InvoiceRead | null;
		photo?: File | null;
		location: string;
		data: StockData;
		onclose: () => void;
	} = $props();

	type Line = { key: number; stock_item: string; qty: string; amount: string; gst: string; expiry_on: string | null; printed: string };

	const canManage = $derived(app.can('inventory.stock.manage'));
	const canApprove = $derived(app.can('inventory.po.approve'));

	let nextKey = 1;
	let current = $state<Purchase | null>(initialPurchase());
	let supplier = $state('');
	let invoiceNumber = $state('');
	let invoiceDate = $state(today());
	let note = $state('');
	let lines = $state<Line[]>([]);
	let fromAi = $state(false);
	let printedSupplier = $state('');
	let pendingPhoto = $state<File | null>(null);

	let fields = $state<FieldErrors>({});
	let lineErrors = $state<Record<number, string>>({});
	let problem = $state('');
	let busy = $state<'save' | 'post' | 'reverse' | 'attach' | null>(null);
	let saved = $state('');
	let dirty = $state(false);
	let result = $state<PostResult | null>(null);
	let reversing = $state(false);
	let reason = $state('');
	let reasonError = $state('');
	let photoInput = $state<HTMLInputElement>();

	const status = $derived(current?.status ?? 'draft');
	const editable = $derived(status === 'draft' && canManage);
	const options = $derived(groupBy(data.active, (i) => i.group ?? ''));

	function initialPurchase(): Purchase | null {
		return purchase;
	}

	function fill(p: Purchase | null, r: InvoiceRead | null) {
		if (p) {
			supplier = p.supplier ?? '';
			invoiceNumber = p.invoice_number ?? '';
			invoiceDate = p.invoice_date;
			note = p.note ?? '';
			lines = p.lines.map((l) => ({
				key: nextKey++,
				stock_item: l.stock_item,
				qty: qtyInput(l.qty),
				amount: paiseInput(l.amount_paise),
				gst: l.gst_paise ? paiseInput(l.gst_paise) : '',
				expiry_on: l.expiry_on ?? null,
				printed: ''
			}));
		} else if (r) {
			fromAi = true;
			supplier = r.supplier ?? '';
			printedSupplier = r.supplier ? '' : r.supplier_name;
			invoiceNumber = r.invoice_number ?? '';
			invoiceDate = r.invoice_date && /^\d{4}-\d{2}-\d{2}$/.test(r.invoice_date) ? r.invoice_date : today();
			lines = r.lines.map((l) => ({
				key: nextKey++,
				stock_item: l.stock_item ?? '',
				qty: l.qty ? qtyInput(l.qty) : '',
				amount: paiseInput(l.amount_paise),
				gst: l.gst_paise ? paiseInput(l.gst_paise) : '',
				expiry_on: null,
				printed: l.printed_name
			}));
		}
		if (!lines.length) addLine();
	}

	function addLine() {
		lines = [...lines, { key: nextKey++, stock_item: '', qty: '', amount: '', gst: '', expiry_on: null, printed: '' }];
	}

	async function addLineAndFocus() {
		addLine();
		dirty = true;
		await tick();
		document.getElementById(`pl-item-${lines[lines.length - 1].key}`)?.focus();
	}

	function removeLine(key: number) {
		lines = lines.filter((l) => l.key !== key);
		dirty = true;
	}

	onMount(() => {
		data.loadItems();
		data.loadSuppliers();
		fill(purchase, read);
		pendingPhoto = photo;
	});

	const paise = (text: string) => {
		const n = readPaise(text);
		return n === null || Number.isNaN(n) ? 0 : n;
	};
	const subtotal = $derived(lines.reduce((sum, l) => sum + paise(l.amount), 0));
	const gstTotal = $derived(lines.reduce((sum, l) => sum + paise(l.gst), 0));
	const unmatched = $derived(lines.filter((l) => !l.stock_item && l.printed).length);

	/** "₹56 / L" for a line, and the item's current cost to compare with. */
	function linePrice(l: Line): { now: string; was: string; up: boolean | null } | null {
		const item = data.item(l.stock_item);
		const q = readNumber(l.qty);
		const amount = readPaise(l.amount);
		if (!item || !q || Number.isNaN(q) || q <= 0 || amount === null || Number.isNaN(amount)) return null;
		const unit = amount / q;
		const old = item.cost_per_unit_paise ?? null;
		const differs = old !== null && old > 0 && Math.abs(unit - old) / old >= 0.005;
		return { now: perUnit(unit, item.unit ?? ''), was: differs ? perUnit(old, item.unit ?? '') : '', up: differs && old !== null ? unit > old : null };
	}

	/** Checks the form; returns the body to send, or null (with the problems shown). */
	function body() {
		const errors: FieldErrors = {};
		const perLine: Record<number, string> = {};
		if (!invoiceDate) errors.invoice_date = t('inv.pur.date_needed');
		const out = [];
		for (const l of lines) {
			const q = readNumber(l.qty);
			const amount = readPaise(l.amount);
			const gst = readPaise(l.gst);
			if (!l.stock_item) perLine[l.key] = t('inv.pur.pick_item');
			else if (q === null || Number.isNaN(q) || q <= 0) perLine[l.key] = t('inv.pur.qty_needed');
			else if (amount === null || Number.isNaN(amount) || amount < 0) perLine[l.key] = t('inv.pur.amount_needed');
			else if (gst !== null && (Number.isNaN(gst) || gst < 0)) perLine[l.key] = t('inv.pur.gst_bad');
			else out.push({ stock_item: l.stock_item, qty: q, amount_paise: amount, gst_paise: gst ?? 0, expiry_on: l.expiry_on });
		}
		if (!lines.length) errors.lines = t('inv.pur.lines_needed');
		const ids = lines.map((l) => l.stock_item).filter(Boolean);
		if (new Set(ids).size !== ids.length) errors.lines = t('inv.pur.twice');
		fields = errors;
		lineErrors = perLine;
		if (Object.keys(errors).length || Object.keys(perLine).length) {
			problem = t('inv.f.check');
			return null;
		}
		return {
			location: current?.location ?? location,
			supplier: supplier || null,
			order: current?.order ?? null,
			invoice_number: invoiceNumber.trim(),
			invoice_date: invoiceDate,
			note: note.trim(),
			lines: out
		};
	}

	async function attach(file: File, id: string): Promise<boolean> {
		const res = await run(
			api.POST('/api/inventory/purchases/{id}/attach/', { params: { path: { id } }, body: { file: '' }, bodySerializer: () => fileForm(file) })
		);
		if (!res.data) {
			problem = t('inv.pur.attach_failed', { problem: sayProblem(res.problem) });
			return false;
		}
		current = res.data;
		return true;
	}

	async function save(): Promise<boolean> {
		problem = '';
		saved = '';
		const b = body();
		if (!b) return false;
		const res = current
			? await run(api.PUT('/api/inventory/purchases/{id}/', { params: { path: { id: current.id } }, body: b }))
			: await run(api.POST('/api/inventory/purchases/', { body: b }));
		if (!res.data) {
			fields = res.problem.fields;
			problem = res.problem.message || (fields.invoice_number || fields.invoice_date ? t('inv.f.check') : sayProblem(res.problem));
			return false;
		}
		current = res.data;
		dirty = false;
		if (pendingPhoto && (await attach(pendingPhoto, res.data.id))) pendingPhoto = null;
		return true;
	}

	async function onSave() {
		busy = 'save';
		if (await save()) saved = t('inv.pur.saved');
		busy = null;
	}

	async function onPost() {
		busy = 'post';
		saved = '';
		if (!current || dirty || pendingPhoto) {
			if (!(await save())) {
				busy = null;
				return;
			}
		}
		if (!current) {
			busy = null;
			return;
		}
		const res = await run(api.POST('/api/inventory/purchases/{id}/post/', { params: { path: { id: current.id } } }));
		busy = null;
		if (!res.data) {
			fields = res.problem.fields;
			problem = sayProblem(res.problem);
			return;
		}
		const posted = res.data as unknown as PostResult;
		data.loadItems(true); // costs per unit may have moved
		current = posted.purchase;
		result = posted;
		await tick();
		document.getElementById('pur-result')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
	}

	async function onReverse(event: SubmitEvent) {
		event.preventDefault();
		if (!current) return;
		if (!reason.trim()) {
			reasonError = t('inv.pur.reason_needed');
			return;
		}
		reasonError = '';
		busy = 'reverse';
		const res = await run(api.POST('/api/inventory/purchases/{id}/reverse/', { params: { path: { id: current.id } }, body: { reason: reason.trim() } }));
		busy = null;
		if (!res.data) {
			reasonError = sayProblem(res.problem);
			return;
		}
		current = res.data;
		reversing = false;
		result = null;
		saved = t('inv.pur.reversed_done');
	}

	async function onPhoto(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		if (file.size > 5_000_000) {
			problem = t('inv.pur.photo_big');
			return;
		}
		if (!current) {
			pendingPhoto = file;
			dirty = true;
			return;
		}
		busy = 'attach';
		problem = '';
		if (await attach(file, current.id)) saved = t('inv.pur.photo_saved');
		busy = null;
	}

	const changeWords = (c: PostResult['cost_changes'][number]) =>
		t(c.change_pct >= 0 ? 'inv.pur.went_up' : 'inv.pur.went_down', {
			name: c.stock_item,
			pct: percent(Math.abs(c.change_pct)),
			old: perUnit(c.old_paise, c.unit),
			new: perUnit(c.new_paise, c.unit)
		});
</script>

<div class="flex flex-col gap-5 pb-4">
	<div class="flex flex-wrap items-center justify-between gap-3">
		<button type="button" class="inline-flex min-h-11 items-center gap-1.5 rounded-lg pr-3 text-sm font-bold text-ink-2 hover:text-ink" onclick={onclose}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.27-5.27a.75.75 0 0 1 0-1.06l5.27-5.27a.75.75 0 0 1 1.06 0Z" /></svg>
			{t('inv.pur.back')}
		</button>
		<span class="rounded-full px-2.5 py-1 text-xs font-bold {status === 'posted' ? 'bg-success-100 text-success' : status === 'reversed' ? 'bg-surface text-slate' : 'bg-warning-100 text-warning'}">
			{t(`inv.pur.status.${status}`)}
		</span>
	</div>

	<h2 class="text-2xl font-extrabold">
		{current ? (current.supplier_name ? t('inv.pur.from', { name: current.supplier_name }) : t('inv.pur.title')) : t('inv.pur.new')}
		{#if current?.order_number}<span class="block text-base font-semibold text-slate">{t('inv.pur.for_order', { number: current.order_number })}</span>{/if}
	</h2>

	{#if fromAi && status === 'draft'}
		<p class="flex items-start gap-2 rounded-xl bg-accent-100 p-3 text-sm font-semibold text-accent-txt ring-1 ring-accent-200">
			<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d="M10 1.5l1.6 4.4 4.4 1.6-4.4 1.6L10 13.5l-1.6-4.4L4 7.5l4.4-1.6L10 1.5Zm5 10 .8 2.2 2.2.8-2.2.8L15 17.5l-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" /></svg>
			<span>
				{t('inv.pur.ai_check')}
				{#if unmatched}<span class="block font-normal">{unmatched === 1 ? t('inv.pur.ai_unmatched_one') : t('inv.pur.ai_unmatched', { n: unmatched })}</span>{/if}
			</span>
		</p>
	{/if}

	{#if saved}<Notice kind="success">{saved}</Notice>{/if}
	{#if problem}<Notice kind="danger">{problem}</Notice>{/if}

	{#if result}
		<section id="pur-result" class="flex flex-col gap-2 rounded-2xl bg-success-100 p-4 text-success sm:p-5" aria-live="polite">
			<h3 class="font-extrabold">{t('inv.pur.posted_done')}</h3>
			{#if !result.cost_changes.length && !result.item_cost_changes.length}
				<p class="text-sm">{t('inv.pur.same_prices')}</p>
			{/if}
			{#each result.cost_changes as c (c.stock_item)}
				<p class="text-sm font-semibold text-ink">{changeWords(c)}</p>
			{/each}
			{#each result.item_cost_changes as c (c.item)}
				<p class="text-sm text-ink">{t('inv.pur.item_cost', { name: c.item, new: rupees(c.new_paise), old: rupees(c.old_paise) })}</p>
			{/each}
		</section>
	{/if}

	{#if editable}
		<form class="flex flex-col gap-5" oninput={() => (dirty = true)} onchange={() => (dirty = true)} onsubmit={(e) => (e.preventDefault(), onSave())} novalidate>
			<div class="grid grid-cols-1 gap-4 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:grid-cols-3 sm:p-5">
				<div class="sm:col-span-3">
					<Field id="pur-supplier" label={t('inv.f.supplier')} optional={t('common.optional')} error={fields.supplier}>
						<select id="pur-supplier" class="input" bind:value={supplier}>
							<option value="">{t('inv.pur.no_supplier')}</option>
							{#each data.suppliers.filter((s) => s.is_active !== false || s.id === supplier) as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
						</select>
					</Field>
					{#if printedSupplier && !supplier}<p class="mt-1.5 text-sm text-warning">{t('inv.pur.ai_supplier', { name: printedSupplier })}</p>{/if}
				</div>
				<Field id="pur-number" label={t('inv.pur.number')} optional={t('common.optional')} error={fields.invoice_number}>
					<input id="pur-number" class="input" maxlength="40" autocomplete="off" bind:value={invoiceNumber} aria-invalid={fields.invoice_number ? 'true' : undefined} />
				</Field>
				<Field id="pur-date" label={t('inv.pur.date')} error={fields.invoice_date}>
					<input id="pur-date" type="date" class="input tabular" max={today()} bind:value={invoiceDate} aria-invalid={fields.invoice_date ? 'true' : undefined} />
				</Field>
				<Field id="pur-note" label={t('inv.sup.note')} optional={t('common.optional')} error={fields.note}>
					<input id="pur-note" class="input" maxlength="300" bind:value={note} />
				</Field>
			</div>

			<section aria-labelledby="pur-lines">
				<h3 id="pur-lines" class="mb-1 text-lg font-extrabold">{t('inv.pur.lines')}</h3>
				<p class="mb-3 text-sm text-slate">{t('inv.pur.lines_hint')}</p>
				{#if fields.lines}<div class="mb-3"><Notice kind="danger">{fields.lines}</Notice></div>{/if}
				<ul class="flex flex-col gap-3">
					{#each lines as l, i (l.key)}
						{@const item = data.item(l.stock_item)}
						{@const price = linePrice(l)}
						<li class="rounded-2xl bg-paper p-4 ring-1 {lineErrors[l.key] ? 'ring-danger/50' : !l.stock_item && l.printed ? 'ring-warning/60' : 'ring-rule'}">
							<div class="mb-3 flex items-end gap-2">
								<div class="min-w-0 flex-1">
									<label for="pl-item-{l.key}" class="mb-1.5 block text-sm font-semibold text-ink-2">
										{t('inv.pur.item', { n: i + 1 })}
										{#if l.printed}<span class="font-normal text-slate">· {t('inv.pur.printed', { name: l.printed })}</span>{/if}
									</label>
									<select id="pl-item-{l.key}" class="input" bind:value={l.stock_item} aria-invalid={lineErrors[l.key] && !l.stock_item ? 'true' : undefined}>
										<option value="">{t('inv.pur.choose_item')}</option>
										{#each options as g (g.name)}
											<optgroup label={g.name || t('inv.stock.other')}>
												{#each g.rows as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
											</optgroup>
										{/each}
									</select>
								</div>
								<button
									type="button"
									class="grid size-11 shrink-0 place-items-center rounded-lg text-slate ring-1 ring-rule-2 hover:bg-danger-100 hover:text-danger"
									aria-label={t('inv.pur.remove', { n: i + 1 })}
									onclick={() => removeLine(l.key)}
								>
									<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg>
								</button>
							</div>
							<div class="grid grid-cols-3 gap-2">
								<div>
									<label for="pl-qty-{l.key}" class="mb-1.5 block text-xs font-semibold text-ink-2">{item ? t('inv.pur.qty_unit', { unit: unitName(item.unit ?? '') }) : t('inv.pur.qty')}</label>
									<input id="pl-qty-{l.key}" class="input px-2.5 tabular" inputmode="decimal" autocomplete="off" bind:value={l.qty} />
								</div>
								<div>
									<label for="pl-amt-{l.key}" class="mb-1.5 block text-xs font-semibold text-ink-2">{t('inv.pur.amount')}</label>
									<input id="pl-amt-{l.key}" class="input px-2.5 tabular" inputmode="decimal" autocomplete="off" bind:value={l.amount} />
								</div>
								<div>
									<label for="pl-gst-{l.key}" class="mb-1.5 block text-xs font-semibold text-ink-2">{t('inv.pur.gst_in')}</label>
									<input id="pl-gst-{l.key}" class="input px-2.5 tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={l.gst} />
								</div>
							</div>
							{#if price}
								<p class="mt-2 text-sm text-slate">
									<span class="font-semibold text-ink tabular">{price.now}</span>
									{#if price.was}
										<span class="font-semibold {price.up ? 'text-warning' : 'text-success'}">· {t(price.up ? 'inv.pur.was_up' : 'inv.pur.was_down', { price: price.was })}</span>
									{/if}
								</p>
							{/if}
							{#if lineErrors[l.key]}<p class="mt-2 text-sm text-danger" role="alert">{lineErrors[l.key]}</p>{/if}
						</li>
					{/each}
				</ul>
				<div class="mt-3"><Button variant="secondary" onclick={addLineAndFocus}>{t('inv.pur.add_line')}</Button></div>
			</section>

			<div class="flex flex-wrap items-center gap-3 text-sm">
				<input bind:this={photoInput} type="file" accept="image/*,application/pdf" class="sr-only" tabindex="-1" aria-hidden="true" onchange={onPhoto} />
				<Button variant="ghost" loading={busy === 'attach'} onclick={() => photoInput?.click()}>
					{current?.invoice_url || pendingPhoto ? t('inv.pur.photo_replace') : t('inv.pur.photo_add')}
				</Button>
				{#if pendingPhoto}<span class="text-slate">{t('inv.pur.photo_pending', { name: pendingPhoto.name })}</span>{/if}
				{#if current?.invoice_url}<a class="font-semibold underline underline-offset-4" href={current.invoice_url} target="_blank" rel="noopener noreferrer">{t('inv.pur.photo_see')}</a>{/if}
			</div>

			<!-- Totals and the two actions stay in reach while scrolling a long invoice. Right padding clears the round Ask button on phones. -->
			<div class="sticky bottom-3 z-20 rounded-2xl bg-ink p-3 pr-16 text-paper shadow-2xl sm:p-4 sm:pr-4">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<dl class="flex gap-4 text-sm">
						<div><dt class="text-on-dark-mute">{t('inv.pur.subtotal')}</dt><dd class="font-bold tabular">{rupees(subtotal)}</dd></div>
						<div><dt class="text-on-dark-mute">{t('inv.pur.gst')}</dt><dd class="font-bold tabular">{rupees(gstTotal)}</dd></div>
						<div><dt class="text-on-dark-mute">{t('inv.pur.total')}</dt><dd class="text-lg font-extrabold tabular">{rupees(subtotal + gstTotal)}</dd></div>
					</dl>
					<div class="flex gap-2">
						<button
							type="submit"
							class="inline-flex min-h-11 items-center gap-2 rounded-lg px-4 text-sm font-bold text-paper ring-1 ring-dark-edge transition hover:bg-band disabled:opacity-50"
							disabled={!!busy}
						>
							{#if busy === 'save'}<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
							{t('inv.pur.save')}
						</button>
						<button
							type="button"
							class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 text-sm font-bold text-ink transition hover:bg-accent-100 disabled:opacity-50"
							disabled={!!busy}
							onclick={onPost}
						>
							{#if busy === 'post'}<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
							{t('inv.pur.post')}
						</button>
					</div>
				</div>
				<p class="mt-2 text-xs text-on-dark-mute">{t('inv.pur.post_hint')}</p>
			</div>
		</form>
	{:else if current}
		<div class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
			<dl class="mb-4 grid grid-cols-2 gap-x-4 gap-y-3 text-sm sm:grid-cols-4">
				<div><dt class="text-xs text-slate">{t('inv.pur.number')}</dt><dd class="font-semibold">{current.invoice_number || '—'}</dd></div>
				<div><dt class="text-xs text-slate">{t('inv.pur.date')}</dt><dd class="font-semibold">{dateLabel(current.invoice_date, { day: 'numeric', month: 'short', year: 'numeric' })}</dd></div>
				<div><dt class="text-xs text-slate">{t('inv.pur.where')}</dt><dd class="font-semibold">{current.location_name}</dd></div>
				{#if current.posted_at}<div><dt class="text-xs text-slate">{t('inv.pur.posted_at')}</dt><dd class="font-semibold">{formatDateTime(current.posted_at)}</dd></div>{/if}
			</dl>
			<ul class="divide-y divide-rule">
				{#each current.lines as l, i (i)}
					<li class="flex items-start justify-between gap-3 py-2.5 text-sm">
						<span class="min-w-0">
							<span class="block font-bold">{l.stock_item_name} · <span class="tabular">{qty(l.qty, l.unit)}</span></span>
							<span class="block text-slate">{l.qty ? perUnit(l.amount_paise / l.qty, l.unit) : ''}{l.gst_paise ? ` · ${t('inv.pur.gst_line', { amount: rupees(l.gst_paise) })}` : ''}</span>
						</span>
						<span class="shrink-0 font-bold tabular">{rupees(l.amount_paise)}</span>
					</li>
				{/each}
			</ul>
			<dl class="mt-3 flex flex-wrap justify-end gap-x-6 gap-y-1 border-t border-rule pt-3 text-sm">
				<div class="flex gap-2"><dt class="text-slate">{t('inv.pur.subtotal')}</dt><dd class="font-bold tabular">{rupees(current.subtotal_paise)}</dd></div>
				<div class="flex gap-2"><dt class="text-slate">{t('inv.pur.gst')}</dt><dd class="font-bold tabular">{rupees(current.gst_paise)}</dd></div>
				<div class="flex gap-2"><dt class="text-slate">{t('inv.pur.total')}</dt><dd class="font-extrabold tabular">{rupees(current.total_paise)}</dd></div>
			</dl>
			{#if current.note}<p class="mt-3 text-sm text-ink-2">{current.note}</p>{/if}
			{#if current.status === 'reversed'}
				<p class="mt-3 rounded-xl bg-wash p-3 text-sm">{t('inv.pur.reversed_why', { date: formatDateTime(current.reversed_at), reason: current.reverse_reason })}</p>
			{/if}
			<div class="mt-4 flex flex-wrap items-center gap-3 text-sm">
				{#if current.invoice_url}<a class="font-semibold underline underline-offset-4" href={current.invoice_url} target="_blank" rel="noopener noreferrer">{t('inv.pur.photo_see')}</a>{/if}
				{#if canManage}
					<input bind:this={photoInput} type="file" accept="image/*,application/pdf" class="sr-only" tabindex="-1" aria-hidden="true" onchange={onPhoto} />
					<Button variant="ghost" loading={busy === 'attach'} onclick={() => photoInput?.click()}>{current.invoice_url ? t('inv.pur.photo_replace') : t('inv.pur.photo_add')}</Button>
				{/if}
			</div>
		</div>

		{#if current.status === 'posted' && canApprove}
			{#if reversing}
				<form class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-danger/40 sm:p-5" onsubmit={onReverse} novalidate>
					<h3 class="font-extrabold">{t('inv.pur.reverse_title')}</h3>
					<p class="text-sm text-slate">{t('inv.pur.reverse_intro')}</p>
					<Field id="pur-reason" label={t('inv.pur.reason')} error={reasonError}>
						<input id="pur-reason" class="input" maxlength="200" bind:value={reason} aria-invalid={reasonError ? 'true' : undefined} />
					</Field>
					<div class="flex flex-wrap justify-end gap-2">
						<Button variant="ghost" onclick={() => (reversing = false)}>{t('common.cancel')}</Button>
						<Button type="submit" variant="danger" loading={busy === 'reverse'}>{t('inv.pur.reverse_yes')}</Button>
					</div>
				</form>
			{:else}
				<div><Button variant="danger" onclick={() => ((reversing = true), (reason = ''), (reasonError = ''))}>{t('inv.pur.reverse')}</Button></div>
			{/if}
		{/if}
	{:else}
		<Notice kind="warning">{t('inv.not_allowed')}</Notice>
	{/if}
</div>
