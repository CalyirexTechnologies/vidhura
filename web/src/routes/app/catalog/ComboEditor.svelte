<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import {
		groupByCategory,
		liveVariants,
		nextKey,
		type Category,
		type ChoiceDraft,
		type ComboDraft,
		type Item,
		type OptionDraft,
		type PartDraft
	} from './catalog.ts';

	// A combo or package: parts that always come with it, and choices the customer makes ("pick 1 drink").
	let {
		draft = $bindable(),
		items,
		categories,
		selfId = '',
		error = ''
	}: { draft: ComboDraft; items: Item[]; categories: Category[]; selfId?: string; error?: string } = $props();

	// What can go into a combo: items on sale that are not combos themselves (and never this item).
	// Anything already picked stays in the list so the choice is still shown.
	const inUse = $derived(new Set([...draft.parts.map((p) => p.item), ...draft.choices.flatMap((c) => c.options.map((o) => o.item))]));
	const pickable = $derived(items.filter((i) => i.id !== selfId && ((i.is_active !== false && !i.is_combo) || inUse.has(i.id))));
	const sections = $derived(groupByCategory(pickable, categories));
	const sizesOf = (id: string) => {
		const item = items.find((i) => i.id === id);
		return item ? liveVariants(item) : [];
	};

	function pick(row: PartDraft | OptionDraft, id: string) {
		row.item = id;
		row.variant = '';
	}

	const addPart = () => draft.parts.push({ key: nextKey(), item: '', variant: '', qty: '1' });
	const removePart = (key: number) => (draft.parts = draft.parts.filter((p) => p.key !== key));
	const blankOption = (): OptionDraft => ({ key: nextKey(), item: '', variant: '', surcharge: '' });
	const addChoice = () => draft.choices.push({ key: nextKey(), name: '', choose: '1', options: [blankOption(), blankOption()] });
	const removeChoice = (key: number) => (draft.choices = draft.choices.filter((c) => c.key !== key));
	const addOption = (choice: ChoiceDraft) => choice.options.push(blankOption());
	const removeOption = (choice: ChoiceDraft, key: number) => (choice.options = choice.options.filter((o) => o.key !== key));
</script>

