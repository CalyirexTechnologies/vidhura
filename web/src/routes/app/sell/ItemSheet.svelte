<script lang="ts">
	// Options for one bill line: size, add-ons, combo picks, typed price, quantity, a note (for the kitchen, in a café
	// with kitchen tickets) and who served it. The live price here is a guide; the server prices the bill.
	import { untrack } from 'svelte';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { isFood } from '#lib/receipt/modes.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { basePrice, comboOf, groupsOf, optionName, rupeeInput, toPaise, type ComboChoice, type ModifierGroup, type Selection } from './helpers.ts';

	type Item = components['schemas']['Item'];
	type Person = components['schemas']['ApproverOut'];

	let {
		open = $bindable(false),
		item,
		items,
		location,
		initial = null,
		staff = [],
		lastStaff = null,
		onsave
	}: {
		open?: boolean;
		item: Item | null;
		items: Item[];
		location: string;
		/** Set when changing a line already on the bill. */
		initial?: Selection | null;
		/** People who can be picked as having served the line. */
		staff?: Person[];
		/** The last person picked for a service, offered again for the next one. */
		lastStaff?: string | null;
		onsave: (selection: Selection) => void;
	} = $props();

	let variant = $state('');
	let mods = $state<Record<string, string[]>>({});
	let picks = $state<Record<string, string[]>>({});
	let qty = $state(1);
	let note = $state('');
	let price = $state('');
	let priceEl = $state<HTMLInputElement | null>(null);
	let servedBy = $state<string | null>(null);
	let showStaff = $state(false);

	// Services (a haircut, a facial) are asked who did them; for products it is optional and tucked away.
	const isService = $derived(item?.kind === 'service');

	// "Note for the kitchen" only where there is one: a food business with kitchen tickets (Tables & kitchen on).
	// Elsewhere a plain note, with an example that fits the business (a salon: "shorter at the back").
	const food = $derived(isFood(app.template));
	const forKitchen = $derived(food && !!app.session?.modules.some((m) => m.key === 'tables' && m.enabled));
	const noteLabel = $derived(forKitchen ? t('sell.options.note') : t('sell.options.note_plain'));
	const notePlaceholder = $derived(
		forKitchen
			? t('sell.options.note_placeholder')
			: tFirst([`sell.options.note_placeholder.${app.template}`], food ? t('sell.options.note_placeholder') : t('sell.options.note_placeholder_plain'))
	);

	const variants = $derived((item?.variants ?? []).filter((v) => v.is_active !== false));
	const groups = $derived(item ? groupsOf(item) : []);
	const combo = $derived(item ? comboOf(item) : null);

	// Start from the line being changed, or from scratch, every time the sheet opens.
	$effect(() => {
		if (!open || !item) return;
		const it = item;
		untrack(() => {
			const from = initial;
			const vs = (it.variants ?? []).filter((v) => v.is_active !== false);
			variant = (from?.variant && vs.some((v) => v.id === from.variant) ? from.variant : vs[0]?.id) ?? '';
			mods = Object.fromEntries(groupsOf(it).map((g) => [g.id, g.modifiers.filter((m) => from?.modifiers.includes(m.id)).map((m) => m.id)]));
			picks = Object.fromEntries((comboOf(it)?.choices ?? []).map((c) => [c.id, from?.choices.find((x) => x.choice === c.id)?.options ?? []]));
			qty = from?.qty ?? 1;
			note = from?.note ?? '';
			price = from?.open ? rupeeInput(from.open) : '';
			const service = it.kind === 'service';
			const known = (id: string | null | undefined) => (id && staff.some((p) => p.id === id) ? id : null);
			servedBy = from ? (from.staff ?? null) : service ? known(lastStaff) : null;
			showStaff = service || !!servedBy;
		});
	});

	$effect(() => {
		if (open && item?.is_open_price && !initial && priceEl) priceEl.focus();
	});

	const modDelta = $derived(groups.flatMap((g) => g.modifiers.filter((m) => mods[g.id]?.includes(m.id))).reduce((sum, m) => sum + m.price_delta_paise, 0));
	const surcharge = $derived(
		(combo?.choices ?? []).flatMap((c) => c.options.filter((o) => picks[c.id]?.includes(o.id))).reduce((sum, o) => sum + o.surcharge_paise, 0)
	);
	const typed = $derived(toPaise(price));
	const unit = $derived(item ? (item.is_open_price ? typed : basePrice(item, variant || null, location)) + modDelta + surcharge : 0);

	/** Groups and combo choices still waiting for a pick. */
	const missing = $derived([
		...(combo?.choices ?? []).filter((c) => c.options.length && (picks[c.id]?.length ?? 0) !== c.choose).map((c) => c.name),
		...groups.filter((g) => (mods[g.id]?.length ?? 0) < (g.min_select ?? 0)).map((g) => g.name)
	]);
	const priceMissing = $derived(!!item?.is_open_price && typed <= 0);
	const ready = $derived(!missing.length && !priceMissing && qty >= 1);

	function rule(min: number, max: number): string {
		if (max === 1) return t('sell.options.choose_one');
		if (!max) return min > 0 ? t('sell.options.choose_at_least', { n: formatNumber(min) }) : t('sell.options.choose_any');
		if (min > 0 && min === max) return t('sell.options.choose_exactly', { n: formatNumber(max) });
		if (min > 0) return t('sell.options.choose_between', { min: formatNumber(min), max: formatNumber(max) });
		return t('sell.options.choose_up_to', { n: formatNumber(max) });
	}

	function toggleMod(g: ModifierGroup, id: string) {
		const cur = mods[g.id] ?? [];
		if (cur.includes(id)) {
			// A required single choice stays picked; tap another to change it.
			if (!(g.max_select === 1 && g.min_select >= 1)) mods[g.id] = cur.filter((x) => x !== id);
		} else if (g.max_select === 1) mods[g.id] = [id];
		else if (!g.max_select || cur.length < g.max_select) mods[g.id] = [...cur, id];
	}

	function togglePick(c: ComboChoice, id: string) {
		const cur = picks[c.id] ?? [];
		if (cur.includes(id)) {
			if (c.choose !== 1) picks[c.id] = cur.filter((x) => x !== id);
		} else if (c.choose === 1) picks[c.id] = [id];
		else if (cur.length < c.choose) picks[c.id] = [...cur, id];
	}

	function save(event: SubmitEvent) {
		event.preventDefault();
		if (!item || !ready) return;
		onsave({
			variant: variant || null,
			open: item.is_open_price ? typed : null,
			modifiers: groups.flatMap((g) => g.modifiers.filter((m) => mods[g.id]?.includes(m.id)).map((m) => m.id)),
			choices: (combo?.choices ?? []).map((c) => ({ choice: c.id, options: c.options.filter((o) => picks[c.id]?.includes(o.id)).map((o) => o.id) })),
			note: note.trim(),
			qty,
			staff: servedBy
		});
	}

	const delta = (paise: number) => (paise ? `${paise < 0 ? '−' : '+'}${rupees(Math.abs(paise))}` : '');
	const partName = (p: { item: string; item_name: string; variant: string | null }) => optionName(p, items);
	const option = (on: boolean, off: boolean) =>
		`flex min-h-12 w-full items-center justify-between gap-2 rounded-xl px-3 py-2 text-left ring-1 transition ${
			on ? 'bg-ink text-paper ring-ink' : off ? 'cursor-not-allowed bg-paper text-slate opacity-50 ring-rule' : 'bg-paper ring-rule-2 hover:bg-wash'
		}`;
	const mark = (on: boolean, round: boolean) =>
		`grid size-5 shrink-0 place-items-center ${round ? 'rounded-full' : 'rounded'} ring-2 ${on ? 'bg-paper text-ink ring-paper' : 'ring-rule-2'}`;
