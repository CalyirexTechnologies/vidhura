<script lang="ts">
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { dateLabel, groupBy, KINDS, readPaise, today, UNITS, unitName } from '../inventory/inventory.ts';
	import { categoryLabel, mainLabel, MAINS } from '../money/money.ts';
	import { DROP, NEW_ITEM, NEW_SUPPLIER, TO_EXPENSE, type Bill, type BillDesk, type Line } from './bills.svelte.ts';

	// A bill filed as a stock purchase: supplier, invoice number and date, and each line matched to a stock item
	// (or a new one, left out, or moved to expenses). "Save to stock" saves it and, when ticked, adds it to stock.
	let { bill, desk, onsaved }: { bill: Bill; desk: BillDesk; onsaved: (bill: Bill) => void } = $props();

	const data = $derived(desk.stock);
	const p = $derived(`b${bill.id}`);
	const options = $derived(groupBy(data.active, (i) => i.group ?? ''));
	const suppliers = $derived(data.suppliers.filter((s) => s.is_active !== false || s.id === bill.supplier));
	const groups = $derived(MAINS.map((main) => ({ main, items: desk.activeCategories.filter((c) => c.main === main) })).filter((g) => g.items.length));

	const cash = (text: string) => {
		const n = readPaise(text);
		return n === null || Number.isNaN(n) ? 0 : n;
	};
	const sum = (lines: Line[], key: 'amount' | 'gst') => lines.reduce((s, l) => s + cash(l[key]), 0);

	const kept = $derived(bill.lines.filter((l) => l.choice !== DROP && l.choice !== TO_EXPENSE));
	const moved = $derived(bill.lines.filter((l) => l.choice === TO_EXPENSE));
	const subtotal = $derived(sum(kept, 'amount'));
	const gstTotal = $derived(sum(kept, 'gst'));
	const movedTotal = $derived(sum(moved, 'amount') + sum(moved, 'gst'));
	const allLines = $derived(sum(bill.lines, 'amount') + sum(bill.lines, 'gst'));
	const printedTotal = $derived(bill.read?.total_paise ?? 0);
	const mismatch = $derived(printedTotal > 0 && allLines > 0 && Math.abs(allLines - printedTotal) > 100);
	const saving = $derived(bill.status === 'saving');

	function unitFor(l: Line): string {
		if (l.choice === NEW_ITEM) return unitName(l.newUnit);
		const unit = data.item(l.choice)?.unit;
		return unit ? unitName(unit) : '';
	}

	function tone(l: Line): string {
		if (l.error) return 'bg-paper ring-danger/50';
		if (!l.choice) return 'bg-warning-100/50 ring-warning/50';
		if (l.choice === DROP) return 'bg-wash ring-rule';
		if (l.choice === TO_EXPENSE) return 'bg-info-100/50 ring-info/30';
		return 'bg-paper ring-rule';
	}

	function removeLine(key: number) {
		bill.lines = bill.lines.filter((l) => l.key !== key);
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		await desk.savePurchase(bill);
		if (bill.status === 'saved') onsaved(bill);
	}
</script>

