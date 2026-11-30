<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { formatDateTime, formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import {
		daysLeft,
		KINDS,
		paiseInput,
		perUnit,
		qty,
		qtyInput,
		readNumber,
		run,
		sayProblem,
		UNITS,
		unitName,
		type Kind,
		type Level,
		type Movement,
		type StockItem,
		type Unit
	} from './inventory.ts';
	import StateBadge from './StateBadge.svelte';
	import type { StockData } from './stock.svelte.ts';

	// One stock item: its figures, what moved it lately and (for managers) its settings. With no id, a new item.
	let {
		open = $bindable(false),
		itemId,
		level,
		location,
		data,
		onsaved
	}: {
		open?: boolean;
		itemId: string | null;
		level: Level | null;
		location: string;
		data: StockData;
		onsaved: (item: StockItem) => void;
	} = $props();

	type Draft = {
		name: string;
		kind: Kind;
		unit: Unit;
		group: string;
		cost: string;
		par: string;
		warn: string;
		pack_size: string;
		pack_name: string;
		supplier: string;
		shelf: string;
		is_active: boolean;
	};

	const canManage = $derived(app.can('inventory.stock.manage'));
	const item = $derived(data.item(itemId));
	const isNew = $derived(!itemId);

	let editing = $state(false);
	let draft = $state<Draft>(blank());
	let fields = $state<FieldErrors>({});
	let problem = $state('');
	let saving = $state(false);
	let saved = $state('');

	let moves = $state<Movement[]>([]);
	let movesState = $state<'loading' | 'ready' | 'error'>('loading');
	let movesProblem = $state('');

	function blank(): Draft {
		return { name: '', kind: 'ingredient', unit: 'kg', group: '', cost: '', par: '', warn: '', pack_size: '1', pack_name: '', supplier: '', shelf: '', is_active: true };
	}

	function fromItem(i: StockItem): Draft {
		return {
			name: i.name,
			kind: i.kind ?? 'ingredient',
			unit: i.unit ?? 'kg',
			group: i.group ?? '',
			cost: paiseInput(i.cost_per_unit_paise),
			par: qtyInput(i.par_level),
			warn: qtyInput(i.warn_level),
			pack_size: qtyInput(i.pack_size ?? 1),
			pack_name: i.pack_name ?? '',
			supplier: i.supplier ?? '',
			shelf: i.shelf_life_days === null || i.shelf_life_days === undefined ? '' : String(i.shelf_life_days),
			is_active: i.is_active !== false
		};
	}

	function startEdit() {
		draft = item ? fromItem(item) : blank();
		fields = {};
		problem = '';
		saved = '';
		editing = true;
	}

	async function loadMoves(id: string, loc: string) {
		movesState = 'loading';
		const res = await run(api.GET('/api/inventory/items/{id}/movements/', { params: { path: { id }, query: { location: loc } } }));
		if (id !== itemId) return;
		if (res.data) {
			moves = res.data;
			movesState = 'ready';
		} else {
			movesProblem = sayProblem(res.problem);
			movesState = 'error';
		}
	}

	// Each time the sheet opens: fresh form, fresh history.
	$effect(() => {
		if (!open) return;
		const id = itemId;
		untrack(() => {
			data.loadItems();
			if (canManage) data.loadSuppliers();
			saved = '';
			problem = '';
			fields = {};
			moves = [];
			if (id) {
				editing = false;
				loadMoves(id, location);
			} else {
				draft = blank();
				editing = true;
			}
		});
	});

	/** A number field: blank is null; returns undefined (and notes the field) when it is not a usable number. */
	function number(text: string, key: string, errors: FieldErrors, { positive = false } = {}): number | null | undefined {
		const n = readNumber(text);
		if (n === null) return null;
		if (Number.isNaN(n) || n < 0 || (positive && n === 0)) {
			errors[key] = positive ? t('inv.f.more_than_zero') : t('inv.f.number');
			return undefined;
		}
		return n;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const errors: FieldErrors = {};
		if (!draft.name.trim()) errors.name = t('inv.f.name_needed');
		const cost = number(draft.cost, 'cost_per_unit_paise', errors);
		const par = number(draft.par, 'par_level', errors);
		const warn = number(draft.warn, 'warn_level', errors);
		const pack = number(draft.pack_size, 'pack_size', errors, { positive: true });
		const shelf = number(draft.shelf, 'shelf_life_days', errors);
		if (shelf !== null && shelf !== undefined && !Number.isInteger(shelf)) errors.shelf_life_days = t('inv.f.whole_days');
		fields = errors;
		if (Object.keys(errors).length) return;
		const body = {
			name: draft.name.trim(),
			kind: draft.kind,
			unit: draft.unit,
			group: draft.group.trim(),
			cost_per_unit_paise: cost === null || cost === undefined ? null : Math.round(cost * 10000) / 100,
			par_level: par ?? null,
			warn_level: warn ?? null,
			pack_size: pack ?? 1,
			pack_name: draft.pack_name.trim(),
			supplier: draft.supplier || null,
			shelf_life_days: shelf ?? null,
			is_active: draft.is_active
		};
		saving = true;
		problem = '';
		const res = itemId
			? await run(api.PATCH('/api/inventory/items/{id}/', { params: { path: { id: itemId } }, body }))
			: await run(api.POST('/api/inventory/items/', { body }));
		saving = false;
		if (!res.data) {
			fields = res.problem.fields;
			problem = res.problem.message || (Object.keys(fields).length ? t('inv.f.check') : t('common.error'));
			return;
		}
		data.putItem(res.data);
		onsaved(res.data);
		if (isNew || res.data.is_active === false) {
			open = false;
			return;
		}
		editing = false;
		saved = t('inv.item.saved');
	}

	function moveDetail(m: Movement): string {
		return [
			m.kind === 'sale' && m.bill_number ? t('inv.mv.bill', { bill: m.bill_number }) : '',
			m.reason ? t(`inv.reason.${m.reason}`) : '',
			m.note,
			m.by
		]
			.filter(Boolean)
			.join(' · ');
	}

	/** A daily average needs no more than two or three figures: 4.3 L, 0.23 kg. */
	const rough = (v: number) => (v >= 10 ? Math.round(v) : v >= 1 ? Math.round(v * 10) / 10 : Math.round(v * 100) / 100);
	const signed = (m: Movement) => `${m.qty > 0 ? '+' : '−'}${qty(Math.abs(m.qty), m.unit)}`;
	const usual = $derived(level ? (level.par_level ?? level.suggested_par) : null);
</script>

<Sheet bind:open title={isNew ? t('inv.item.new') : (item?.name ?? level?.name ?? '')}>
	<div class="flex flex-col gap-5">
		{#if saved}<Notice kind="success">{saved}</Notice>{/if}

		{#if !isNew && !editing}
			{#if level}
				<div class="flex flex-wrap items-center gap-2">
					<StateBadge state={level.state} />
					{#if level.days_left !== null && level.on_hand > 0}<span class="text-sm font-semibold text-ink-2">{daysLeft(level.days_left)}</span>{/if}
				</div>
				<dl class="grid grid-cols-2 gap-x-4 gap-y-3 rounded-xl bg-wash p-4 text-sm">
					<div>
						<dt class="text-xs text-slate">{t('inv.item.on_hand')}</dt>
						<dd class="text-lg font-extrabold tabular">{qty(level.on_hand, level.unit)}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('inv.item.per_day')}</dt>
						<dd class="text-lg font-extrabold tabular">{level.use_per_day ? qty(rough(level.use_per_day), level.unit) : '—'}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{level.par_level !== null ? t('inv.item.keep') : t('inv.item.suggested')}</dt>
						<dd class="font-bold tabular">{usual !== null ? qty(usual, level.unit) : '—'}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('inv.item.warn')}</dt>
						<dd class="font-bold tabular">{level.warn_level !== null ? qty(level.warn_level, level.unit) : '—'}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('inv.item.cost')}</dt>
						<dd class="font-bold tabular">{perUnit(level.cost_per_unit_paise, level.unit)}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('inv.item.value')}</dt>
						<dd class="font-bold tabular">{rupees(level.value_paise)}</dd>
					</div>
					{#if level.reorder_qty > 0}
						<div class="col-span-2">
							<dt class="text-xs text-slate">{t('inv.item.reorder')}</dt>
							<dd class="font-bold tabular">
								{qty(level.reorder_qty, level.unit)}{level.reorder_cost_paise ? ` · ${t('inv.about', { amount: rupees(level.reorder_cost_paise) })}` : ''}
							</dd>
						</div>
					{/if}
				</dl>
				{#if level.par_level === null && level.suggested_par !== null}
					<p class="flex items-start gap-2 rounded-xl bg-accent-100 p-3 text-sm font-semibold text-accent-txt">
						<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d="M10 1.5l1.6 4.4 4.4 1.6-4.4 1.6L10 13.5l-1.6-4.4L4 7.5l4.4-1.6L10 1.5Zm5 10 .8 2.2 2.2.8-2.2.8L15 17.5l-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" /></svg>
						{t('inv.item.suggest_note', { qty: qty(level.suggested_par, level.unit) })}
					</p>
				{/if}
			{/if}

			{#if item}
				<dl class="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
					<div>
						<dt class="text-xs text-slate">{t('inv.f.supplier')}</dt>
						<dd class="font-semibold">{item.supplier_name || t('inv.item.no_supplier')}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('inv.item.pack')}</dt>
						<dd class="font-semibold">{item.pack_name ? `${item.pack_name} (${qty(item.pack_size ?? 1, item.unit ?? 'kg')})` : qty(item.pack_size ?? 1, item.unit ?? 'kg')}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('inv.f.group')}</dt>
						<dd class="font-semibold">{item.group || '—'}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('inv.item.used_in')}</dt>
						<dd class="font-semibold">{item.sold_item_name ? t('inv.item.sold_as', { name: item.sold_item_name }) : item.used_in === 0 ? t('inv.item.recipes_none') : item.used_in === 1 ? t('inv.item.recipes_one') : t('inv.item.recipes', { n: formatNumber(item.used_in) })}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('inv.f.shelf')}</dt>
						<dd class="font-semibold">{item.shelf_life_days ? (item.shelf_life_days === 1 ? t('inv.item.keeps_one') : t('inv.item.keeps', { n: formatNumber(item.shelf_life_days) })) : t('inv.item.keeps_unset')}</dd>
					</div>
				</dl>
			{/if}

			{#if data.itemsState === 'error'}
				<Notice kind="danger">{data.itemsError}</Notice>
				<div><Button variant="secondary" onclick={() => data.loadItems(true)}>{t('common.retry')}</Button></div>
			{:else if canManage && item}
				<div><Button variant="secondary" onclick={startEdit}>{t('inv.item.edit')}</Button></div>
			{/if}

			<section aria-labelledby="inv-moves">
				<h3 id="inv-moves" class="mb-2 font-extrabold">{t('inv.item.history')}</h3>
				{#if movesState === 'loading'}
					<p class="text-sm text-slate" role="status">{t('common.loading')}</p>
				{:else if movesState === 'error'}
					<Notice kind="danger">{movesProblem}</Notice>
				{:else if !moves.length}
					<p class="rounded-xl bg-wash p-4 text-sm text-slate">{t('inv.item.history_empty')}</p>
				{:else}
					<ul class="divide-y divide-rule">
						{#each moves as m (m.id)}
							<li class="flex items-start justify-between gap-3 py-2.5 text-sm">
								<span class="min-w-0">
									<span class="block font-bold">{t(`inv.mv.${m.kind}`)}</span>
									<span class="block text-slate [overflow-wrap:anywhere]">{formatDateTime(m.at)}{moveDetail(m) ? ` · ${moveDetail(m)}` : ''}</span>
								</span>
								<span class="shrink-0 font-bold tabular {m.qty > 0 ? 'text-success' : 'text-ink'}">{signed(m)}</span>
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		{:else}
			<form class="flex flex-col gap-4" onsubmit={save} novalidate>
				{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
				<Field id="si-name" label={t('inv.f.name')} error={fields.name}>
					<input id="si-name" class="input" maxlength="120" bind:value={draft.name} aria-invalid={fields.name ? 'true' : undefined} />
				</Field>
				<div class="grid grid-cols-2 gap-3">
					<Field id="si-unit" label={t('inv.f.unit')} hint={t('inv.f.unit_hint')} error={fields.unit}>
						<select id="si-unit" class="input" bind:value={draft.unit}>
							{#each UNITS as u (u)}<option value={u}>{t(`inv.unit_long.${u}`)}</option>{/each}
						</select>
					</Field>
					<Field id="si-kind" label={t('inv.f.kind')} error={fields.kind}>
						<select id="si-kind" class="input" bind:value={draft.kind}>
							{#each KINDS as k (k)}<option value={k}>{t(`inv.kind.${k}`)}</option>{/each}
						</select>
					</Field>
				</div>
				<Field id="si-group" label={t('inv.f.group')} optional={t('common.optional')} hint={t('inv.f.group_hint')} error={fields.group}>
					<input id="si-group" class="input" maxlength="40" list="si-groups" bind:value={draft.group} />
					<datalist id="si-groups">{#each data.groups as g (g)}<option value={g}></option>{/each}</datalist>
				</Field>
				<Field id="si-cost" label={t('inv.f.cost', { unit: t(`inv.unit1.${draft.unit}`) })} optional={t('common.optional')} hint={t('inv.f.cost_hint')} error={fields.cost_per_unit_paise}>
					<input id="si-cost" class="input tabular" inputmode="decimal" autocomplete="off" bind:value={draft.cost} aria-invalid={fields.cost_per_unit_paise ? 'true' : undefined} />
				</Field>
				<div class="grid grid-cols-2 gap-3">
					<Field id="si-par" label={t('inv.f.par', { unit: unitName(draft.unit) })} optional={t('common.optional')} error={fields.par_level}>
						<input
							id="si-par"
							class="input tabular"
							inputmode="decimal"
							autocomplete="off"
							placeholder={level?.suggested_par ? qtyInput(level.suggested_par) : ''}
							bind:value={draft.par}
							aria-invalid={fields.par_level ? 'true' : undefined}
						/>
					</Field>
					<Field id="si-warn" label={t('inv.f.warn', { unit: unitName(draft.unit) })} optional={t('common.optional')} error={fields.warn_level}>
						<input id="si-warn" class="input tabular" inputmode="decimal" autocomplete="off" bind:value={draft.warn} aria-invalid={fields.warn_level ? 'true' : undefined} />
					</Field>
				</div>
				<p class="-mt-2 text-sm text-slate">{level?.suggested_par ? t('inv.f.par_hint_suggest', { qty: qty(level.suggested_par, draft.unit) }) : t('inv.f.par_hint')}</p>
				<div class="grid grid-cols-2 gap-3">
					<Field id="si-pack" label={t('inv.f.pack_size', { unit: unitName(draft.unit) })} error={fields.pack_size}>
						<input id="si-pack" class="input tabular" inputmode="decimal" autocomplete="off" bind:value={draft.pack_size} aria-invalid={fields.pack_size ? 'true' : undefined} />
					</Field>
					<Field id="si-pack-name" label={t('inv.f.pack_name')} optional={t('common.optional')} error={fields.pack_name}>
						<input id="si-pack-name" class="input" maxlength="40" placeholder={t('inv.f.pack_name_eg')} bind:value={draft.pack_name} />
					</Field>
				</div>
				<Field id="si-supplier" label={t('inv.f.supplier')} optional={t('common.optional')} error={fields.supplier}>
					<select id="si-supplier" class="input" bind:value={draft.supplier}>
						<option value="">{t('inv.item.no_supplier')}</option>
						{#each data.suppliers.filter((s) => s.is_active !== false || s.id === draft.supplier) as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
					</select>
				</Field>
				<Field id="si-shelf" label={t('inv.f.shelf')} optional={t('common.optional')} hint={t('inv.f.shelf_hint')} error={fields.shelf_life_days}>
					<input id="si-shelf" class="input tabular" inputmode="numeric" autocomplete="off" bind:value={draft.shelf} aria-invalid={fields.shelf_life_days ? 'true' : undefined} />
				</Field>
				{#if !isNew}
					<label class="flex min-h-11 items-start gap-3 rounded-xl bg-wash p-3">
						<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.is_active} />
						<span>
							<span class="block font-semibold">{t('inv.f.active')}</span>
							<span class="block text-sm text-slate">{t('inv.f.active_hint')}</span>
						</span>
					</label>
				{/if}
				<div class="flex flex-wrap justify-end gap-2">
					<Button variant="ghost" onclick={() => (isNew ? (open = false) : (editing = false))}>{t('common.cancel')}</Button>
					<Button type="submit" loading={saving}>{isNew ? t('inv.item.add') : t('common.save')}</Button>
				</div>
			</form>
		{/if}
	</div>
</Sheet>