</script>

{#snippet tick(on: boolean, round: boolean)}
	<span class={mark(on, round)} aria-hidden="true">
		{#if on}
			{#if round}<span class="size-2.5 rounded-full bg-ink"></span>{:else}<svg viewBox="0 0 20 20" class="size-4" fill="currentColor"
					><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg
				>{/if}
		{/if}
	</span>
{/snippet}

{#snippet heading(name: string, text: string, required: boolean, done: boolean)}
	<legend class="mb-2 flex w-full flex-wrap items-baseline gap-x-2 gap-y-1">
		<span class="font-bold">{name}</span>
		<span class="text-sm text-slate">{text}</span>
		{#if required}
			<span class="rounded px-1.5 py-0.5 text-xs font-bold {done ? 'bg-success-100 text-success' : 'bg-warning-100 text-warning'}">
				{done ? t('sell.options.done') : t('sell.options.required')}
			</span>
		{/if}
	</legend>
{/snippet}

<Sheet bind:open title={item?.name ?? ''}>
	{#if item}
		<form class="flex flex-col gap-5" onsubmit={save}>
			{#if combo?.parts.length}
				<section class="rounded-xl bg-wash p-3" aria-labelledby="combo-parts">
					<h3 id="combo-parts" class="mb-1 text-sm font-semibold text-ink-2">{t('sell.combo.comes_with')}</h3>
					<ul class="flex flex-col gap-0.5">
						{#each combo.parts as p, i (`${p.item}-${p.variant ?? ''}-${i}`)}
							<li class="font-semibold"><span class="tabular text-slate">{formatNumber(p.qty, 3)} ×</span> {partName(p)}</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if variants.length}
				<fieldset>
					{@render heading(t('sell.pick_size'), t('sell.options.choose_one'), false, true)}
					<div class="grid grid-cols-2 gap-2" role="radiogroup" aria-label={t('sell.pick_size')}>
						{#each variants as v (v.id ?? v.name)}
							{@const on = variant === v.id}
							<button type="button" role="radio" aria-checked={on} class={option(on, false)} onclick={() => (variant = v.id ?? '')}>
								<span class="flex min-w-0 items-center gap-2">{@render tick(on, true)}<span class="truncate font-bold">{v.name}</span></span>
								{#if !item.is_open_price}<span class="shrink-0 text-sm tabular">{rupees(basePrice(item, v.id ?? null, location))}</span>{/if}
							</button>
						{/each}
					</div>
				</fieldset>
			{/if}

			{#each combo?.choices ?? [] as c (c.id)}
				{@const count = picks[c.id]?.length ?? 0}
				{@const radio = c.choose === 1}
				<fieldset>
					{@render heading(c.name, t('sell.options.choose_exactly', { n: formatNumber(c.choose) }), true, count === c.choose)}
					<div class="flex flex-col gap-2" role={radio ? 'radiogroup' : 'group'} aria-label={c.name}>
						{#each c.options as o (o.id)}
							{@const on = !!picks[c.id]?.includes(o.id)}
							{@const off = !on && !radio && count >= c.choose}
							<button type="button" role={radio ? 'radio' : 'checkbox'} aria-checked={on} aria-disabled={off} class={option(on, off)} onclick={() => togglePick(c, o.id)}>
								<span class="flex min-w-0 items-center gap-2">{@render tick(on, radio)}<span class="font-semibold">{partName(o)}</span></span>
								<span class="shrink-0 text-sm font-semibold tabular">{delta(o.surcharge_paise)}</span>
							</button>
						{/each}
					</div>
				</fieldset>
			{/each}

			{#each groups as g (g.id)}
				{@const count = mods[g.id]?.length ?? 0}
				{@const radio = g.max_select === 1}
				<fieldset>
					{@render heading(g.name, rule(g.min_select ?? 0, g.max_select ?? 0), (g.min_select ?? 0) > 0, count >= (g.min_select ?? 0))}
					<div class="flex flex-col gap-2" role={radio ? 'radiogroup' : 'group'} aria-label={g.name}>
						{#each g.modifiers as m (m.id)}
							{@const on = !!mods[g.id]?.includes(m.id)}
							{@const off = !on && !radio && !!g.max_select && count >= g.max_select}
							<button type="button" role={radio ? 'radio' : 'checkbox'} aria-checked={on} aria-disabled={off} class={option(on, off)} onclick={() => toggleMod(g, m.id)}>
								<span class="flex min-w-0 items-center gap-2">{@render tick(on, radio)}<span class="font-semibold">{m.name}</span></span>
								<span class="shrink-0 text-sm font-semibold tabular">{delta(m.price_delta_paise)}</span>
							</button>
						{/each}
					</div>
				</fieldset>
			{/each}

			{#if item.is_open_price}
				<Field id="item-price" label={t('sell.enter_price')}>
					<input id="item-price" bind:this={priceEl} class="input text-lg tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={price} />
				</Field>
			{/if}

			<div class="flex flex-wrap items-end gap-4">
				<div class="flex flex-col gap-1.5">
					<span class="text-sm font-semibold text-ink-2" id="item-qty-label">{t('sell.options.qty')}</span>
					<div class="flex items-center rounded-lg ring-1 ring-rule-2" role="group" aria-labelledby="item-qty-label">
						<button type="button" class="grid size-11 place-items-center rounded-l-lg text-lg font-bold hover:bg-wash disabled:opacity-40" disabled={qty <= 1} aria-label={t('sell.options.less')} onclick={() => (qty = Math.max(1, qty - 1))}>−</button>
						<span class="min-w-10 text-center text-lg font-bold tabular" aria-live="polite">{formatNumber(qty)}</span>
						<button type="button" class="grid size-11 place-items-center rounded-r-lg text-lg font-bold hover:bg-wash" aria-label={t('sell.options.more')} onclick={() => (qty += 1)}>+</button>
					</div>
				</div>
				<div class="min-w-40 flex-1">
					<Field id="item-note" label={noteLabel} optional={t('common.optional')}>
						<input id="item-note" class="input" maxlength="120" autocomplete="off" placeholder={notePlaceholder} bind:value={note} />
					</Field>
				</div>
			</div>

			{#if staff.length || servedBy}
				{#if showStaff}
					<fieldset>
						<legend class="mb-2 flex w-full flex-wrap items-baseline gap-x-2 gap-y-1">
							<span class="font-bold">{t('sell.staff.label')}</span>
							{#if !isService}<span class="text-sm text-slate">({t('common.optional')})</span>{/if}
						</legend>
						<div class="flex flex-wrap gap-2" role="radiogroup" aria-label={t('sell.staff.label')}>
							{#each staff as p (p.id)}
								{@const on = servedBy === p.id}
								<button
									type="button"
									role="radio"
									aria-checked={on}
									class="inline-flex min-h-11 max-w-full items-center rounded-full px-4 text-sm font-bold ring-1 transition {on ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-wash'}"
									title={p.role}
									onclick={() => (servedBy = on ? null : p.id)}
								>
									<span class="truncate">{p.name}</span>
								</button>
							{/each}
							{#if servedBy && !staff.some((p) => p.id === servedBy)}
								<span class="inline-flex min-h-11 items-center rounded-full bg-warning-100 px-4 text-sm font-bold text-warning">{t('sell.staff.not_here')}</span>
							{/if}
							{#if servedBy}
								<button type="button" class="min-h-11 rounded-full px-3 text-sm font-semibold text-slate underline underline-offset-2 hover:text-ink" onclick={() => (servedBy = null)}>
									{t('sell.staff.none')}
								</button>
							{/if}
						</div>
					</fieldset>
				{:else}
					<button type="button" class="self-start rounded-lg py-1 text-sm font-bold text-ink-2 underline underline-offset-2" aria-expanded="false" onclick={() => (showStaff = true)}>
						+ {t('sell.staff.add')}
					</button>
				{/if}
			{/if}

			<div class="sticky bottom-0 -mx-5 -mb-5 flex flex-col gap-2 border-t border-rule bg-paper px-5 py-3 sm:-mx-6 sm:-mb-6 sm:px-6">
				{#if missing.length}
					<p class="text-sm font-semibold text-warning">{t('sell.options.still_to_choose', { names: missing.join(', ') })}</p>
				{:else if priceMissing}
					<p class="text-sm font-semibold text-warning">{t('sell.enter_price_error')}</p>
				{/if}
				<div class="flex gap-2">
					<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
					<Button type="submit" class="min-h-12 flex-1 text-base" disabled={!ready}>
						<span>{initial ? t('sell.options.update') : t('sell.add_to_bill')}{#if unit > 0}<span class="tabular">{` · ${rupees(unit * qty)}`}</span>{/if}</span>
					</Button>
				</div>
			</div>
		</form>
	{/if}
</Sheet>