<form class="flex flex-col gap-4 [&_.input]:min-h-11" onsubmit={save} novalidate>
	{#if bill.duplicate}
		<Notice kind="danger">
			<span class="block font-bold">{t('bills.badge.already')}</span>
			{bill.duplicate.date
				? t('bills.pur.already_on', { number: bill.duplicate.number, date: dateLabel(bill.duplicate.date, { day: 'numeric', month: 'short', year: 'numeric' }) })
				: t('bills.pur.already', { number: bill.duplicate.number })}
		</Notice>
	{/if}

	<div class="flex flex-col gap-1.5">
		<Field id="{p}-supplier" label={t('bills.pur.supplier')} error={bill.fields.supplier}>
			<select id="{p}-supplier" class="input" bind:value={bill.supplier} disabled={saving}>
				<option value="">{t('bills.pur.no_supplier')}</option>
				{#each suppliers as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
				<option value={NEW_SUPPLIER}>{bill.printedSupplier ? t('bills.pur.new_supplier_named', { name: bill.printedSupplier }) : t('bills.pur.new_supplier')}</option>
			</select>
		</Field>
		{#if !bill.supplier && bill.printedSupplier}
			<p class="text-sm text-warning">{t('bills.pur.printed_supplier', { name: bill.printedSupplier })}</p>
		{/if}
	</div>

	{#if bill.supplier === NEW_SUPPLIER}
		<div class="grid gap-3 rounded-xl bg-wash p-3 sm:grid-cols-2">
			<Field id="{p}-sup-name" label={t('bills.pur.supplier_name')} error={bill.fields.supplier_name}>
				<input id="{p}-sup-name" class="input" maxlength="120" autocomplete="off" bind:value={bill.newSupplierName} aria-invalid={bill.fields.supplier_name ? 'true' : undefined} />
			</Field>
			<Field id="{p}-sup-gstin" label={t('bills.pur.supplier_gstin')} optional={t('common.optional')} error={bill.fields.supplier_gstin}>
				<input id="{p}-sup-gstin" class="input uppercase tabular" maxlength="15" autocomplete="off" bind:value={bill.newSupplierGstin} />
			</Field>
			<p class="text-sm text-slate sm:col-span-2">{t('bills.pur.supplier_new_hint')}</p>
		</div>
	{/if}

	<div class="grid grid-cols-2 items-end gap-3">
		<Field id="{p}-number" label={t('bills.pur.number')} optional={t('common.optional')} error={bill.fields.invoice_number}>
			<input id="{p}-number" class="input" maxlength="40" autocomplete="off" bind:value={bill.invoiceNumber} aria-invalid={bill.fields.invoice_number || bill.duplicate ? 'true' : undefined} />
		</Field>
		<Field id="{p}-date" label={t('bills.pur.date')} error={bill.fields.invoice_date}>
			<input id="{p}-date" type="date" class="input tabular" max={today()} bind:value={bill.invoiceDate} aria-invalid={bill.fields.invoice_date ? 'true' : undefined} />
		</Field>
	</div>

	<section aria-labelledby="{p}-lines" class="flex flex-col gap-3">
		<div>
			<h3 id="{p}-lines" class="font-extrabold">{t('bills.pur.lines')}</h3>
			<p class="text-sm text-slate">{t('bills.pur.lines_hint')}</p>
		</div>
		{#if bill.fields.lines}<Notice kind="danger">{bill.fields.lines}</Notice>{/if}
		<ul class="flex flex-col gap-2.5">
			{#each bill.lines as l, i (l.key)}
				{@const unit = unitFor(l)}
				<li class="rounded-xl p-3 ring-1 {tone(l)}">
					<div class="flex items-end gap-2">
						<div class="min-w-0 flex-1">
							<label for="{p}-l{l.key}" class="mb-1.5 block text-sm font-semibold text-ink-2">
								{t('bills.pur.line', { n: i + 1 })}
								{#if l.printed}<span class="block truncate font-normal text-slate" title={l.printed}>{t('bills.pur.printed', { name: l.printed })}</span>{/if}
							</label>
							<select id="{p}-l{l.key}" class="input" bind:value={l.choice} disabled={saving} aria-invalid={l.error && !l.choice ? 'true' : undefined}>
								<option value="">{t('bills.pur.choose')}</option>
								{#each options as g (g.name)}
									<optgroup label={g.name || t('inv.stock.other')}>
										{#each g.rows as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
									</optgroup>
								{/each}
								<optgroup label={t('bills.pur.other_choices')}>
									<option value={NEW_ITEM}>{t('bills.pur.opt_new')}</option>
									{#if desk.canExpense}<option value={TO_EXPENSE}>{t('bills.pur.opt_expense')}</option>{/if}
									<option value={DROP}>{t('bills.pur.opt_drop')}</option>
								</optgroup>
							</select>
						</div>
						{#if !l.printed}
							<button
								type="button"
								class="grid size-11 shrink-0 place-items-center rounded-lg text-slate ring-1 ring-rule-2 hover:bg-danger-100 hover:text-danger"
								aria-label={t('bills.pur.remove_line', { n: i + 1 })}
								onclick={() => removeLine(l.key)}
							>
								<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg>
							</button>
						{/if}
					</div>

					{#if l.choice === NEW_ITEM}
						<div class="mt-3 grid grid-cols-2 gap-2 rounded-lg bg-wash p-2.5">
							<div class="col-span-2">
								<label for="{p}-l{l.key}-name" class="mb-1.5 block text-xs font-semibold text-ink-2">{t('bills.pur.new_name')}</label>
								<input id="{p}-l{l.key}-name" class="input" maxlength="80" autocomplete="off" bind:value={l.newName} />
							</div>
							<div>
								<label for="{p}-l{l.key}-unit" class="mb-1.5 block text-xs font-semibold text-ink-2">{t('bills.pur.new_unit')}</label>
								<select id="{p}-l{l.key}-unit" class="input px-2.5" bind:value={l.newUnit}>
									{#each UNITS as u (u)}<option value={u}>{unitName(u)}</option>{/each}
								</select>
							</div>
							<div>
								<label for="{p}-l{l.key}-kind" class="mb-1.5 block text-xs font-semibold text-ink-2">{t('bills.pur.new_kind')}</label>
								<select id="{p}-l{l.key}-kind" class="input px-2.5" bind:value={l.newKind}>
									{#each KINDS as k (k)}<option value={k}>{t(`inv.kind.${k}`)}</option>{/each}
								</select>
							</div>
							<p class="col-span-2 text-xs text-slate">{t('bills.pur.new_hint')}</p>
						</div>
					{/if}

					{#if l.choice === DROP}
						<p class="mt-2 text-sm text-slate">{t('bills.pur.dropped', { amount: rupees(cash(l.amount) + cash(l.gst)) })}</p>
					{:else}
						<div class="mt-3 grid gap-2 {l.choice === TO_EXPENSE ? 'grid-cols-2' : 'grid-cols-3'}">
							{#if l.choice !== TO_EXPENSE}
								<div class="min-w-0">
									<label for="{p}-l{l.key}-qty" class="mb-1.5 block truncate text-xs font-semibold text-ink-2">{unit ? t('bills.pur.qty_unit', { unit }) : t('bills.pur.qty')}</label>
									<input id="{p}-l{l.key}-qty" class="input px-2.5 tabular" inputmode="decimal" autocomplete="off" bind:value={l.qty} />
								</div>
							{/if}
							<div class="min-w-0">
								<label for="{p}-l{l.key}-amt" class="mb-1.5 block truncate text-xs font-semibold text-ink-2">{t('bills.pur.amount')}</label>
								<input id="{p}-l{l.key}-amt" class="input px-2.5 tabular" inputmode="decimal" autocomplete="off" bind:value={l.amount} />
							</div>
							<div class="min-w-0">
								<label for="{p}-l{l.key}-gst" class="mb-1.5 block truncate text-xs font-semibold text-ink-2">{t('bills.pur.gst')}</label>
								<input id="{p}-l{l.key}-gst" class="input px-2.5 tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={l.gst} />
							</div>
						</div>
						{#if l.choice === TO_EXPENSE}<p class="mt-2 text-sm text-info">{t('bills.pur.to_expense')}</p>{/if}
					{/if}
					{#if l.error}<p class="mt-2 text-sm text-danger" role="alert">{l.error}</p>{/if}
				</li>
			{/each}
		</ul>
		<div><Button variant="secondary" class="min-h-11" onclick={() => desk.addLine(bill)}>{t('bills.pur.add_line')}</Button></div>
	</section>

	{#if moved.length}
		<div class="flex flex-col gap-3 rounded-xl bg-info-100/60 p-3 ring-1 ring-info/20">
			<div>
				<p class="font-bold">{t('bills.pur.expense_part')}</p>
				<p class="text-sm text-slate">{t('bills.pur.expense_part_hint', { amount: rupees(movedTotal) })}</p>
			</div>
			<Field id="{p}-line-cat" label={t('bills.pur.expense_cat')} error={bill.fields.line_category}>
				<select id="{p}-line-cat" class="input" bind:value={bill.lineCategory}>
					<option value="" disabled>{t('bills.exp.pick_category')}</option>
					{#each groups as g (g.main)}
						<optgroup label={mainLabel(g.main)}>
							{#each g.items as c (c.id)}<option value={c.id}>{categoryLabel(c.name, c.main)}</option>{/each}
						</optgroup>
					{/each}
				</select>
			</Field>
		</div>
	{/if}

	<dl class="grid grid-cols-3 gap-2 rounded-xl bg-wash p-3 text-sm">
		<div class="min-w-0"><dt class="text-slate">{t('bills.pur.subtotal')}</dt><dd class="font-bold tabular">{rupees(subtotal)}</dd></div>
		<div class="min-w-0"><dt class="text-slate">{t('bills.pur.gst_total')}</dt><dd class="font-bold tabular">{rupees(gstTotal)}</dd></div>
		<div class="min-w-0"><dt class="text-slate">{t('bills.pur.total')}</dt><dd class="font-extrabold tabular">{rupees(subtotal + gstTotal)}</dd></div>
	</dl>
	{#if mismatch}
		<Notice kind="warning">{t('bills.pur.mismatch', { lines: rupees(allLines), bill: rupees(printedTotal) })}</Notice>
	{/if}

	<Field id="{p}-note" label={t('bills.pur.note')} optional={t('common.optional')} error={bill.fields.note}>
		<input id="{p}-note" class="input" maxlength="300" bind:value={bill.purchaseNote} />
	</Field>

	<label class="flex cursor-pointer items-start gap-3 rounded-xl bg-paper p-3 ring-1 ring-rule">
		<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={bill.postNow} />
		<span>
			<span class="block font-bold">{t('bills.pur.post_now')}</span>
			<span class="block text-sm text-slate">{bill.postNow ? t('bills.pur.post_now_hint') : t('bills.pur.post_later_hint')}</span>
		</span>
	</label>

	{#if bill.problem}<Notice kind="danger">{bill.problem}</Notice>{/if}

	<div class="flex flex-wrap-reverse items-center justify-between gap-2 pr-16 sm:pr-0">
		<Button variant="ghost" class="min-h-11" disabled={saving} onclick={() => desk.remove(bill)}>{bill.duplicate ? t('bills.remove_copy') : t('bills.remove')}</Button>
		<Button type="submit" class="min-h-12 flex-1 sm:flex-none" loading={saving} disabled={!!bill.duplicate || !desk.canStock}>{t('bills.pur.save')}</Button>
	</div>
</form>
