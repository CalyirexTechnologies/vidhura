<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import LoadError from './LoadError.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import {
		FREQUENCIES,
		MAINS,
		PAID_BY,
		call,
		categoryLabel,
		dayLabel,
		mainLabel,
		problem,
		rupeeInput,
		toPaise,
		today,
		type BillState,
		type Category,
		type Frequency,
		type PaidBy,
		type Recurring,
		type RecurringStatus
	} from './money.ts';

	// Rent, salaries, electricity, subscriptions: bills that come back. Overdue first, then due soon.
	let { location, onchange }: { location: string; onchange: () => void } = $props();

	type Note = { kind: 'success' | 'danger'; text: string };

	const canManage = $derived(app.can('money.expenses.manage'));
	const locations = $derived(app.session?.locations ?? []);
	const locationName = $derived(locations.find((l) => l.id === location)?.name ?? '');

	let rows = $state<RecurringStatus[]>([]);
	let bills = $state<Recurring[]>([]);
	let categories = $state<Category[]>([]);
	let loading = $state(true);
	let error = $state('');
	let note = $state<Note | null>(null);

	// pay
	let paying = $state<RecurringStatus | null>(null);
	let payOpen = $state(false);
	let payBy = $state<PaidBy>('upi');
	let payError = $state('');
	let payBusy = $state(false);

	// add / edit
	let editOpen = $state(false);
	let editing = $state<Recurring | null>(null);
	let form = $state(blank());
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let saving = $state(false);

	function blank() {
		return {
			name: '',
			amount: '',
			frequency: 'monthly' as Frequency,
			starts_on: today(),
			category: '',
			location: '',
			vendor: '',
			is_active: true
		};
	}

	async function load() {
		const jobs: Promise<void>[] = [
			call(api.GET('/api/money/recurring/status/')).then((res) => {
				if (res.data) rows = res.data as unknown as RecurringStatus[];
				else error = problem(res);
			}),
			call(api.GET('/api/money/recurring/')).then((res) => {
				if (res.data) bills = res.data;
			})
		];
		if (!categories.length) {
			jobs.push(
				call(api.GET('/api/money/categories/')).then((res) => {
					if (res.data) categories = res.data;
				})
			);
		}
		error = '';
		await Promise.all(jobs);
		loading = false;
	}

	onMount(load);

	// The page's location picker narrows the status list.
	const shown = $derived(location ? rows.filter((r) => r.location_id === location) : rows);
	const stopped = $derived(bills.filter((b) => b.is_active === false && (!location || b.location === location)));
	const overdue = $derived(shown.filter((r) => r.state === 'overdue'));
	const active = $derived(categories.filter((c) => c.is_active !== false));
	const groups = $derived(MAINS.map((main) => ({ main, items: active.filter((c) => c.main === main) })).filter((g) => g.items.length));

	// The status list carries the sub-category's name; show starter names in the UI language.
	const catName = (name: string) => {
		const c = categories.find((x) => x.name === name);
		return c ? categoryLabel(c.name, c.main) : name;
	};

	const STATE_TONE: Record<BillState, string> = {
		overdue: 'bg-danger-100 text-danger',
		due_soon: 'bg-warning-100 text-warning',
		upcoming: 'bg-surface text-ink-2',
		paid_up: 'bg-success-100 text-success'
	};
	const EDGE: Record<BillState, string> = {
		overdue: 'bg-danger-100/45 ring-danger/15',
		due_soon: 'bg-warning-100/50 ring-warning/15',
		upcoming: '',
		paid_up: ''
	};

	function dueText(r: RecurringStatus): string {
		if (!r.next_due) return t('money.rec.all_paid');
		const date = dayLabel(r.next_due, { day: 'numeric', month: 'short', year: r.next_due.slice(0, 4) === today().slice(0, 4) ? undefined : 'numeric' });
		if (r.state === 'overdue') return t('money.rec.was_due', { date });
		if (r.next_due === today()) return t('money.rec.due_today');
		return t('money.rec.due_on', { date });
	}

	function openPay(r: RecurringStatus) {
		paying = r;
		payBy = 'upi';
		payError = '';
		payOpen = true;
	}

	async function pay(event: SubmitEvent) {
		event.preventDefault();
		if (!paying?.next_due) return;
		payBusy = true;
		payError = '';
		const res = await call(api.POST('/api/money/recurring/{id}/pay/', { params: { path: { id: paying.id } }, body: { due_on: paying.next_due, paid_by: payBy } }));
		payBusy = false;
		if (!res.data) {
			payError = problem(res);
			return;
		}
		note = { kind: 'success', text: t('money.rec.paid_note', { name: paying.name, date: dayLabel(paying.next_due) }) };
		payOpen = false;
		await load();
		onchange();
	}

	function openEdit(bill: Recurring | null) {
		editing = bill;
		form = bill
			? {
					name: bill.name,
					amount: rupeeInput(bill.amount_paise),
					frequency: bill.frequency ?? 'monthly',
					starts_on: bill.starts_on,
					category: bill.category,
					location: bill.location,
					vendor: bill.vendor ?? '',
					is_active: bill.is_active !== false
				}
			: {
					...blank(),
					location: location || locations[0]?.id || '',
					category: (active.find((c) => c.main === 'rent') ?? active[0])?.id ?? ''
				};
		fields = {};
		formError = '';
		editOpen = true;
	}

	function editById(id: string) {
		const bill = bills.find((b) => b.id === id);
		if (bill) openEdit(bill);
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		fields = {};
		formError = '';
		const amount = toPaise(form.amount);
		const local: FieldErrors = {};
		if (!form.name.trim()) local.name = t('money.rec.err.name');
		if (!amount) local.amount_paise = t('money.rec.err.amount');
		if (!form.category) local.category = t('money.err.category');
		if (!form.starts_on) local.starts_on = t('money.rec.err.starts_on');
		if (Object.keys(local).length) {
			fields = local;
			return;
		}
		const body = {
			name: form.name.trim(),
			amount_paise: amount,
			frequency: form.frequency,
			starts_on: form.starts_on,
			category: form.category,
			location: form.location,
			vendor: form.vendor.trim(),
			is_active: form.is_active
		};
		saving = true;
		const res = editing
			? await call(api.PATCH('/api/money/recurring/{id}/', { params: { path: { id: editing.id } }, body }))
			: await call(api.POST('/api/money/recurring/', { body }));
		saving = false;
		if (!res.data) {
			if (!res.status) {
				formError = t('money.offline');
				return;
			}
			const parsed = readError(res.error);
			fields = parsed.fields;
			formError = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		note = { kind: 'success', text: t(editing ? 'money.rec.saved' : 'money.rec.added', { name: body.name }) };
		editOpen = false;
		await load();
		onchange();
	}
</script>

<div class="mb-5 flex flex-wrap items-center justify-between gap-3">
	<p class="max-w-xl text-slate">{t('money.rec.intro')}</p>
	{#if canManage}<Button onclick={() => openEdit(null)} disabled={loading}>{t('money.rec.add')}</Button>{/if}
</div>

{#if note}<div class="mb-4"><Notice kind={note.kind}>{note.text}</Notice></div>{/if}
{#if error}<div class="mb-4"><LoadError message={error} onretry={load} /></div>{/if}

{#if loading}
	<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
		{#each [0, 1, 2] as i (i)}<div class="h-20 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
{:else if error && !rows.length}
	<!-- the error above says what went wrong -->
{:else if !shown.length && !stopped.length}
	<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{t('money.rec.empty')}</p>
		{#if canManage}<Button onclick={() => openEdit(null)}>{t('money.rec.add')}</Button>{/if}
	</div>
{:else}
	{#if overdue.length}
		<div class="mb-4">
			<Notice kind="danger">{t(overdue.length === 1 ? 'money.rec.overdue_one' : 'money.rec.overdue_n', { count: formatNumber(overdue.length) })}</Notice>
		</div>
	{/if}
	<ul class="flex flex-col gap-2">
		{#each shown as r (r.id)}
			<li class="flex flex-col gap-3 rounded-2xl p-4 ring-1 sm:flex-row sm:items-center sm:justify-between {EDGE[r.state] || 'bg-paper ring-rule'}">
				<div class="min-w-0">
					<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
						<p class="font-bold [overflow-wrap:anywhere]">{r.name}</p>
						<span class="rounded-full px-2 py-0.5 text-xs font-bold whitespace-nowrap {STATE_TONE[r.state]}">{t(`money.rec.state.${r.state}`)}</span>
					</div>
					<p class="mt-0.5 text-sm font-semibold {r.state === 'overdue' ? 'text-danger' : r.state === 'due_soon' ? 'text-warning' : 'text-ink-2'}">
						{dueText(r)}
						{#if r.overdue_count > 1}<span> · {t('money.rec.behind', { count: formatNumber(r.overdue_count) })}</span>{/if}
					</p>
					<p class="text-sm text-slate [overflow-wrap:anywhere]">
						{rupees(r.amount_paise)} · {t(`money.freq.${r.frequency}`)} · {catName(r.category)}{locations.length > 1 ? ` · ${r.location}` : ''}
					</p>
				</div>
				{#if canManage}
					<div class="flex gap-2 sm:shrink-0">
						<Button variant="ghost" onclick={() => editById(r.id)}>{t('common.edit')}</Button>
						{#if r.next_due}
							<Button class="flex-1 sm:flex-none" variant={r.state === 'overdue' || r.state === 'due_soon' ? 'primary' : 'secondary'} onclick={() => openPay(r)}>{t('money.rec.pay', { amount: rupees(r.amount_paise) })}</Button>
						{/if}
					</div>
				{/if}
			</li>
		{/each}
	</ul>

	{#if stopped.length}
		<details class="mt-6">
			<summary class="flex min-h-10 cursor-pointer items-center text-sm font-bold text-ink-2">{t('money.rec.stopped', { count: formatNumber(stopped.length) })}</summary>
			<ul class="mt-2 divide-y divide-rule rounded-2xl bg-paper ring-1 ring-rule">
				{#each stopped as b (b.id)}
					<li class="flex items-center justify-between gap-3 px-4 py-3">
						<div class="min-w-0">
							<p class="font-semibold [overflow-wrap:anywhere]">{b.name}</p>
							<p class="text-sm text-slate">{rupees(b.amount_paise)} · {t(`money.freq.${b.frequency ?? 'monthly'}`)}</p>
						</div>
						{#if canManage}<Button variant="secondary" onclick={() => openEdit(b)}>{t('common.edit')}</Button>{/if}
					</li>
				{/each}
			</ul>
		</details>
	{/if}
{/if}

<Sheet bind:open={payOpen} title={t('money.rec.pay_title', { name: paying?.name ?? '' })}>
	{#if paying?.next_due}
		<form class="flex flex-col gap-4" onsubmit={pay}>
			<div class="rounded-xl bg-wash p-3">
				<p class="text-2xl font-extrabold tabular">{rupees(paying.amount_paise)}</p>
				<p class="text-sm text-ink-2">{t('money.rec.pay_for', { date: dayLabel(paying.next_due, { weekday: 'short', day: 'numeric', month: 'long', year: 'numeric' }) })}</p>
				{#if paying.overdue_count > 1}<p class="mt-1 text-sm text-slate">{t('money.rec.pay_oldest', { count: formatNumber(paying.overdue_count) })}</p>{/if}
			</div>
			{#if payError}<Notice kind="danger">{payError}</Notice>{/if}
			<Field id="pay-by" label={t('money.f.paid_by')}>
				<select id="pay-by" class="input" bind:value={payBy}>
					{#each PAID_BY as p (p)}<option value={p}>{t(`money.paid.${p}`)}</option>{/each}
				</select>
			</Field>
			<p class="text-sm text-slate">{t('money.rec.pay_hint')}</p>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" onclick={() => (payOpen = false)}>{t('common.cancel')}</Button>
				<Button type="submit" loading={payBusy}>{t('money.rec.mark_paid')}</Button>
			</div>
		</form>
	{/if}
</Sheet>

<Sheet bind:open={editOpen} title={editing ? t('money.rec.edit') : t('money.rec.add')}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
		<Field id="rec-name" label={t('money.rec.f.name')} error={fields.name}>
			<input id="rec-name" class="input" maxlength="80" placeholder={t('money.rec.f.name_hint')} bind:value={form.name} aria-invalid={!!fields.name} />
		</Field>
		<div class="grid grid-cols-2 gap-3">
			<Field id="rec-amount" label={t('money.rec.f.amount')} error={fields.amount_paise}>
				<input id="rec-amount" class="input tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={form.amount} aria-invalid={!!fields.amount_paise} />
			</Field>
			<Field id="rec-frequency" label={t('money.rec.f.frequency')} error={fields.frequency}>
				<select id="rec-frequency" class="input" bind:value={form.frequency}>
					{#each FREQUENCIES as f (f)}<option value={f}>{t(`money.freq.${f}`)}</option>{/each}
				</select>
			</Field>
		</div>
		<Field id="rec-starts" label={t('money.rec.f.starts_on')} hint={t('money.rec.f.starts_on_hint')} error={fields.starts_on}>
			<input id="rec-starts" type="date" class="input tabular" bind:value={form.starts_on} aria-invalid={!!fields.starts_on} />
		</Field>
		<Field id="rec-category" label={t('money.f.category')} error={fields.category}>
			<select id="rec-category" class="input" bind:value={form.category} aria-invalid={!!fields.category}>
				<option value="" disabled>{t('money.f.pick_category')}</option>
				{#each groups as g (g.main)}
					<optgroup label={mainLabel(g.main)}>
						{#each g.items as c (c.id)}<option value={c.id}>{categoryLabel(c.name, c.main)}</option>{/each}
					</optgroup>
				{/each}
			</select>
		</Field>
		<Field id="rec-vendor" label={t('money.rec.f.vendor')} optional={t('common.optional')} error={fields.vendor}>
			<input id="rec-vendor" class="input" maxlength="120" bind:value={form.vendor} />
		</Field>
		{#if locations.length > 1}
			<Field id="rec-location" label={t('money.location')} error={fields.location}>
				<select id="rec-location" class="input" bind:value={form.location}>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			</Field>
		{/if}
		{#if editing}
			<label class="flex min-h-11 items-center gap-3 rounded-xl bg-wash px-3 py-2 text-sm font-semibold">
				<input type="checkbox" class="size-5 accent-ink" bind:checked={form.is_active} />
				<span>{t('money.rec.f.active')}<span class="block text-xs font-normal text-slate">{t('money.rec.f.active_hint')}</span></span>
			</label>
		{/if}
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (editOpen = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={saving}>{t('common.save')}</Button>
		</div>
	</form>
</Sheet>
