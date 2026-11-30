<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import {
		MAINS,
		PAID_BY,
		call,
		categoryLabel,
		mainLabel,
		problem,
		receiptForm,
		receiptPhoto,
		rupeeInput,
		toPaise,
		today,
		type Category,
		type Expense,
		type Kind,
		type PaidBy,
		type ReceiptDraft
	} from './money.ts';

	// Add a bill the business paid, or a claim for money someone paid from their own pocket.
	// "Scan receipt with AI" reads a photo and fills the form in; nothing is saved until the person checks it.
	let {
		open = $bindable(false),
		kinds,
		location = '',
		onsaved
	}: { open?: boolean; kinds: Kind[]; location?: string; onsaved: (expense: Expense, warning: string) => void } = $props();

	const locations = $derived(app.session?.locations ?? []);

	let categories = $state<Category[]>([]);
	let catError = $state('');
	let form = $state(blank());
	let photo = $state<File | null>(null);
	let photoUrl = $state('');
	let reading = $state(false);
	let aiRead = $state(false);
	let aiError = $state('');
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let saving = $state(false);
	let moreOpen = $state(false);

	const active = $derived(categories.filter((c) => c.is_active !== false));
	const groups = $derived(MAINS.map((main) => ({ main, items: active.filter((c) => c.main === main) })).filter((g) => g.items.length));
	const kind = $derived<Kind>(kinds.includes(form.kind) ? form.kind : kinds[0]);
	const title = $derived(kind === 'claim' ? t('money.add_claim') : t('money.add_expense'));

	function blank() {
		return {
			kind: (kinds[0] ?? 'bill') as Kind,
			location: '',
			category: '',
			spent_on: today(),
			amount: '',
			gst: '',
			vendor: '',
			vendor_gstin: '',
			bill_number: '',
			paid_by: 'upi' as PaidBy,
			note: ''
		};
	}

	function setPhoto(file: File | null) {
		if (photoUrl) URL.revokeObjectURL(photoUrl);
		photo = file;
		photoUrl = file && file.type.startsWith('image/') ? URL.createObjectURL(file) : '';
	}

	async function loadCategories() {
		const res = await call(api.GET('/api/money/categories/'));
		if (res.data) {
			categories = res.data;
			catError = '';
		} else catError = problem(res);
	}

	function reset() {
		form = blank();
		form.location = locations.some((l) => l.id === location) ? location : (locations[0]?.id ?? '');
		setPhoto(null);
		aiRead = false;
		aiError = '';
		fields = {};
		formError = '';
		moreOpen = false;
		if (!categories.length) loadCategories();
	}

	$effect(() => {
		if (open) untrack(reset);
	});

	function apply(draft: ReceiptDraft) {
		if (draft.amount_paise) form.amount = rupeeInput(draft.amount_paise);
		form.gst = rupeeInput(draft.gst_paise ?? 0);
		if (draft.vendor) form.vendor = draft.vendor;
		if (draft.vendor_gstin) form.vendor_gstin = draft.vendor_gstin;
		if (draft.bill_number) form.bill_number = draft.bill_number;
		if (draft.spent_on && /^\d{4}-\d{2}-\d{2}$/.test(draft.spent_on) && draft.spent_on <= today()) form.spent_on = draft.spent_on;
		if (draft.note && !form.note) form.note = draft.note.slice(0, 300);
		const match = active.find((c) => c.id === draft.category) ?? active.find((c) => c.main === draft.main_category);
		if (match) form.category = match.id;
		if (form.vendor_gstin || form.bill_number) moreOpen = true;
	}

	async function scan(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		aiRead = false;
		aiError = '';
		reading = true;
		const ready = await receiptPhoto(file);
		setPhoto(ready);
		if (!categories.length) await loadCategories();
		const res = await call(api.POST('/api/money/expenses/read-receipt/', { body: receiptForm(ready) }));
		reading = false;
		if (!res.data) {
			aiError =
				res.status === 402 ? t('money.ai.no_credits') : res.status === 503 ? t('money.ai.unavailable') : problem(res);
			return;
		}
		apply(res.data as ReceiptDraft);
		aiRead = true;
	}

	function attach(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (file) receiptPhoto(file).then(setPhoto);
	}

	// Server field errors shown next to their inputs; anything else goes in the notice at the top.
	const SHOWN = ['amount_paise', 'gst_paise', 'category', 'spent_on', 'vendor', 'vendor_gstin', 'bill_number', 'note', 'paid_by', 'location'];

	async function save(event: SubmitEvent) {
		event.preventDefault();
		fields = {};
		formError = '';
		const amount = toPaise(form.amount);
		const gst = toPaise(form.gst);
		const local: FieldErrors = {};
		if (!amount) local.amount_paise = t('money.err.amount');
		if (gst > amount) local.gst_paise = t('money.err.gst_more');
		if (!form.category) local.category = t('money.err.category');
		if (Object.keys(local).length) {
			fields = local;
			if (local.vendor_gstin || local.bill_number) moreOpen = true;
			return;
		}
		saving = true;
		const res = await call(
			api.POST('/api/money/expenses/', {
				body: {
					location: form.location,
					category: form.category,
					kind,
					spent_on: form.spent_on,
					amount_paise: amount,
					gst_paise: gst,
					vendor: form.vendor.trim(),
					vendor_gstin: form.vendor_gstin.trim().toUpperCase(),
					bill_number: form.bill_number.trim(),
					paid_by: kind === 'claim' ? 'staff' : form.paid_by,
					note: form.note.trim()
				}
			})
		);
		if (!res.data) {
			saving = false;
			if (!res.status) {
				formError = t('money.offline');
				return;
			}
			const parsed = readError(res.error);
			const shown: FieldErrors = {};
			const rest: string[] = parsed.message ? [parsed.message] : [];
			for (const [key, text] of Object.entries(parsed.fields)) {
				if (SHOWN.includes(key)) shown[key] = text;
				else if (key !== 'code') rest.push(text);
			}
			fields = shown;
			formError = rest.join(' ') || (Object.keys(shown).length ? '' : t('common.error'));
			if (shown.vendor_gstin || shown.bill_number || shown.note) moreOpen = true;
			return;
		}
		let saved = res.data;
		// The server says when this expense took its group past this month's budget.
		let warning = String((res.data as { budget_warning?: string }).budget_warning ?? '');
		if (photo) {
			const up = await call(api.POST('/api/money/expenses/{id}/receipt/', { params: { path: { id: saved.id } }, body: receiptForm(photo) }));
			if (up.data) saved = up.data;
			else warning = [warning, t('money.receipt_failed', { reason: problem(up) })].filter(Boolean).join(' ');
		}
		saving = false;
		open = false;
		setPhoto(null);
		onsaved(saved, warning);
	}