{#snippet itemSelect(row: PartDraft | OptionDraft, label: string)}
	<select class="input text-sm" value={row.item} onchange={(e) => pick(row, e.currentTarget.value)} aria-label={label}>
		<option value="">{t('catalog.combo.pick_item')}</option>
		{#each sections as section (section.key)}
			<optgroup label={section.name}>
				{#each section.items as i (i.id)}<option value={i.id}>{i.name}</option>{/each}
			</optgroup>
		{/each}
	</select>
{/snippet}

{#snippet sizeSelect(row: PartDraft | OptionDraft, label: string)}
	{@const sizes = sizesOf(row.item)}
	{#if sizes.length}
		<select class="input col-span-2 text-sm" bind:value={row.variant} aria-label={label}>
			<option value="">{t('catalog.combo.any_size')}</option>
			{#each sizes as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
		</select>
	{/if}
{/snippet}

{#snippet removeButton(label: string, onclick: () => void)}
	<button type="button" class="grid size-10 place-items-center rounded-lg text-slate hover:bg-surface hover:text-danger" aria-label={label} {onclick}>
		<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
			><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg
		>
	</button>
{/snippet}

<div class="flex flex-col gap-4">
	<label class="flex items-start gap-2 text-sm font-semibold">
		<input type="checkbox" class="mt-0.5 size-4 accent-ink" bind:checked={draft.on} />
		<span>
			{t('catalog.combo.toggle')}
			<span class="block font-normal text-slate">{t('catalog.combo.hint')}</span>
		</span>
	</label>

	{#if draft.on}
		<div class="flex flex-col gap-2">
			<h4 class="text-sm font-bold">{t('catalog.combo.parts')}</h4>
			<p class="text-sm text-slate">{t('catalog.combo.parts_hint')}</p>
			{#if draft.parts.length}
				<div class="grid grid-cols-[minmax(0,1fr)_4.5rem_2.5rem] gap-2 text-xs font-semibold text-slate" aria-hidden="true">
					<span>{t('catalog.combo.item')}</span>
					<span>{t('catalog.combo.qty')}</span>
				</div>
			{/if}
			{#each draft.parts as p, i (p.key)}
				<div class="grid grid-cols-[minmax(0,1fr)_4.5rem_2.5rem] items-center gap-2">
					{@render itemSelect(p, `${t('catalog.combo.item')} ${i + 1}`)}
					<input
						class="input text-sm tabular"
						inputmode="decimal"
						autocomplete="off"
						maxlength="9"
						bind:value={p.qty}
						aria-label={`${t('catalog.combo.qty')} ${i + 1}`}
					/>
					{@render removeButton(`${t('catalog.combo.remove_part')} ${i + 1}`, () => removePart(p.key))}
					{@render sizeSelect(p, `${t('catalog.combo.size')} ${i + 1}`)}
				</div>
			{/each}
			<div><Button variant="ghost" onclick={addPart}>+ {t('catalog.combo.add_part')}</Button></div>
		</div>

		<div class="flex flex-col gap-2">
			<h4 class="text-sm font-bold">{t('catalog.combo.choices')}</h4>
			<p class="text-sm text-slate">{t('catalog.combo.choices_hint')}</p>
			{#each draft.choices as c, ci (c.key)}
				<div class="flex flex-col gap-2 rounded-xl bg-wash p-3">
					<div class="grid grid-cols-[minmax(0,1fr)_4.5rem_2.5rem] items-end gap-2">
						<div class="flex flex-col gap-1">
							<label class="text-xs font-semibold text-slate" for="combo-name-{c.key}">{t('catalog.combo.choice_label')}</label>
							<input id="combo-name-{c.key}" class="input text-sm" maxlength="60" placeholder={t('catalog.combo.choice_example')} bind:value={c.name} />
						</div>
						<div class="flex flex-col gap-1">
							<label class="text-xs font-semibold text-slate" for="combo-choose-{c.key}">{t('catalog.combo.choose')}</label>
							<input id="combo-choose-{c.key}" class="input text-sm tabular" inputmode="numeric" maxlength="2" bind:value={c.choose} />
						</div>
						{@render removeButton(`${t('catalog.combo.remove_choice')} ${ci + 1}`, () => removeChoice(c.key))}
					</div>
					{#if c.options.length}
						<div class="grid grid-cols-[minmax(0,1fr)_4.5rem_2.5rem] gap-2 text-xs font-semibold text-slate" aria-hidden="true">
							<span>{t('catalog.combo.option')}</span>
							<span>{t('catalog.combo.extra')}</span>
						</div>
					{/if}
					{#each c.options as o, oi (o.key)}
						<div class="grid grid-cols-[minmax(0,1fr)_4.5rem_2.5rem] items-center gap-2">
							{@render itemSelect(o, `${c.name || t('catalog.combo.choice_label')}: ${t('catalog.combo.option')} ${oi + 1}`)}
							<input
								class="input text-sm tabular"
								inputmode="decimal"
								autocomplete="off"
								placeholder="0"
								bind:value={o.surcharge}
								aria-label={`${t('catalog.combo.extra')} ${oi + 1}`}
							/>
							{@render removeButton(`${t('catalog.combo.remove_option')} ${oi + 1}`, () => removeOption(c, o.key))}
							{@render sizeSelect(o, `${t('catalog.combo.size')} ${oi + 1}`)}
						</div>
					{/each}
					<div><Button variant="ghost" onclick={() => addOption(c)}>+ {t('catalog.combo.add_option')}</Button></div>
				</div>
			{/each}
			<div><Button variant="ghost" onclick={addChoice}>+ {t('catalog.combo.add_choice')}</Button></div>
		</div>
	{/if}

	{#if error}<p class="text-sm text-danger" role="alert">{error}</p>{/if}
</div>
