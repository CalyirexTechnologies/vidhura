<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import {
		dateLabel,
		deliveryDays,
		deliveryDaysText,
		METHODS,
		nextDelivery,
		nextDeliveryText,
		paiseInput,
		readNumber,
		readPaise,
		run,
		sayProblem,
		timeLabel,
		weekdayShort,
		WEEKDAYS,
		type Balance,
		type PayMethod,
		type Supplier,
		type SupplierEntry
	} from './inventory.ts';
	import type { StockData } from './stock.svelte.ts';

	// One supplier: what is owed and since when, the ledger, paying them, and their details.
	// `start` opens straight on the form (from "Add their WhatsApp number") or on paying.
	type Mode = 'view' | 'edit' | 'pay';
	let {
		open = $bindable(false),
		supplierId,
		balance,
		data,
		start = 'view',
		onsaved,
		onpaid
	}: {
		open?: boolean;
		supplierId: string | null;
		balance: Balance | null;
		data: StockData;
		start?: Mode;
		onsaved?: (supplier: Supplier) => void;
		onpaid?: () => void;
	} = $props();

	type Draft = {
		name: string;
		phone: string;
		credit_days: string;
		lead_days: string;
		gstin: string;
		upi_id: string;
		min_order: string;
		note: string;
		is_active: boolean;
		delivery_days: number[];
		cutoff: string;
	};

	const canManage = $derived(app.can('inventory.stock.manage'));
	const supplier = $derived(data.supplier(supplierId));
	const isNew = $derived(!supplierId);

	let mode = $state<Mode>('view');
	let draft = $state<Draft>(blank());
	let fields = $state<FieldErrors>({});
	let problem = $state('');
	let saving = $state(false);
	let done = $state('');

	let entries = $state<SupplierEntry[]>([]);
	let ledgerState = $state<'loading' | 'ready' | 'error'>('loading');
	let ledgerProblem = $state('');

	let pay = $state({ amount: '', method: 'upi' as PayMethod, reference: '', note: '' });

	function blank(): Draft {
		return { name: '', phone: '', credit_days: '0', lead_days: '1', gstin: '', upi_id: '', min_order: '', note: '', is_active: true, delivery_days: [], cutoff: '' };
	}

	function fromSupplier(s: Supplier): Draft {
		return {
			name: s.name,
			phone: s.phone ?? '',
			credit_days: String(s.credit_days ?? 0),
			lead_days: String(s.lead_days ?? 1),
			gstin: s.gstin ?? '',
			upi_id: s.upi_id ?? '',
			min_order: s.min_order_paise ? paiseInput(s.min_order_paise) : '',
			note: s.note ?? '',
			is_active: s.is_active !== false,
			delivery_days: deliveryDays(s),
			cutoff: (s.order_cutoff ?? '').slice(0, 5)
		};
	}

	async function loadLedger(id: string) {
		ledgerState = 'loading';
		const res = await run(api.GET('/api/inventory/suppliers/{id}/ledger/', { params: { path: { id } } }));
		if (id !== supplierId) return;
		if (res.data) {
			entries = res.data;
			ledgerState = 'ready';
		} else {
			ledgerProblem = sayProblem(res.problem);
			ledgerState = 'error';
		}
	}

	function go(next: Mode) {
		fields = {};
		problem = '';
		if (next === 'edit') draft = supplier ? fromSupplier(supplier) : blank();
		if (next === 'pay') pay = { amount: balance && balance.balance_paise > 0 ? paiseInput(balance.balance_paise) : '', method: 'upi', reference: '', note: '' };
		mode = next;
	}

	$effect(() => {
		if (!open) return;
		const id = supplierId;
		const first = start;
		untrack(async () => {
			done = '';
			entries = [];
			fields = {};
			problem = '';
			mode = 'view';
			if (id) loadLedger(id);
			await data.loadSuppliers();
			go(id ? first : 'edit');
			if (first === 'edit') {
				await tick();
				document.getElementById('sup-phone')?.focus();
			}
		});
	});

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const errors: FieldErrors = {};
		if (!draft.name.trim()) errors.name = t('inv.f.name_needed');
		const credit = readNumber(draft.credit_days);
		const lead = readNumber(draft.lead_days);
		const min = readPaise(draft.min_order);
		if (credit !== null && (Number.isNaN(credit) || credit < 0 || !Number.isInteger(credit))) errors.credit_days = t('inv.f.whole_days');
		if (lead !== null && (Number.isNaN(lead) || lead < 0 || !Number.isInteger(lead))) errors.lead_days = t('inv.f.whole_days');
		if (min !== null && (Number.isNaN(min) || min < 0)) errors.min_order_paise = t('inv.f.number');
		const digits = draft.phone.replace(/\D/g, '');
		if (draft.phone.trim() && (digits.length < 10 || digits.length > 15)) errors.phone = t('inv.sup.phone_bad');
		if (draft.cutoff && !/^\d{2}:\d{2}$/.test(draft.cutoff)) errors.order_cutoff = t('inv.del.cutoff_bad');
		fields = errors;
		if (Object.keys(errors).length) return;
		const body = {
			name: draft.name.trim(),
			phone: draft.phone.trim(),
			credit_days: credit ?? 0,
			lead_days: lead ?? 1,
			gstin: draft.gstin.trim().toUpperCase(),
			upi_id: draft.upi_id.trim(),
			min_order_paise: min ?? 0,
			note: draft.note.trim(),
			is_active: draft.is_active,
			delivery_days: [...draft.delivery_days].sort((a, b) => a - b),
			order_cutoff: draft.cutoff || null
		};
		saving = true;
		problem = '';
		const res = supplierId
			? await run(api.PATCH('/api/inventory/suppliers/{id}/', { params: { path: { id: supplierId } }, body }))
			: await run(api.POST('/api/inventory/suppliers/', { body }));
		saving = false;
		if (!res.data) {
			fields = res.problem.fields;
			problem = res.problem.message || (Object.keys(fields).length ? t('inv.f.check') : t('common.error'));
			return;
		}
		data.putSupplier(res.data);
		onsaved?.(res.data);
		if (isNew) {
			open = false;
			return;
		}
		done = t('inv.sup.saved');
		mode = 'view';
	}

	async function submitPay(event: SubmitEvent) {
		event.preventDefault();
		if (!supplierId) return;
		const amount = readPaise(pay.amount);
		if (amount === null || Number.isNaN(amount) || amount <= 0) {
			fields = { amount_paise: t('inv.sup.amount_needed') };
			return;
		}
		fields = {};
		saving = true;
		problem = '';
		const res = await run(
			api.POST('/api/inventory/suppliers/{id}/pay/', {
				params: { path: { id: supplierId } },
				body: { amount_paise: amount, method: pay.method, reference: pay.reference.trim(), note: pay.note.trim() }
			})
		);
		saving = false;
		if (!res.data) {
			fields = res.problem.fields;
			problem = res.problem.message || (Object.keys(fields).length ? t('inv.f.check') : t('common.error'));
			return;
		}
		done = t('inv.sup.paid', { amount: rupees(amount), name: supplier?.name ?? '' });
		mode = 'view';
		loadLedger(supplierId);
		onpaid?.();
	}

	function toggleDay(day: number) {
		draft.delivery_days = draft.delivery_days.includes(day) ? draft.delivery_days.filter((d) => d !== day) : [...draft.delivery_days, day];
	}

	const next = $derived(nextDeliveryText(nextDelivery(supplier)));

	const waLink = (phone: string) => {
		const digits = phone.replace(/\D/g, '');
		return `https://wa.me/${digits.length === 10 ? `91${digits}` : digits}`;
	};
