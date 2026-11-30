<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { dateLabel, groupBy, qty, readNumber, REASONS, roundRupees, run, sayProblem, unitName, type Movement, type WasteReason } from './inventory.ts';
	import LoadFailed from './LoadFailed.svelte';
	import type { StockData } from './stock.svelte.ts';

	// Quick enough for the kitchen: pick the item, say how much and why. Managers also see the week's list.
	let { location, data }: { location: string; data: StockData } = $props();

	const canView = $derived(app.can('inventory.stock.view'));
	const canRecord = $derived(app.can('inventory.stock.manage') || app.can('inventory.wastage.record'));

	let item = $state('');
	let amount = $state('');
	let reason = $state<WasteReason | ''>('');
	let note = $state('');
	let fields = $state<FieldErrors>({});
	let problem = $state('');
	let saving = $state(false);
	let done = $state('');

	let list = $state<Movement[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let listProblem = $state('');
	let seq = 0;

	const picked = $derived(data.item(item));
	const options = $derived(groupBy(data.active, (i) => i.group ?? ''));

	async function loadList(loc: string) {
		if (!canView) return;
		const mine = ++seq;
		const res = await run(api.GET('/api/inventory/wastage/', { params: { query: { days: 7, location: loc } } }));
		if (mine !== seq) return;
		if (res.data) {
			list = res.data;
			status = 'ready';
		} else {
			listProblem = sayProblem(res.problem);
			status = 'error';
		}
	}

	onMount(() => {
		if (canRecord || canView) data.loadItems();
	});

	$effect(() => {
		const loc = location;
		untrack(() => {
			status = 'loading';
			loadList(loc);
		});
	});

	/** What a wastage line cost: its own unit cost, else the item's current cost. */
	function value(m: Movement): number | null {
		const cost = m.unit_cost_paise ?? data.item(m.stock_item)?.cost_per_unit_paise ?? null;
		return cost === null ? null : Math.abs(m.qty) * cost;
	}
	const total = $derived(list.reduce((sum, m) => sum + (value(m) ?? 0), 0));

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const errors: FieldErrors = {};
		const n = readNumber(amount);
		if (!item) errors.stock_item = t('inv.waste.pick_item');
		if (n === null || Number.isNaN(n) || n <= 0) errors.qty = t('inv.waste.qty_needed');
		if (!reason) errors.reason = t('inv.waste.reason_needed');
		fields = errors;
		done = '';
		if (Object.keys(errors).length || !reason || n === null) return;
		saving = true;
		problem = '';
		const res = await run(api.POST('/api/inventory/wastage/', { body: { location, stock_item: item, qty: n, reason, note: note.trim() } }));
		saving = false;
		if (!res.data) {
			fields = res.problem.fields;
			problem = res.problem.message || (Object.keys(fields).length ? t('inv.f.check') : t('common.error'));
			return;
		}
		done = t('inv.waste.done', { qty: qty(n, picked?.unit ?? 'kg'), name: picked?.name ?? '', reason: t(`inv.reason.${reason}`).toLowerCase() });
		amount = '';
		note = '';
		reason = '';
		loadList(location);
	}
</script>

