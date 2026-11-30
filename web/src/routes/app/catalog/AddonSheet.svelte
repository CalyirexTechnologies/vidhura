<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { groupByCategory, money, nextKey, parseMoney, type AddonGroup, type Category, type Item } from './catalog.ts';

	// Add or edit an add-on group: its options (sending the list replaces it; left-out options are switched off)
	// and the items that offer it (item_ids replaces the list).
	type PickRule = 'one' | 'upto' | 'any';
	type OptionRow = { key: number; id?: string; name: string; price: string; cost: string };
	type Draft = {
		name: string;
		pick: PickRule;
		upto: string;
		required: boolean;
		min: string;
		is_active: boolean;
		options: OptionRow[];
		itemIds: string[];
	};

	let { items, categories, onsaved }: { items: Item[]; categories: Category[]; onsaved: (message: string) => void } = $props();

	const PICKS: PickRule[] = ['one', 'upto', 'any'];
	const canCost = $derived(app.can('catalog.cost.view'));

	let open = $state(false);
	let editing = $state<AddonGroup | null>(null);
	let draft = $state<Draft>(blank());
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let busy = $state(false);
	let itemSearch = $state('');

	// Items on sale, plus any switched-off item this group still covers.
	const pickerSections = $derived.by(() => {
		const q = itemSearch.trim().toLowerCase();
		const list = items.filter(
			(i) => (i.is_active !== false || draft.itemIds.includes(i.id)) && (!q || i.name.toLowerCase().includes(q) || (i.code ?? '').toLowerCase() === q)
		);
		return groupByCategory(list, categories);
	});
	const pickerShown = $derived(pickerSections.flatMap((s) => s.items));
	const optionError = $derived(fields.modifiers ?? Object.entries(fields).find(([key]) => key.startsWith('modifiers'))?.[1] ?? '');
	const optionCols = $derived(canCost ? 'grid-cols-[minmax(0,1fr)_4.5rem_4.5rem_2.5rem]' : 'grid-cols-[minmax(0,1fr)_6rem_2.5rem]');

	function blank(): Draft {
		return {
			name: '',
			pick: 'one',
			upto: '2',
			required: false,
			min: '1',
			is_active: true,
			options: [
				{ key: nextKey(), name: '', price: '', cost: '' },
				{ key: nextKey(), name: '', price: '', cost: '' }
			],
			itemIds: []
		};
	}

	export function start(group: AddonGroup | null) {
		editing = group;
		if (group) {
			const max = group.max_select ?? 1;
			const min = group.min_select ?? 0;
			draft = {
				name: group.name,
				pick: max === 0 ? 'any' : max === 1 ? 'one' : 'upto',
				upto: max > 1 ? String(max) : '2',
				required: min >= 1,
				min: String(Math.max(1, min)),
				is_active: group.is_active ?? true,
				options: (group.modifiers ?? [])
					.filter((m) => m.is_active !== false)
					.map((m) => ({ key: nextKey(), id: m.id, name: m.name, price: money(m.price_delta_paise ?? 0), cost: money(m.cost_paise) })),
				itemIds: group.items.map((i) => i.id)
			};
		} else draft = blank();
		itemSearch = '';
		fields = {};
		formError = '';
		open = true;
	}

	const addOption = () => draft.options.push({ key: nextKey(), name: '', price: '', cost: '' });
	const removeOption = (key: number) => (draft.options = draft.options.filter((o) => o.key !== key));

	function toggleItem(id: string) {
		draft.itemIds = draft.itemIds.includes(id) ? draft.itemIds.filter((x) => x !== id) : [...draft.itemIds, id];
	}

	function tickShown() {
		draft.itemIds = [...new Set([...draft.itemIds, ...pickerShown.map((i) => i.id)])];
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const errors: FieldErrors = {};
		const name = draft.name.trim();
		if (!name) errors.name = t('catalog.addon.f.name_missing');

		let max = draft.pick === 'one' ? 1 : draft.pick === 'any' ? 0 : NaN;
		if (draft.pick === 'upto') {
			max = /^\d{1,2}$/.test(draft.upto.trim()) ? Number(draft.upto.trim()) : NaN;
			if (!(max >= 2)) errors.max_select = t('catalog.addon.f.upto_bad');
		}
		let min = 0;
		if (draft.required) {
			min = draft.pick === 'one' ? 1 : /^\d{1,2}$/.test(draft.min.trim()) ? Number(draft.min.trim()) : NaN;
			if (!(min >= 1)) errors.min_select = t('catalog.addon.f.min_bad');
			else if (max > 0 && min > max) errors.min_select = t('catalog.addon.f.min_over', { n: max });
		}

		const rows = draft.options
			.filter((o) => o.name.trim() || o.price.trim() || o.cost.trim())
			.map((o) => ({ ...o, paise: parseMoney(o.price), costPaise: canCost ? parseMoney(o.cost) : null }));
		if (!rows.length) errors.modifiers = t('catalog.addon.f.need_option');
		else if (rows.some((r) => !r.name.trim())) errors.modifiers = t('catalog.addon.f.option_name');
		else if (rows.some((r) => Number.isNaN(r.paise) || Number.isNaN(r.costPaise))) errors.modifiers = t('catalog.f.bad_money');

		if (Object.keys(errors).length) {
			fields = errors;
			formError = t('catalog.f.fix');
			return;
		}

		const body: components['schemas']['ModifierGroupRequest'] = {
			name,
			min_select: min,
			max_select: max,
			is_active: draft.is_active,
			modifiers: rows.map((r, i) => ({
				...(r.id ? { id: r.id } : {}),
				name: r.name.trim(),
				price_delta_paise: r.paise ?? 0,
				...(canCost ? { cost_paise: r.costPaise } : {}),
				position: i,
				is_active: true
			})),
			item_ids: draft.itemIds
		};

		busy = true;
		fields = {};
		formError = '';
		const target = editing;
		const res = target
			? await api.PATCH('/api/catalog/addon-groups/{id}/', { params: { path: { id: target.id } }, body }).catch(() => null)
			: await api.POST('/api/catalog/addon-groups/', { body }).catch(() => null);
		busy = false;
		if (!res?.data) {
			if (res?.response.status === 403) {
				formError = t('catalog.not_allowed');
				return;
			}
			const parsed = readError(res?.error);
			fields = parsed.fields;
			formError = parsed.message || (Object.keys(parsed.fields).length ? t('catalog.f.fix') : t('common.error'));
			return;
		}
		open = false;
		onsaved(t(target ? 'catalog.saved' : 'catalog.added', { name: res.data.name }));
	}