</script>

<Sheet bind:open title={isNew ? t('inv.sup.new') : (supplier?.name ?? balance?.name ?? '')}>
	<div class="flex flex-col gap-5">
		{#if done}<Notice kind="success">{done}</Notice>{/if}

		{#if mode === 'view' && !supplier}
			<p class="text-slate" role="status">{data.suppliersState === 'error' ? data.suppliersError : t('common.loading')}</p>
		{:else if mode === 'view' && supplier}
			{#if balance}
				<div class="rounded-xl p-4 {balance.overdue_days ? 'bg-danger-100' : 'bg-wash'}">
					<p class="text-sm font-semibold text-slate">{t('inv.sup.owed')}</p>
					<p class="text-2xl font-extrabold tabular">{rupees(Math.max(0, balance.balance_paise))}</p>
					{#if balance.balance_paise > 0}
						<p class="mt-1 text-sm font-semibold {balance.overdue_days ? 'text-danger' : 'text-ink-2'}">
							{balance.overdue_days
								? balance.overdue_days === 1
									? t('inv.sup.late_one')
									: t('inv.sup.late', { n: formatNumber(balance.overdue_days) })
								: balance.due_on
									? t('inv.sup.due', { date: dateLabel(balance.due_on, { day: 'numeric', month: 'short', year: 'numeric' }) })
									: ''}
						</p>
					{:else if balance.balance_paise < 0}
						<p class="mt-1 text-sm text-ink-2">{t('inv.sup.credit', { amount: rupees(-balance.balance_paise) })}</p>
					{/if}
				</div>
			{/if}
			{#if next}
				<p class="flex items-start gap-2 rounded-xl bg-info-100 px-4 py-3 text-sm font-semibold text-info">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
						><path d="M2 5.5A1.5 1.5 0 0 1 3.5 4h8A1.5 1.5 0 0 1 13 5.5V7h2.38a1.5 1.5 0 0 1 1.2.6l1.62 2.16c.2.26.3.58.3.9V13.5a1.5 1.5 0 0 1-1.5 1.5h-.55a2.5 2.5 0 0 1-4.9 0H8.45a2.5 2.5 0 0 1-4.9 0H3.5A1.5 1.5 0 0 1 2 13.5v-8Zm4 8.25a1 1 0 1 0 0 2 1 1 0 0 0 0-2Zm8 0a1 1 0 1 0 0 2 1 1 0 0 0 0-2Z" /></svg
					>
					{next}
				</p>
			{/if}
			{#if canManage}
				<div class="flex flex-wrap gap-2">
					<Button onclick={() => go('pay')}>{t('inv.sup.pay')}</Button>
					<Button variant="secondary" onclick={() => go('edit')}>{t('inv.sup.edit')}</Button>
				</div>
			{/if}
			<dl class="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
				<div class="col-span-2">
					<dt class="text-xs text-slate">{t('inv.sup.phone')}</dt>
					<dd class="font-semibold">
						{#if supplier.phone}
							<a class="text-ink underline underline-offset-4" href={waLink(supplier.phone)} target="_blank" rel="noopener noreferrer">{supplier.phone}</a>
						{:else}
							<span class="text-slate">{t('inv.sup.no_phone')}</span>
						{/if}
					</dd>
				</div>
				<div>
					<dt class="text-xs text-slate">{t('inv.sup.credit_days')}</dt>
					<dd class="font-semibold">{supplier.credit_days ? (supplier.credit_days === 1 ? t('inv.sup.days_one') : t('inv.sup.days', { n: formatNumber(supplier.credit_days) })) : t('inv.sup.pay_now')}</dd>
				</div>
				<div>
					<dt class="text-xs text-slate">{t('inv.sup.lead_days')}</dt>
					<dd class="font-semibold">{(supplier.lead_days ?? 1) === 1 ? t('inv.sup.days_one') : t('inv.sup.days', { n: formatNumber(supplier.lead_days ?? 1) })}</dd>
				</div>
				<div>
					<dt class="text-xs text-slate">{t('inv.del.days')}</dt>
					<dd class="font-semibold">{deliveryDaysText(deliveryDays(supplier)) || t('inv.del.any_day')}</dd>
				</div>
				<div>
					<dt class="text-xs text-slate">{t('inv.del.cutoff')}</dt>
					<dd class="font-semibold">{supplier.order_cutoff ? timeLabel(supplier.order_cutoff) : t('inv.del.any_time')}</dd>
				</div>
				{#if supplier.gstin}<div><dt class="text-xs text-slate">{t('inv.sup.gstin')}</dt><dd class="font-semibold">{supplier.gstin}</dd></div>{/if}
				{#if supplier.upi_id}<div><dt class="text-xs text-slate">{t('inv.sup.upi')}</dt><dd class="font-semibold [overflow-wrap:anywhere]">{supplier.upi_id}</dd></div>{/if}
				{#if supplier.min_order_paise}<div><dt class="text-xs text-slate">{t('inv.sup.min_order')}</dt><dd class="font-semibold">{rupees(supplier.min_order_paise)}</dd></div>{/if}
				{#if supplier.note}<div class="col-span-2"><dt class="text-xs text-slate">{t('inv.sup.note')}</dt><dd>{supplier.note}</dd></div>{/if}
			</dl>

			<section aria-labelledby="sup-ledger">
				<h3 id="sup-ledger" class="mb-2 font-extrabold">{t('inv.sup.ledger')}</h3>
				{#if ledgerState === 'loading'}
					<p class="text-sm text-slate" role="status">{t('common.loading')}</p>
				{:else if ledgerState === 'error'}
					<Notice kind="danger">{ledgerProblem}</Notice>
				{:else if !entries.length}
					<p class="rounded-xl bg-wash p-4 text-sm text-slate">{t('inv.sup.ledger_empty')}</p>
				{:else}
					<ul class="divide-y divide-rule">
						{#each entries as e (e.id)}
							<li class="flex items-start justify-between gap-3 py-2.5 text-sm">
								<span class="min-w-0">
									<span class="block font-bold">{t(`inv.entry.${e.kind}`)}{e.method ? ` · ${t(`inv.method.${e.method}`)}` : ''}</span>
									<span class="block text-slate [overflow-wrap:anywhere]">{[dateLabel(e.on), e.reference, e.note].filter(Boolean).join(' · ')}</span>
								</span>
								<span class="shrink-0 font-bold tabular {e.amount_paise < 0 ? 'text-success' : ''}">
									{e.amount_paise < 0 ? `−${rupees(-e.amount_paise)}` : rupees(e.amount_paise)}
								</span>
							</li>
						{/each}
					</ul>
					<p class="mt-2 text-xs text-slate">{t('inv.sup.ledger_hint')}</p>
				{/if}
			</section>
		{:else if mode === 'pay'}
			<form class="flex flex-col gap-4" onsubmit={submitPay} novalidate>
				{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
				{#if balance && balance.balance_paise > 0}<p class="text-sm text-slate">{t('inv.sup.pay_intro', { amount: rupees(balance.balance_paise) })}</p>{/if}
				<Field id="pay-amount" label={t('inv.sup.amount')} error={fields.amount_paise}>
					<input id="pay-amount" class="input text-lg font-bold tabular" inputmode="decimal" autocomplete="off" bind:value={pay.amount} aria-invalid={fields.amount_paise ? 'true' : undefined} />
				</Field>
				<fieldset>
					<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('inv.sup.method')}</legend>
					<div class="grid grid-cols-4 gap-1 rounded-xl bg-wash p-1">
						{#each METHODS as m (m)}
							<button
								type="button"
								aria-pressed={pay.method === m}
								onclick={() => (pay.method = m)}
								class="min-h-10 rounded-lg px-2 text-sm font-bold transition {pay.method === m ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}"
							>{t(`inv.method.${m}`)}</button>
						{/each}
					</div>
				</fieldset>
				<Field id="pay-ref" label={t('inv.sup.reference')} optional={t('common.optional')} hint={t('inv.sup.reference_hint')} error={fields.reference}>
					<input id="pay-ref" class="input" maxlength="60" autocomplete="off" bind:value={pay.reference} />
				</Field>
				<Field id="pay-note" label={t('inv.sup.note')} optional={t('common.optional')} error={fields.note}>
					<input id="pay-note" class="input" maxlength="200" bind:value={pay.note} />
				</Field>
				<div class="flex flex-wrap justify-end gap-2">
					<Button variant="ghost" onclick={() => go('view')}>{t('common.cancel')}</Button>
					<Button type="submit" loading={saving}>{t('inv.sup.record_pay')}</Button>
				</div>
			</form>
		{:else}
			<form class="flex flex-col gap-4" onsubmit={save} novalidate>
				{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
				<Field id="sup-name" label={t('inv.f.name')} error={fields.name}>
					<input id="sup-name" class="input" maxlength="120" bind:value={draft.name} aria-invalid={fields.name ? 'true' : undefined} />
				</Field>
				<Field id="sup-phone" label={t('inv.sup.phone')} optional={t('common.optional')} hint={t('inv.sup.phone_hint')} error={fields.phone}>
					<input id="sup-phone" class="input tabular" type="tel" inputmode="tel" autocomplete="off" maxlength="15" bind:value={draft.phone} aria-invalid={fields.phone ? 'true' : undefined} />
				</Field>
				<div class="grid grid-cols-2 gap-3">
					<Field id="sup-credit" label={t('inv.sup.credit_days')} hint={t('inv.sup.credit_hint')} error={fields.credit_days}>
						<input id="sup-credit" class="input tabular" inputmode="numeric" autocomplete="off" bind:value={draft.credit_days} aria-invalid={fields.credit_days ? 'true' : undefined} />
					</Field>
					<Field id="sup-lead" label={t('inv.sup.lead_days')} hint={t('inv.sup.lead_hint')} error={fields.lead_days}>
						<input id="sup-lead" class="input tabular" inputmode="numeric" autocomplete="off" bind:value={draft.lead_days} aria-invalid={fields.lead_days ? 'true' : undefined} />
					</Field>
				</div>
				<fieldset>
					<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('inv.del.days')} <span class="font-normal text-slate">({t('common.optional')})</span></legend>
					<div class="grid grid-cols-7 gap-1">
						{#each WEEKDAYS as d (d)}
							<button
								type="button"
								aria-pressed={draft.delivery_days.includes(d)}
								onclick={() => toggleDay(d)}
								class="min-h-11 rounded-lg px-0.5 text-sm font-bold ring-1 transition {draft.delivery_days.includes(d) ? 'bg-ink text-paper ring-ink' : 'bg-paper text-ink-2 ring-rule-2 hover:bg-surface'}"
							>{weekdayShort(d)}</button>
						{/each}
					</div>
					<p class="mt-1.5 text-sm {fields.delivery_days ? 'text-danger' : 'text-slate'}" role={fields.delivery_days ? 'alert' : undefined}>{fields.delivery_days || t('inv.del.days_hint')}</p>
				</fieldset>
				<Field id="sup-cutoff" label={t('inv.del.cutoff')} optional={t('common.optional')} hint={t('inv.del.cutoff_hint')} error={fields.order_cutoff}>
					<input id="sup-cutoff" type="time" class="input w-40 tabular" bind:value={draft.cutoff} aria-invalid={fields.order_cutoff ? 'true' : undefined} />
				</Field>
				<Field id="sup-gstin" label={t('inv.sup.gstin')} optional={t('common.optional')} error={fields.gstin}>
					<input id="sup-gstin" class="input uppercase" maxlength="15" autocomplete="off" bind:value={draft.gstin} aria-invalid={fields.gstin ? 'true' : undefined} />
				</Field>
				<div class="grid grid-cols-2 gap-3">
					<Field id="sup-upi" label={t('inv.sup.upi')} optional={t('common.optional')} error={fields.upi_id}>
						<input id="sup-upi" class="input" maxlength="60" autocomplete="off" bind:value={draft.upi_id} />
					</Field>
					<Field id="sup-min" label={t('inv.sup.min_order')} optional={t('common.optional')} error={fields.min_order_paise}>
						<input id="sup-min" class="input tabular" inputmode="decimal" autocomplete="off" bind:value={draft.min_order} aria-invalid={fields.min_order_paise ? 'true' : undefined} />
					</Field>
				</div>
				<Field id="sup-note" label={t('inv.sup.note')} optional={t('common.optional')} error={fields.note}>
					<input id="sup-note" class="input" maxlength="300" bind:value={draft.note} />
				</Field>
				{#if !isNew}
					<label class="flex min-h-11 items-start gap-3 rounded-xl bg-wash p-3">
						<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.is_active} />
						<span>
							<span class="block font-semibold">{t('inv.sup.active')}</span>
							<span class="block text-sm text-slate">{t('inv.sup.active_hint')}</span>
						</span>
					</label>
				{/if}
				<div class="flex flex-wrap justify-end gap-2">
					<Button variant="ghost" onclick={() => (isNew ? (open = false) : go('view'))}>{t('common.cancel')}</Button>
					<Button type="submit" loading={saving}>{isNew ? t('inv.sup.add') : t('common.save')}</Button>
				</div>
			</form>
		{/if}
	</div>
</Sheet>