<div class="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
	{#if canRecord}
		<section class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="waste-form">
			<h2 id="waste-form" class="mb-1 text-lg font-extrabold">{t('inv.waste.title')}</h2>
			<p class="mb-4 text-sm text-slate">{t('inv.waste.intro')}</p>
			{#if data.itemsState === 'error'}
				<!-- The stock list needs "See stock"; a role with only "Record wastage" can't load it (backend gap). -->
				<Notice kind="warning">{canView ? data.itemsError : t('inv.waste.no_list')}</Notice>
			{:else if data.itemsState === 'ready' && !data.active.length}
				<p class="rounded-xl bg-wash p-4 text-sm text-slate">{t('inv.waste.no_items')}</p>
			{:else}
				<form class="flex flex-col gap-4" onsubmit={save} novalidate>
					{#if done}<Notice kind="success">{done}</Notice>{/if}
					{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
					<Field id="waste-item" label={t('inv.waste.item')} error={fields.stock_item}>
						<select id="waste-item" class="input" bind:value={item} aria-invalid={fields.stock_item ? 'true' : undefined} disabled={data.itemsState !== 'ready'}>
							<option value="">{data.itemsState === 'ready' ? t('inv.waste.choose') : t('common.loading')}</option>
							{#each options as g (g.name)}
								<optgroup label={g.name || t('inv.stock.other')}>
									{#each g.rows as i (i.id)}<option value={i.id}>{i.name}</option>{/each}
								</optgroup>
							{/each}
						</select>
					</Field>
					<Field id="waste-qty" label={t('inv.waste.qty')} error={fields.qty}>
						<div class="relative">
							<input
								id="waste-qty"
								class="input pr-14 text-lg font-bold tabular"
								inputmode="decimal"
								autocomplete="off"
								bind:value={amount}
								aria-invalid={fields.qty ? 'true' : undefined}
								aria-describedby={picked ? 'waste-unit' : undefined}
							/>
							{#if picked}<span id="waste-unit" class="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-sm font-bold text-slate">{unitName(picked.unit ?? '')}</span>{/if}
						</div>
					</Field>
					<fieldset>
						<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('inv.waste.reason')}</legend>
						<div class="flex flex-wrap gap-2">
							{#each REASONS as r (r)}
								<button
									type="button"
									aria-pressed={reason === r}
									onclick={() => (reason = r)}
									class="min-h-11 rounded-full px-4 py-1.5 text-sm font-bold ring-1 transition {reason === r ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
								>{t(`inv.reason.${r}`)}</button>
							{/each}
						</div>
						{#if fields.reason}<p class="mt-1.5 text-sm text-danger" role="alert">{fields.reason}</p>{/if}
					</fieldset>
					<Field id="waste-note" label={t('inv.waste.note')} optional={t('common.optional')} error={fields.note}>
						<input id="waste-note" class="input" maxlength="200" placeholder={t('inv.waste.note_eg')} bind:value={note} />
					</Field>
					<Button type="submit" loading={saving} class="min-h-12 w-full text-base">{t('inv.waste.save')}</Button>
				</form>
			{/if}
		</section>
	{/if}

	{#if canView}
		<section class="min-w-0" aria-labelledby="waste-week" aria-busy={status === 'loading'}>
			<div class="mb-3 flex flex-wrap items-baseline justify-between gap-2">
				<h2 id="waste-week" class="text-lg font-extrabold">{t('inv.waste.week')}</h2>
				{#if list.length}<p class="font-bold tabular">{t('inv.waste.week_total', { amount: roundRupees(total) })}</p>{/if}
			</div>
			{#if status === 'loading' && !list.length}
				<p class="text-slate" role="status">{t('common.loading')}</p>
			{:else if status === 'error'}
				<LoadFailed message={listProblem} onretry={() => loadList(location)} />
			{:else if !list.length}
				<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('inv.waste.empty')}</p>
			{:else}
				<ul class="divide-y divide-rule rounded-2xl bg-paper px-4 ring-1 ring-rule">
					{#each list as m (m.id)}
						{@const v = value(m)}
						<li class="flex items-start justify-between gap-3 py-3">
							<span class="min-w-0">
								<span class="block font-bold">{m.stock_item_name} · <span class="tabular">{qty(Math.abs(m.qty), m.unit)}</span></span>
								<span class="block text-sm text-slate [overflow-wrap:anywhere]">
									{[m.reason ? t(`inv.reason.${m.reason}`) : '', m.note, m.by, dateLabel(m.at, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })].filter(Boolean).join(' · ')}
								</span>
							</span>
							<span class="shrink-0 font-bold tabular">{v !== null ? rupees(Math.round(v)) : '—'}</span>
						</li>
					{/each}
				</ul>
			{/if}
		</section>
	{/if}
</div>
