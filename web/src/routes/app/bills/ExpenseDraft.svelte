<script lang="ts">
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { dateLabel } from '../inventory/inventory.ts';
	import { categoryLabel, mainLabel, MAINS, PAID_BY, today } from '../money/money.ts';
	import type { Bill, BillDesk } from './bills.svelte.ts';

	// A bill filed as an expense: group and category, date, amount and GST, who was paid. "Save expense" saves it
	// with the bill attached. The words match the Add expense form on the Expenses screen.
	let { bill, desk, onsaved }: { bill: Bill; desk: BillDesk; onsaved: (bill: Bill) => void } = $props();

	const p = $derived(`b${bill.id}`);
	const groups = $derived(MAINS.map((main) => ({ main, items: desk.activeCategories.filter((c) => c.main === main) })).filter((g) => g.items.length));
	const saving = $derived(bill.status === 'saving');
	let moreOpen = $state(false);

	async function save(event: SubmitEvent) {
		event.preventDefault();
		await desk.saveExpense(bill);
		if (bill.fields.vendor_gstin || bill.fields.bill_number) moreOpen = true;
		if (bill.status === 'saved') onsaved(bill);
	}
</script>

<form class="flex flex-col gap-4 [&_.input]:min-h-11" onsubmit={save} novalidate>
	{#if bill.expenseDup}
		<Notice kind="warning">
			{t('bills.exp.maybe_dupe', {
				number: bill.expenseDup.number,
				amount: rupees(bill.expenseDup.amount),
				date: dateLabel(bill.expenseDup.date, { day: 'numeric', month: 'short' })
			})}
		</Notice>
	{/if}

	<div class="grid grid-cols-2 items-end gap-3">
		<Field id="{p}-amount" label={t('money.f.amount')} error={bill.fields.amount_paise}>
			<input id="{p}-amount" class="input tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={bill.amount} aria-invalid={bill.fields.amount_paise ? 'true' : undefined} />
		</Field>
		<Field id="{p}-gst" label={t('money.f.gst')} optional={t('common.optional')} error={bill.fields.gst_paise}>
			<input id="{p}-gst" class="input tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={bill.gst} aria-invalid={bill.fields.gst_paise ? 'true' : undefined} />
		</Field>
	</div>

	<Field id="{p}-category" label={t('money.f.category')} error={bill.fields.category || desk.categoriesError}>
		<select id="{p}-category" class="input" bind:value={bill.category} aria-invalid={bill.fields.category ? 'true' : undefined}>
			<option value="" disabled>{t('money.f.pick_category')}</option>
			{#each groups as g (g.main)}
				<optgroup label={mainLabel(g.main)}>
					{#each g.items as c (c.id)}<option value={c.id}>{categoryLabel(c.name, c.main)}</option>{/each}
				</optgroup>
			{/each}
		</select>
	</Field>

	<div class="grid grid-cols-2 items-end gap-3">
		<Field id="{p}-date" label={t('money.f.date')} error={bill.fields.spent_on}>
			<input id="{p}-date" type="date" class="input tabular" max={today()} bind:value={bill.spentOn} />
		</Field>
		<Field id="{p}-paid-by" label={t('money.f.paid_by')} error={bill.fields.paid_by}>
			<select id="{p}-paid-by" class="input" bind:value={bill.paidBy}>
				{#each PAID_BY as by (by)}<option value={by}>{t(`money.paid.${by}`)}</option>{/each}
			</select>
		</Field>
	</div>

	<Field id="{p}-vendor" label={t('money.f.vendor')} optional={t('common.optional')} error={bill.fields.vendor}>
		<input id="{p}-vendor" class="input" maxlength="120" autocomplete="off" placeholder={t('money.f.vendor_hint')} bind:value={bill.vendor} />
	</Field>

	<Field id="{p}-note" label={t('money.f.note')} optional={t('common.optional')} error={bill.fields.note}>
		<input id="{p}-note" class="input" maxlength="300" bind:value={bill.note} />
	</Field>

	<details class="rounded-xl bg-wash px-3 py-2" bind:open={moreOpen}>
		<summary class="flex min-h-11 cursor-pointer items-center text-sm font-bold text-ink-2">{t('money.f.gst_details')}</summary>
		<div class="mt-2 mb-1 grid gap-3 sm:grid-cols-2">
			<Field id="{p}-gstin" label={t('money.f.gstin')} optional={t('common.optional')} error={bill.fields.vendor_gstin}>
				<input id="{p}-gstin" class="input uppercase tabular" maxlength="15" autocomplete="off" bind:value={bill.vendorGstin} />
			</Field>
			<Field id="{p}-bill-no" label={t('money.f.bill_number')} optional={t('common.optional')} error={bill.fields.bill_number}>
				<input id="{p}-bill-no" class="input" maxlength="40" autocomplete="off" bind:value={bill.billNumber} />
			</Field>
		</div>
	</details>

	{#if !desk.canApprove && desk.canExpense}<p class="text-sm text-slate">{t('bills.exp.pending_note')}</p>{/if}
	{#if bill.problem}<Notice kind="danger">{bill.problem}</Notice>{/if}

	<div class="flex flex-wrap-reverse items-center justify-between gap-2 pr-16 sm:pr-0">
		<Button variant="ghost" class="min-h-11" disabled={saving} onclick={() => desk.remove(bill)}>{t('bills.remove')}</Button>
		<Button type="submit" class="min-h-12 flex-1 sm:flex-none" loading={saving} disabled={!desk.canExpense || !desk.activeCategories.length}>{t('bills.exp.save')}</Button>
	</div>
</form>
