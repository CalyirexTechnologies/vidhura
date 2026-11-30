<script lang="ts">
	import type { Snippet } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber, percent } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import ComboEditor from './ComboEditor.svelte';
	import LocationPrices from './LocationPrices.svelte';
	import PriceHistory from './PriceHistory.svelte';
	import {
		comboBody,
		comboDraft,
		liveVariants,
		locationPricesOf,
		money,
		nextKey,
		parseMoney,
		photoProblem,
		ruleText,
		timeValue,
		uploadPhoto,
		type AddonGroup,
		type Category,
		type ComboDraft,
		type Item,
		type Kind
	} from './catalog.ts';

	// Add or edit one item. Saving sends the item first, then (only what changed) its photo, combo set-up,
	// location prices and add-on groups. If a later step fails the item is kept and the sheet stays open.
	type VariantDraft = { key: number; id?: string; name: string; price: string; cost: string };
	type Draft = {
		name: string;
		kind: Kind;
		category: string;
		price: string;
		cost: string;
		tax_bp: number;
		inclusive: 'follow' | 'yes' | 'no';
		hsn: string;
		duration: string;
		code: string;
		barcode: string;
		description: string;
		is_open_price: boolean;
		is_active: boolean;
		from: string;
		until: string;
		variants: VariantDraft[];
	};
	type Section = 'addons' | 'combo' | 'locations' | 'history';
	type LocationPriceIn = components['schemas']['LocationPriceInRequest'];

	let {
		categories,
		items,
		groups,
		onsaved
	}: { categories: Category[]; items: Item[]; groups: AddonGroup[]; onsaved: (message: string) => void } = $props();

	// GST rates the server accepts, in basis points (500 = 5%).
	const GST_BP = [0, 25, 300, 500, 1200, 1800, 2800, 4000];
	const KINDS: Kind[] = ['product', 'service'];

	const canPrice = $derived(app.can('catalog.prices.manage'));
	const canCost = $derived(app.can('catalog.cost.view'));
	const locations = $derived(app.session?.locations ?? []);
	const multiLocation = $derived(locations.length > 1);
	const addLabel = $derived(tFirst([`catalog.add.${app.template}`, 'catalog.add'], 'Add'));

	let open = $state(false);
	let editing = $state<Item | null>(null);
	let draft = $state<Draft>(blankDraft());
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let busy = $state(false);
	let sections = $state<Record<Section, boolean>>({ addons: false, combo: false, locations: false, history: false });

	// A photo picked here is uploaded when the item is saved.
	let photoFile = $state<File | null>(null);
	let photoPreview = $state('');
	let photoError = $state('');

	// What each extra looked like when the sheet opened, so only real changes are sent.
	let addonIds = $state<string[]>([]);
	let addonStart: string[] = [];
	let combo = $state<ComboDraft>(comboDraft(null));
	let comboStart = '';
	let comboError = $state('');
	let lpValues = $state<Record<string, string>>({});
	let lpStart = '';
	let lpError = $state('');

	const variantError = $derived(
		fields.variants ?? Object.entries(fields).find(([key]) => key.startsWith('variants'))?.[1] ?? ''
	);
	const draftCategory = $derived(categories.find((c) => c.id === draft.category));
	const followLabel = $derived(
		t('catalog.f.inclusive_follow', {
			value: (draftCategory?.tax_inclusive ?? true) ? t('catalog.cat.gst_in') : t('catalog.cat.gst_extra')
		})
	);
	const priceLocked = $derived(!!editing && !canPrice);
	const marginPreview = $derived.by(() => {
		if (!canCost) return null;
		const price = parseMoney(draft.price);
		const cost = parseMoney(draft.cost);
		if (!price || cost === null || Number.isNaN(cost)) return null;
		const inclusive = draft.inclusive === 'follow' ? (draftCategory?.tax_inclusive ?? true) : draft.inclusive === 'yes';
		const net = inclusive ? (price * 10000) / (10000 + draft.tax_bp) : price;
		return Math.round(((net - cost) * 1000) / net) / 10;
	});
	const sizeRows = $derived(draft.variants.filter((v) => v.name.trim() || v.price.trim() || v.cost.trim()));
	// Switched-off add-on groups are listed only while this item still uses them.
	const addonChoices = $derived(groups.filter((g) => g.is_active !== false || addonIds.includes(g.id)));
	const lpCount = $derived(Object.values(lpValues).filter((v) => v.trim()).length);

	const gstRate = (bp: number) => `${formatNumber(bp / 100, 2)}%`;

	function blankDraft(): Draft {
		return {
			name: '',
			kind: ['salon', 'services', 'gym'].includes(app.template) ? 'service' : 'product',
			category: '',
			price: '',
			cost: '',
			tax_bp: 500,
			inclusive: 'follow',
			hsn: '',
			duration: '',
			code: '',
			barcode: '',
			description: '',
			is_open_price: false,
			is_active: true,
			from: '',
			until: '',
			variants: []
		};
	}

	/** Location prices as a sorted list of filled boxes, to tell whether anything changed. */
	const lpSnapshot = (values: Record<string, string>) =>
		JSON.stringify(
			Object.entries(values)
				.filter(([, v]) => v.trim())
				.map(([k, v]) => [k, v.trim()])
				.sort()
		);

	function setPhoto(file: File | null, preview: string) {
		if (photoPreview.startsWith('blob:')) URL.revokeObjectURL(photoPreview);
		photoFile = file;
		photoPreview = preview;
	}

	export function start(item: Item | null, category = '') {
		editing = item;
		draft = item
			? {
					name: item.name,
					kind: item.kind ?? 'product',
					category: item.category ?? '',
					price: money(item.price_paise),
					cost: money(item.cost_paise),
					tax_bp: item.tax_bp ?? 500,
					inclusive: item.tax_inclusive === null || item.tax_inclusive === undefined ? 'follow' : item.tax_inclusive ? 'yes' : 'no',
					hsn: item.hsn_code ?? '',
					duration: item.duration_min ? String(item.duration_min) : '',
					code: item.code ?? '',
					barcode: item.barcode ?? '',
					description: item.description ?? '',
					is_open_price: item.is_open_price ?? false,
					is_active: item.is_active ?? true,
					from: timeValue(item.available_from),
					until: timeValue(item.available_until),
					variants: liveVariants(item).map((v) => ({
						key: nextKey(),
						id: v.id,
						name: v.name,
						price: money(v.price_paise),
						cost: money(v.cost_paise)
					}))
				}
			: { ...blankDraft(), category };

		setPhoto(null, item?.photo_url ?? '');
		photoError = '';

		addonIds = item ? groups.filter((g) => g.items.some((i) => i.id === item.id)).map((g) => g.id) : [];
		addonStart = [...addonIds];

		combo = comboDraft(item);
		comboStart = JSON.stringify(comboBody(combo).body);
		comboError = '';

		const values: Record<string, string> = {};
		const inScope = new Set(locations.map((l) => l.id));
		for (const lp of item ? locationPricesOf(item) : []) {
			if (!inScope.has(lp.location)) continue;
			const key = lp.variant ? draft.variants.find((v) => v.id === lp.variant)?.key : 'base';
			if (key !== undefined) values[`${lp.location}|${key}`] = money(lp.price_paise);
		}
		lpValues = values;
		lpStart = lpSnapshot(values);
		lpError = '';

		sections = { addons: addonIds.length > 0, combo: !!item?.is_combo, locations: Object.keys(values).length > 0, history: false };
		fields = {};
		formError = '';
		open = true;
	}

	function addVariant() {
		draft.variants = [...draft.variants, { key: nextKey(), name: '', price: '', cost: '' }];
	}

	function removeVariant(key: number) {
		draft.variants = draft.variants.filter((v) => v.key !== key);
	}

	function pickPhoto(event: Event & { currentTarget: HTMLInputElement }) {
		const file = event.currentTarget.files?.[0];
		event.currentTarget.value = '';
		if (!file) return;
		photoError = photoProblem(file);
		if (!photoError) setPhoto(file, URL.createObjectURL(file));
	}

	function clearHours() {
		draft.from = '';
		draft.until = '';
	}

	function toggleAddon(id: string) {
		addonIds = addonIds.includes(id) ? addonIds.filter((x) => x !== id) : [...addonIds, id];
	}

	/** Size keys -> ids on the saved item. Sizes go up in order with position = row number. */
	function variantIds(rows: VariantDraft[], saved: Item): Map<number, string> {
		const live = liveVariants(saved);
		const out = new Map<number, string>();
		rows.forEach((r, i) => {
			const name = r.name.trim();
			const match =
				(r.id && live.find((v) => v.id === r.id)) ||
				live.find((v) => v.position === i && v.name === name) ||
				live.find((v) => v.name === name);
			if (match?.id) out.set(r.key, match.id);
		});
		return out;
	}

	function locationBody(saved: Item, ids: Map<number, string>): LocationPriceIn[] {
		const inScope = new Set(locations.map((l) => l.id));
		// Prices at locations this person does not work at are kept as they are.
		const rows: LocationPriceIn[] = locationPricesOf(saved)
			.filter((lp) => !inScope.has(lp.location))
			.map((lp) => ({ location: lp.location, variant: lp.variant, price_paise: lp.price_paise }));
		for (const loc of locations) {
			if (sizeRows.length) {
				for (const v of sizeRows) {
					const paise = parseMoney(lpValues[`${loc.id}|${v.key}`] ?? '');
					const id = ids.get(v.key);
					if (paise && id) rows.push({ location: loc.id, variant: id, price_paise: paise });
				}
			} else {
				const paise = parseMoney(lpValues[`${loc.id}|base`] ?? '');
				if (paise) rows.push({ location: loc.id, variant: null, price_paise: paise });
			}
		}
		return rows;
	}

	function problem(res: { response: Response; error?: unknown } | null, fallback: string): string {
		if (res?.response.status === 403) return t('catalog.not_allowed');
		const parsed = readError(res?.error);
		return parsed.message || Object.values(parsed.fields)[0] || fallback;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const errors: FieldErrors = {};

		const rows = sizeRows.map((v) => ({ ...v, paise: parseMoney(v.price), costPaise: canCost ? parseMoney(v.cost) : null }));
		if (rows.some((r) => !r.name.trim() || r.paise === null)) errors.variants = t('catalog.f.variant_missing');
		else if (rows.some((r) => Number.isNaN(r.paise) || Number.isNaN(r.costPaise))) errors.variants = t('catalog.f.bad_money');

		let price = parseMoney(draft.price);
		if (price === null) {
			// With sizes the base price can be left empty: the cheapest size stands in for it.
			const sizePrices = rows.map((r) => r.paise).filter((p): p is number => p !== null && !Number.isNaN(p));
			if (sizePrices.length) price = Math.min(...sizePrices);
			else if (draft.is_open_price) price = 0;
			else errors.price_paise = t('catalog.f.need_price');
		} else if (Number.isNaN(price)) errors.price_paise = t('catalog.f.bad_money');

		const cost = canCost ? parseMoney(draft.cost) : null;
		if (cost !== null && Number.isNaN(cost)) errors.cost_paise = t('catalog.f.bad_money');

		const hsn = draft.hsn.trim();
		if (hsn && !/^(\d{4}|\d{6}|\d{8})$/.test(hsn)) errors.hsn_code = t('catalog.f.hsn_bad');

		let duration: number | null = null;
		const minutes = draft.duration.trim();
		if (draft.kind === 'service' && minutes) {
			duration = /^\d{1,4}$/.test(minutes) ? Number(minutes) : NaN;
			if (Number.isNaN(duration)) errors.duration_min = t('catalog.f.duration_bad');
		}

		if (draft.from && draft.until && draft.from === draft.until) errors.available_until = t('catalog.hours.same');

		const comboCheck = comboBody(combo);
		comboError = comboCheck.error;
		if (comboError) sections.combo = true;

		lpError = '';
		if (multiLocation && canPrice) {
			const bad = Object.values(lpValues).some((text) => {
				const paise = parseMoney(text);
				return paise !== null && (Number.isNaN(paise) || paise < 1);
			});
			if (bad) {
				lpError = t('catalog.f.bad_money');
				sections.locations = true;
			}
		}

		if (Object.keys(errors).length || comboError || lpError) {
			fields = errors;
			formError = t('catalog.f.fix');
			return;
		}

		const body: components['schemas']['PatchedItemRequest'] = {
			name: draft.name.trim(),
			kind: draft.kind,
			category: draft.category || null,
			description: draft.description.trim(),
			code: draft.code.trim(),
			barcode: draft.barcode.trim(),
			price_paise: price ?? 0,
			tax_bp: draft.tax_bp,
			tax_inclusive: draft.inclusive === 'follow' ? null : draft.inclusive === 'yes',
			hsn_code: hsn,
			duration_min: draft.kind === 'service' ? duration : null,
			is_open_price: draft.is_open_price,
			is_active: draft.is_active,
			available_from: draft.from || null,
			available_until: draft.until || null,
			// Sizes left out are switched off by the server. Costs go only to roles that may see them.
			variants: rows.map((r, i) => ({
				...(r.id ? { id: r.id } : {}),
				name: r.name.trim(),
				price_paise: r.paise ?? 0,
				...(canCost ? { cost_paise: r.costPaise } : {}),
				position: i,
				is_active: true
			})),
			...(canCost ? { cost_paise: cost } : {})
		};
		if (priceLocked) delete body.price_paise;

		busy = true;
		fields = {};
		formError = '';
		const target = editing;
		const res = target
			? await api.PATCH('/api/catalog/items/{id}/', { params: { path: { id: target.id } }, body }).catch(() => null)
			: await api
					.POST('/api/catalog/items/', { body: { ...body, name: draft.name.trim(), price_paise: price ?? 0 } })
					.catch(() => null);

		if (!res?.data) {
			busy = false;
			if (res?.response.status === 403) {
				formError = t('catalog.not_allowed');
				return;
			}
			const parsed = readError(res?.error);
			fields = parsed.fields;
			formError = parsed.message || (Object.keys(parsed.fields).length ? t('catalog.f.fix') : t('common.error'));
			return;
		}

		let saved = res.data;
		// From here on the item exists: a second Save edits it instead of adding another.
		editing = saved;
		const ids = variantIds(sizeRows, saved);
		for (const v of draft.variants) v.id = ids.get(v.key) ?? v.id;

		const problems: string[] = [];

		if (photoFile) {
			const r = await uploadPhoto(saved.id, photoFile);
			if (r?.data) {
				saved = r.data;
				setPhoto(null, saved.photo_url);
			} else problems.push(problem(r, t('catalog.photo.failed')));
		}

		const comboNow = JSON.stringify(comboCheck.body);
		if (comboNow !== comboStart) {
			const r = await api
				.PUT('/api/catalog/item-extras/{id}/combo/', { params: { path: { id: saved.id } }, body: comboCheck.body })
				.catch(() => null);
			if (r?.data) {
				saved = r.data;
				comboStart = comboNow;
			} else {
				problems.push(problem(r, t('catalog.combo.failed')));
				sections.combo = true;
			}
		}

		if (multiLocation && canPrice) {
			const now = lpSnapshot(lpValues);
			if (now !== lpStart) {
				const r = await api
					.PUT('/api/catalog/item-extras/{id}/location-prices/', { params: { path: { id: saved.id } }, body: locationBody(saved, ids) })
					.catch(() => null);
				if (r?.data) {
					saved = r.data;
					lpStart = now;
				} else {
					problems.push(problem(r, t('catalog.loc.failed')));
					sections.locations = true;
				}
			}
		}

		const savedId = saved.id;
		for (const g of groups) {
			const was = addonStart.includes(g.id);
			const now = addonIds.includes(g.id);
			if (was === now) continue;
			const others = g.items.map((i) => i.id).filter((id) => id !== savedId);
			const r = await api
				.PATCH('/api/catalog/addon-groups/{id}/', { params: { path: { id: g.id } }, body: { item_ids: now ? [...others, savedId] : others } })
				.catch(() => null);
			if (r?.data) addonStart = now ? [...addonStart, g.id] : addonStart.filter((x) => x !== g.id);
			else {
				problems.push(problem(r, t('catalog.addons.failed', { name: g.name })));
				sections.addons = true;
			}
		}

		busy = false;
		editing = saved;
		if (problems.length) {
			formError = `${t('catalog.partly_saved', { name: saved.name })} ${[...new Set(problems)].join(' ')}`;
			onsaved('');
			return;
		}
		open = false;
		onsaved(t(target ? 'catalog.saved' : 'catalog.added', { name: saved.name }));
	}