</script>

<Sheet bind:open title={editing ? t('catalog.addon.edit') : t('catalog.addon.add')}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}

		<Field id="ag-name" label={t('catalog.addon.f.name')} hint={t('catalog.addon.f.name_hint')} error={fields.name}>
			<input id="ag-name" class="input" maxlength="60" bind:value={draft.name} aria-invalid={fields.name ? 'true' : undefined} required />
		</Field>

		<fieldset class="flex flex-col gap-2">
			<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('catalog.addon.f.how_many')}</legend>
			<div class="grid grid-cols-3 gap-1 rounded-xl bg-wash p-1">
				{#each PICKS as p (p)}
					<button
						type="button"
						aria-pressed={draft.pick === p}
						onclick={() => (draft.pick = p)}
						class="rounded-lg px-2 py-2 text-sm font-bold transition {draft.pick === p ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}"
					>
						{t(`catalog.addon.f.pick_${p}`)}
					</button>
				{/each}
			</div>
			{#if draft.pick === 'upto'}
				<Field id="ag-upto" label={t('catalog.addon.f.upto')} error={fields.max_select}>
					<input id="ag-upto" class="input w-24 tabular" inputmode="numeric" maxlength="2" bind:value={draft.upto} aria-invalid={fields.max_select ? 'true' : undefined} />
				</Field>
			{:else if fields.max_select}
				<p class="text-sm text-danger" role="alert">{fields.max_select}</p>
			{/if}
		</fieldset>

		<div class="flex flex-col gap-2">
			<label class="flex items-start gap-2 text-sm font-semibold">
				<input type="checkbox" class="mt-0.5 size-4 accent-ink" bind:checked={draft.required} />
				<span>
					{t('catalog.addon.f.required')}
					<span class="block font-normal text-slate">{t('catalog.addon.f.required_hint')}</span>
				</span>
			</label>
			{#if draft.required && draft.pick !== 'one'}
				<Field id="ag-min" label={t('catalog.addon.f.min')} error={fields.min_select}>
					<input id="ag-min" class="input w-24 tabular" inputmode="numeric" maxlength="2" bind:value={draft.min} aria-invalid={fields.min_select ? 'true' : undefined} />
				</Field>
			{:else if fields.min_select}
				<p class="text-sm text-danger" role="alert">{fields.min_select}</p>
			{/if}
		</div>

		<fieldset class="flex flex-col gap-2">
			<legend class="text-sm font-semibold text-ink-2">{t('catalog.addon.options')}</legend>
			<p class="text-sm text-slate">{t('catalog.addon.f.options_hint')}</p>
			{#if draft.options.length}
				<div class="grid gap-2 text-xs font-semibold text-slate {optionCols}" aria-hidden="true">
					<span>{t('catalog.addon.f.option')}</span>
					<span>{t('catalog.addon.f.extra')}</span>
					{#if canCost}<span>{t('catalog.f.variant_cost')}</span>{/if}
				</div>
			{/if}
			{#each draft.options as o, i (o.key)}
				<div class="grid items-center gap-2 {optionCols}">
					<input class="input text-sm" maxlength="60" bind:value={o.name} aria-label={`${t('catalog.addon.f.option')} ${i + 1}`} />
					<input class="input text-sm tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={o.price} aria-label={`${t('catalog.addon.f.extra')} ${i + 1}`} />
					{#if canCost}
						<input class="input text-sm tabular" inputmode="decimal" autocomplete="off" bind:value={o.cost} aria-label={`${t('catalog.f.variant_cost')} ${i + 1}`} />
					{/if}
					<button
						type="button"
						class="grid size-10 place-items-center rounded-lg text-slate hover:bg-surface hover:text-danger"
						aria-label={`${t('catalog.addon.f.remove_option')} ${i + 1}`}
						onclick={() => removeOption(o.key)}
					>
						<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
							><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg
						>
					</button>
				</div>
			{/each}
			{#if optionError}<p class="text-sm text-danger" role="alert">{optionError}</p>{/if}
			<div><Button variant="ghost" onclick={addOption}>+ {t('catalog.addon.f.add_option')}</Button></div>
		</fieldset>

		<fieldset class="flex flex-col gap-2">
			<legend class="text-sm font-semibold text-ink-2">{t('catalog.addon.f.items')}</legend>
			<input type="search" class="input" placeholder={t('catalog.addon.f.items_search')} aria-label={t('catalog.addon.f.items_search')} bind:value={itemSearch} />
			<div class="flex flex-wrap items-center justify-between gap-2">
				<p class="text-sm font-semibold text-ink-2" aria-live="polite">{t('catalog.addon.f.items_count', { n: draft.itemIds.length })}</p>
				<div class="flex gap-1">
					{#if pickerShown.length}<Button variant="ghost" onclick={tickShown}>{t('catalog.addon.f.tick_shown')}</Button>{/if}
					{#if draft.itemIds.length}<Button variant="ghost" onclick={() => (draft.itemIds = [])}>{t('catalog.bulk.clear')}</Button>{/if}
				</div>
			</div>
			<div class="max-h-72 overflow-y-auto rounded-xl ring-1 ring-rule">
				{#each pickerSections as section (section.key)}
					<p class="sticky top-0 z-10 bg-surface px-3 py-1.5 text-xs font-bold text-slate uppercase">{section.name}</p>
					<ul>
						{#each section.items as i (i.id)}
							<li>
								<label class="flex min-h-11 items-center gap-3 px-3 py-1.5 hover:bg-wash">
									<input type="checkbox" class="size-4 shrink-0 accent-ink" checked={draft.itemIds.includes(i.id)} onchange={() => toggleItem(i.id)} />
									<span class="min-w-0 flex-1 truncate text-sm">{i.name}</span>
									{#if i.is_active === false}<span class="shrink-0 text-xs text-slate">{t('catalog.not_on_sale')}</span>{/if}
								</label>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="px-3 py-4 text-sm text-slate">{t('catalog.no_match')}</p>
				{/each}
			</div>
		</fieldset>

		<label class="flex items-center gap-2 text-sm font-semibold">
			<input type="checkbox" class="size-4 accent-ink" bind:checked={draft.is_active} />
			{t('catalog.addon.f.active')}
		</label>

		<!-- Save stays in view; the offset cancels the sheet's own padding so nothing shows below it. -->
		<div class="sticky -bottom-5 -mx-5 flex justify-end gap-2 border-t border-rule bg-paper px-5 py-3 sm:-bottom-6 sm:-mx-6 sm:px-6">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{t('common.save')}</Button>
		</div>
	</form>
</Sheet>