</script>

<Sheet bind:open {title}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		<!-- the AI feature: a photo of the bill fills the form in -->
		<div class="flex flex-col gap-2 rounded-2xl bg-wash p-3">
			<label class="relative flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-xl bg-ink px-4 py-3 text-sm font-bold text-paper hover:bg-ink-2 focus-within:ring-4 focus-within:ring-accent/20 {reading ? 'pointer-events-none opacity-70' : ''}">
				{#if reading}
					<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
					{t('money.ai.reading')}
				{:else}
					<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M1 8a2 2 0 0 1 2-2h.93a2 2 0 0 0 1.66-.89l.82-1.22A2 2 0 0 1 8.07 3h3.86a2 2 0 0 1 1.66.89l.82 1.22A2 2 0 0 0 16.07 6H17a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8Zm13.5 3a4.5 4.5 0 1 1-9 0 4.5 4.5 0 0 1 9 0ZM10 14a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z" clip-rule="evenodd" /></svg>
					{photo ? t('money.ai.scan_again') : t('money.ai.scan')}
				{/if}
				<input type="file" accept="image/*" capture="environment" class="sr-only" onchange={scan} disabled={reading} aria-describedby="money-scan-hint" />
			</label>
			<p id="money-scan-hint" class="text-center text-xs text-slate">{t('money.ai.scan_hint')}</p>
			{#if photo}
				<div class="flex items-center gap-3 rounded-xl bg-paper p-2 ring-1 ring-rule">
					{#if photoUrl}<img src={photoUrl} alt={t('money.receipt_photo')} class="size-14 shrink-0 rounded-lg object-cover" />{/if}
					<p class="min-w-0 flex-1 truncate text-sm font-semibold">{t('money.photo_attached')}</p>
					<button type="button" class="min-h-10 rounded-lg px-2 text-sm font-bold text-ink-2 hover:bg-surface" onclick={() => setPhoto(null)}>{t('money.remove_photo')}</button>
				</div>
			{:else}
				<label class="mx-auto inline-flex min-h-10 cursor-pointer items-center rounded-lg px-2 text-sm font-bold text-ink-2 underline decoration-rule-2 underline-offset-4 hover:bg-surface focus-within:ring-4 focus-within:ring-accent/20">
					{t('money.attach_only')}
					<input type="file" accept="image/*,application/pdf" class="sr-only" onchange={attach} />
				</label>
			{/if}
			{#if aiRead}<Notice kind="info">{t('money.ai.read_note')}</Notice>{/if}
			{#if aiError}<Notice kind="warning">{aiError} {t('money.ai.fill_by_hand')}</Notice>{/if}
		</div>

		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
		{#if catError}<Notice kind="danger">{catError}</Notice>{/if}

		{#if kinds.length > 1}
			<fieldset>
				<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('money.who_paid')}</legend>
				<div class="grid grid-cols-2 gap-1 rounded-xl bg-surface p-1">
					{#each kinds as k (k)}
						<button
							type="button"
							aria-pressed={kind === k}
							onclick={() => (form.kind = k)}
							class="min-h-11 rounded-lg px-2 py-2 text-sm font-bold transition {kind === k ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
						>{t(`money.kind_choice.${k}`)}</button>
					{/each}
				</div>
			</fieldset>
		{/if}
		{#if kind === 'claim'}<p class="text-sm text-slate {kinds.length > 1 ? '-mt-2' : ''}">{t('money.claim_hint')}</p>{/if}

		<div class="grid grid-cols-2 gap-3">
			<Field id="ex-amount" label={t('money.f.amount')} error={fields.amount_paise}>
				<input id="ex-amount" class="input tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={form.amount} aria-invalid={!!fields.amount_paise} />
			</Field>
			<Field id="ex-gst" label={t('money.f.gst')} optional={t('common.optional')} error={fields.gst_paise}>
				<input id="ex-gst" class="input tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={form.gst} aria-invalid={!!fields.gst_paise} />
			</Field>
		</div>

		<Field id="ex-category" label={t('money.f.category')} error={fields.category}>
			<select id="ex-category" class="input" bind:value={form.category} aria-invalid={!!fields.category}>
				<option value="" disabled>{t('money.f.pick_category')}</option>
				{#each groups as g (g.main)}
					<optgroup label={mainLabel(g.main)}>
						{#each g.items as c (c.id)}<option value={c.id}>{categoryLabel(c.name, c.main)}</option>{/each}
					</optgroup>
				{/each}
			</select>
		</Field>

		<Field id="ex-note" label={t('money.f.note')} optional={t('common.optional')} error={fields.note}>
			<input id="ex-note" class="input" maxlength="300" placeholder={t('money.f.note_hint')} bind:value={form.note} />
		</Field>

		<div class="grid grid-cols-2 gap-3">
			<Field id="ex-date" label={t('money.f.date')} error={fields.spent_on}>
				<input id="ex-date" type="date" class="input tabular" max={today()} bind:value={form.spent_on} required />
			</Field>
			{#if kind !== 'claim'}
				<Field id="ex-paid-by" label={t('money.f.paid_by')} error={fields.paid_by}>
					<select id="ex-paid-by" class="input" bind:value={form.paid_by}>
						{#each PAID_BY as p (p)}<option value={p}>{t(`money.paid.${p}`)}</option>{/each}
					</select>
				</Field>
			{/if}
		</div>

		<Field id="ex-vendor" label={t('money.f.vendor')} optional={t('common.optional')} error={fields.vendor}>
			<input id="ex-vendor" class="input" maxlength="120" autocomplete="off" placeholder={t('money.f.vendor_hint')} bind:value={form.vendor} />
		</Field>

		{#if locations.length > 1}
			<Field id="ex-location" label={t('money.location')} error={fields.location}>
				<select id="ex-location" class="input" bind:value={form.location}>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			</Field>
		{/if}

		<details class="rounded-xl bg-wash px-3 py-2" bind:open={moreOpen}>
			<summary class="flex min-h-10 cursor-pointer items-center text-sm font-bold text-ink-2">{t('money.f.gst_details')}</summary>
			<div class="mt-2 mb-1 grid gap-3">
				<Field id="ex-gstin" label={t('money.f.gstin')} optional={t('common.optional')} error={fields.vendor_gstin}>
					<input id="ex-gstin" class="input uppercase tabular" maxlength="15" autocomplete="off" bind:value={form.vendor_gstin} />
				</Field>
				<Field id="ex-bill-no" label={t('money.f.bill_number')} optional={t('common.optional')} error={fields.bill_number}>
					<input id="ex-bill-no" class="input" maxlength="40" autocomplete="off" bind:value={form.bill_number} />
				</Field>
			</div>
		</details>

		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={saving} disabled={reading || !active.length}>{kind === 'claim' ? t('money.send_claim') : t('money.save_expense')}</Button>
		</div>
	</form>
</Sheet>