</script>

{#snippet section(key: Section, title: string, summary: string, body: Snippet)}
	<details class="group rounded-xl ring-1 ring-rule" bind:open={sections[key]}>
		<summary class="flex min-h-12 cursor-pointer list-none items-center justify-between gap-3 rounded-xl px-4 py-2.5 hover:bg-wash [&::-webkit-details-marker]:hidden">
			<span class="font-bold">{title}</span>
			<span class="flex items-center gap-2 text-sm text-slate">
				{summary}
				<svg viewBox="0 0 20 20" class="size-4 transition group-open:rotate-180" fill="currentColor" aria-hidden="true"
					><path fill-rule="evenodd" d="M5.22 7.22a.75.75 0 0 1 1.06 0L10 10.94l3.72-3.72a.75.75 0 1 1 1.06 1.06l-4.25 4.25a.75.75 0 0 1-1.06 0L5.22 8.28a.75.75 0 0 1 0-1.06Z" clip-rule="evenodd" /></svg
				>
			</span>
		</summary>
		<div class="border-t border-rule p-4">{@render body()}</div>
	</details>
{/snippet}

{#snippet addonsBody()}
	{#if !addonChoices.length}
		<p class="text-sm text-slate">{groups.length ? t('catalog.addons.all_off') : t('catalog.addons.none_yet')}</p>
	{:else}
		<p class="mb-2 text-sm text-slate">{t('catalog.addons.pick')}</p>
		<ul class="flex flex-col gap-1">
			{#each addonChoices as g (g.id)}
				{@const options = (g.modifiers ?? []).filter((m) => m.is_active !== false)}
				<li>
					<label class="flex items-start gap-3 rounded-lg p-2 hover:bg-wash">
						<input type="checkbox" class="mt-0.5 size-4 shrink-0 accent-ink" checked={addonIds.includes(g.id)} onchange={() => toggleAddon(g.id)} />
						<span class="min-w-0">
							<span class="font-semibold">{g.name}</span>
							{#if g.is_active === false}<span class="text-sm text-slate"> ({t('catalog.addon.off')})</span>{/if}
							<span class="block text-sm text-slate">{ruleText(g.max_select)} · {options.map((m) => m.name).join(', ')}</span>
						</span>
					</label>
				</li>
			{/each}
		</ul>
	{/if}
{/snippet}

{#snippet comboBodySnippet()}
	<ComboEditor bind:draft={combo} {items} {categories} selfId={editing?.id ?? ''} error={comboError} />
{/snippet}

{#snippet locationsBody()}
	<LocationPrices
		bind:values={lpValues}
		{locations}
		sizes={sizeRows}
		basePrice={draft.price}
		disabled={!canPrice}
		error={lpError}
	/>
{/snippet}

{#snippet historyBody()}
	<!-- Loaded only once the section is opened. -->
	{#if editing && sections.history}
		{#key editing.id}<PriceHistory itemId={editing.id} />{/key}
	{/if}
{/snippet}

<Sheet bind:open title={editing ? t('catalog.edit') : addLabel}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}

		<Field id="it-name" label={t('catalog.f.name')} error={fields.name}>
			<input id="it-name" class="input" maxlength="120" bind:value={draft.name} aria-invalid={fields.name ? 'true' : undefined} required />
		</Field>

		<div class="flex flex-col gap-1.5">
			<span class="text-sm font-semibold text-ink-2">{t('catalog.photo.label')} <span class="font-normal text-slate">({t('common.optional')})</span></span>
			<div class="flex items-center gap-4">
				<div class="grid size-20 shrink-0 place-items-center overflow-hidden rounded-xl bg-wash ring-1 ring-rule">
					{#if photoPreview}
						<img src={photoPreview} alt={t('catalog.photo.preview', { name: draft.name || addLabel })} class="size-full object-cover" />
					{:else}
						<svg viewBox="0 0 20 20" class="size-7 text-rule-2" fill="currentColor" aria-hidden="true"
							><path
								fill-rule="evenodd"
								d="M1 5.25A2.25 2.25 0 0 1 3.25 3h13.5A2.25 2.25 0 0 1 19 5.25v9.5A2.25 2.25 0 0 1 16.75 17H3.25A2.25 2.25 0 0 1 1 14.75v-9.5Zm1.5 5.81v3.69c0 .41.34.75.75.75h13.5a.75.75 0 0 0 .75-.75v-2.69l-2.22-2.22a.75.75 0 0 0-1.06 0l-1.91 1.91.47.47a.75.75 0 1 1-1.06 1.06L6.53 8.091a.75.75 0 0 0-1.06 0L2.5 11.06Zm10-3.56a1.25 1.25 0 1 1 2.5 0 1.25 1.25 0 0 1-2.5 0Z"
								clip-rule="evenodd"
							/></svg
						>
					{/if}
				</div>
				<div class="flex min-w-0 flex-col items-start gap-1">
					<label
						class="inline-flex min-h-10 cursor-pointer items-center justify-center rounded-lg bg-paper px-4 py-2 text-sm font-bold shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition focus-within:ring-4 focus-within:ring-accent/15 hover:bg-accent-100"
					>
						<input type="file" accept="image/jpeg,image/png" class="sr-only" onchange={pickPhoto} />
						{photoPreview ? t('catalog.photo.change') : t('catalog.photo.add')}
					</label>
					<p class="text-xs text-slate">{photoFile ? t('catalog.photo.pending') : t('catalog.photo.hint')}</p>
					{#if photoError}<p class="text-sm text-danger" role="alert">{photoError}</p>{/if}
				</div>
			</div>
		</div>

		<fieldset>
			<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('catalog.f.kind')}</legend>
			<div class="grid grid-cols-2 gap-1 rounded-xl bg-wash p-1">
				{#each KINDS as k (k)}
					<button
						type="button"
						aria-pressed={draft.kind === k}
						onclick={() => (draft.kind = k)}
						class="rounded-lg px-3 py-2 text-sm font-bold transition {draft.kind === k ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}"
					>
						{t(`catalog.${k}`)}
					</button>
				{/each}
			</div>
			{#if fields.kind}<p class="mt-1 text-sm text-danger" role="alert">{fields.kind}</p>{/if}
		</fieldset>

		<Field id="it-cat" label={t('catalog.f.category')} error={fields.category}>
			<select id="it-cat" class="input" bind:value={draft.category}>
				<option value="">{t('catalog.no_category')}</option>
				{#each categories as c (c.id)}
					<option value={c.id}>{c.name}{c.is_active === false ? ` (${t('catalog.cat.hidden')})` : ''}</option>
				{/each}
			</select>
		</Field>

		<div class="grid gap-4 {canCost ? 'grid-cols-2' : ''}">
			<Field
				id="it-price"
				label={combo.on ? t('catalog.f.combo_price') : t('catalog.f.price')}
				error={fields.price_paise}
				hint={priceLocked ? t('catalog.f.price_locked') : draft.variants.length ? t('catalog.f.price_variants_hint') : ''}
			>
				<input
					id="it-price"
					class="input tabular disabled:bg-wash disabled:text-slate"
					inputmode="decimal"
					autocomplete="off"
					bind:value={draft.price}
					disabled={priceLocked}
					aria-invalid={fields.price_paise ? 'true' : undefined}
				/>
			</Field>
			{#if canCost}
				<Field
					id="it-cost"
					label={t('catalog.f.cost')}
					error={fields.cost_paise}
					hint={marginPreview !== null ? t('catalog.f.margin_preview', { pct: percent(marginPreview) }) : t('catalog.f.cost_hint')}
				>
					<input
						id="it-cost"
						class="input tabular"
						inputmode="decimal"
						autocomplete="off"
						bind:value={draft.cost}
						aria-invalid={fields.cost_paise ? 'true' : undefined}
					/>
				</Field>
			{/if}
		</div>

		<div class="grid gap-4 sm:grid-cols-[minmax(0,7rem)_minmax(0,1fr)]">
			<Field id="it-gst" label={t('catalog.f.gst')} error={fields.tax_bp}>
				<select id="it-gst" class="input tabular" bind:value={draft.tax_bp}>
					{#each GST_BP as bp (bp)}<option value={bp}>{gstRate(bp)}</option>{/each}
				</select>
			</Field>
			<Field id="it-incl" label={t('catalog.f.inclusive')} error={fields.tax_inclusive}>
				<select id="it-incl" class="input" bind:value={draft.inclusive}>
					<option value="follow">{followLabel}</option>
					<option value="yes">{t('catalog.f.inclusive_yes')}</option>
					<option value="no">{t('catalog.f.inclusive_no')}</option>
				</select>
			</Field>
		</div>

		<Field id="it-hsn" label={t('catalog.f.hsn')} optional={t('common.optional')} hint={t('catalog.f.hsn_hint')} error={fields.hsn_code}>
			<input
				id="it-hsn"
				class="input tabular"
				inputmode="numeric"
				maxlength="8"
				autocomplete="off"
				bind:value={draft.hsn}
				aria-invalid={fields.hsn_code ? 'true' : undefined}
			/>
		</Field>

		{#if draft.kind === 'service'}
			<Field id="it-dur" label={t('catalog.f.duration')} optional={t('common.optional')} error={fields.duration_min}>
				<input
					id="it-dur"
					class="input tabular"
					inputmode="numeric"
					maxlength="4"
					bind:value={draft.duration}
					aria-invalid={fields.duration_min ? 'true' : undefined}
				/>
			</Field>
		{/if}

		<fieldset class="flex flex-col gap-2">
			<legend class="text-sm font-semibold text-ink-2">{t('catalog.f.variants')} <span class="font-normal text-slate">({t('common.optional')})</span></legend>
			<p class="text-sm text-slate">{t('catalog.f.variants_hint')}</p>
			{#if draft.variants.length}
				{@const variantCols = canCost ? 'grid-cols-[minmax(0,1fr)_4.5rem_4.5rem_2.5rem]' : 'grid-cols-[minmax(0,1fr)_6rem_2.5rem]'}
				<div class="grid gap-2 text-xs font-semibold text-slate {variantCols}" aria-hidden="true">
					<span>{t('catalog.f.variant_name')}</span>
					<span>{t('catalog.f.variant_price')}</span>
					{#if canCost}<span>{t('catalog.f.variant_cost')}</span>{/if}
				</div>
				{#each draft.variants as v, i (v.key)}
					<div class="grid items-center gap-2 {variantCols}">
						<input class="input text-sm" maxlength="60" bind:value={v.name} aria-label={`${t('catalog.f.variant_name')} ${i + 1}`} />
						<input
							class="input text-sm tabular disabled:bg-wash disabled:text-slate"
							inputmode="decimal"
							autocomplete="off"
							bind:value={v.price}
							disabled={priceLocked && !!v.id}
							aria-label={`${t('catalog.f.variant_price')} ${i + 1}`}
						/>
						{#if canCost}
							<input class="input text-sm tabular" inputmode="decimal" autocomplete="off" bind:value={v.cost} aria-label={`${t('catalog.f.variant_cost')} ${i + 1}`} />
						{/if}
						<button
							type="button"
							class="grid size-10 place-items-center rounded-lg text-slate hover:bg-surface hover:text-danger"
							aria-label={`${t('catalog.f.remove_variant')} ${i + 1}`}
							onclick={() => removeVariant(v.key)}
						>
							<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
								><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg
							>
						</button>
					</div>
				{/each}
			{/if}
			{#if variantError}<p class="text-sm text-danger" role="alert">{variantError}</p>{/if}
			<div><Button variant="ghost" onclick={addVariant}>+ {t('catalog.f.add_variant')}</Button></div>
		</fieldset>

		<fieldset class="flex flex-col gap-2">
			<legend class="text-sm font-semibold text-ink-2">{t('catalog.hours.label')} <span class="font-normal text-slate">({t('common.optional')})</span></legend>
			<p class="text-sm text-slate">{t('catalog.hours.hint')}</p>
			<div class="grid grid-cols-2 gap-3">
				<Field id="it-from" label={t('catalog.hours.from_label')} error={fields.available_from}>
					<input id="it-from" type="time" class="input tabular" bind:value={draft.from} aria-invalid={fields.available_from ? 'true' : undefined} />
				</Field>
				<Field id="it-until" label={t('catalog.hours.until_label')} error={fields.available_until}>
					<input id="it-until" type="time" class="input tabular" bind:value={draft.until} aria-invalid={fields.available_until ? 'true' : undefined} />
				</Field>
			</div>
			{#if draft.from || draft.until}
				<div><Button variant="ghost" onclick={clearHours}>{t('catalog.hours.clear')}</Button></div>
			{/if}
		</fieldset>

		<div class="grid grid-cols-2 gap-4">
			<Field id="it-code" label={t('catalog.f.code')} error={fields.code}>
				<input id="it-code" class="input" maxlength="12" autocomplete="off" bind:value={draft.code} aria-invalid={fields.code ? 'true' : undefined} />
			</Field>
			<Field id="it-barcode" label={t('catalog.f.barcode')} error={fields.barcode}>
				<input id="it-barcode" class="input tabular" maxlength="32" autocomplete="off" bind:value={draft.barcode} aria-invalid={fields.barcode ? 'true' : undefined} />
			</Field>
		</div>

		<Field id="it-desc" label={t('catalog.f.description')} optional={t('common.optional')} error={fields.description}>
			<textarea id="it-desc" class="input" rows="2" maxlength="300" bind:value={draft.description}></textarea>
		</Field>

		<div class="flex flex-col gap-2">
			<label class="flex items-center gap-2 text-sm font-semibold">
				<input type="checkbox" class="size-4 accent-ink" bind:checked={draft.is_open_price} />
				{t('catalog.f.open_price')}
			</label>
			<label class="flex items-center gap-2 text-sm font-semibold">
				<input type="checkbox" class="size-4 accent-ink" bind:checked={draft.is_active} />
				{t('catalog.f.active')}
			</label>
		</div>

		<div class="flex flex-col gap-3">
			{@render section('addons', t('catalog.addons.title'), addonIds.length ? t('catalog.addons.count', { n: addonIds.length }) : '', addonsBody)}
			{@render section('combo', t('catalog.combo.title'), combo.on ? t('catalog.combo.on') : '', comboBodySnippet)}
			{#if multiLocation}
				{@render section('locations', t('catalog.loc.title'), lpCount ? t('catalog.loc.count', { n: lpCount }) : '', locationsBody)}
			{/if}
			{#if editing}
				{@render section('history', t('catalog.hist.title'), '', historyBody)}
			{/if}
		</div>

		<!-- Save stays in view; the offset cancels the sheet's own padding so nothing shows below it. -->
		<div class="sticky -bottom-5 -mx-5 flex justify-end gap-2 border-t border-rule bg-paper px-5 py-3 sm:-bottom-6 sm:-mx-6 sm:px-6">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{t('common.save')}</Button>
		</div>
	</form>
</Sheet>
