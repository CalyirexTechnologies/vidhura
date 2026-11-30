<script lang="ts">
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Field from '#lib/ui/Field.svelte';
	import { PHONE_LABELS, monthName, type Draft } from './shared.ts';

	// The fields the add and edit forms share. Phone is asked only when adding.
	let {
		draft = $bindable(),
		fields,
		id,
		withPhone = false,
		withOthers = true
	}: { draft: Draft; fields: FieldErrors; id: string; withPhone?: boolean; withOthers?: boolean } = $props();

	const days = Array.from({ length: 31 }, (_, i) => i + 1);
	const months = Array.from({ length: 12 }, (_, i) => i + 1);
	const offers: { value: boolean | null; key: string }[] = [
		{ value: true, key: 'customers.offers.yes' },
		{ value: false, key: 'customers.offers.no' },
		{ value: null, key: 'customers.offers.not_asked' }
	];
</script>

{#if withPhone}
	<Field id="{id}-phone" label={t('customers.phone')} hint={t('customers.phone_hint')} error={fields.phone}>
		<input id="{id}-phone" type="tel" inputmode="tel" autocomplete="off" class="input tabular" bind:value={draft.phone} required aria-invalid={!!fields.phone} />
	</Field>
{/if}

{#if withOthers}
<fieldset class="flex flex-col gap-2">
	<legend class="mb-1 text-sm font-semibold text-ink-2">{t('customers.other_phones')} <span class="font-normal text-slate">({t('common.optional')})</span></legend>
	{#each draft.other_phones as row, i (i)}
		<div class="grid grid-cols-[minmax(0,1fr)_7.5rem_auto] items-center gap-2">
			<input
				type="tel"
				inputmode="tel"
				autocomplete="off"
				class="input tabular"
				aria-label={t('customers.number_n', { n: i + 2 })}
				placeholder={t('customers.number_n', { n: i + 2 })}
				bind:value={row.phone}
			/>
			<select class="input" aria-label={t('customers.phone_label.mobile')} bind:value={row.label}>
				{#each PHONE_LABELS as label (label)}<option value={label}>{t(`customers.phone_label.${label}`)}</option>{/each}
			</select>
			<button
				type="button"
				class="rounded-lg px-2 py-2 text-sm font-bold text-ink-2 hover:bg-surface hover:text-ink"
				onclick={() => (draft.other_phones = draft.other_phones.filter((_, j) => j !== i))}
			>{t('customers.remove_number')}</button>
		</div>
	{/each}
	{#if fields.other_phones}<p class="text-sm text-danger" role="alert">{fields.other_phones}</p>{/if}
	{#if draft.other_phones.length < 5}
		<button
			type="button"
			class="self-start text-sm font-bold text-ink-2 underline underline-offset-4 hover:text-ink"
			onclick={() => (draft.other_phones = [...draft.other_phones, { phone: '', label: 'mobile' }])}
		>+ {t('customers.add_number')}</button>
	{/if}
	<p class="text-sm text-slate">{t('customers.other_phones_hint')}</p>
</fieldset>
{/if}

<Field id="{id}-name" label={t('customers.name')} optional={t('common.optional')} error={fields.name}>
	<input id="{id}-name" class="input" autocomplete="off" bind:value={draft.name} aria-invalid={!!fields.name} />
</Field>

<Field id="{id}-email" label={t('ebill.email_field')} optional={t('common.optional')} hint={t('ebill.email_customer_hint')} error={fields.email}>
	<input
		id="{id}-email"
		type="email"
		inputmode="email"
		autocomplete="off"
		autocapitalize="off"
		spellcheck="false"
		maxlength="254"
		class="input"
		placeholder={t('ebill.email_placeholder')}
		bind:value={draft.email}
		aria-invalid={!!fields.email}
	/>
</Field>

<fieldset class="flex flex-col gap-1.5">
	<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('customers.birthday')} <span class="font-normal text-slate">({t('common.optional')})</span></legend>
	<div class="grid grid-cols-[5.5rem_1fr] gap-2">
		<select class="input" aria-label={t('customers.birthday_day')} bind:value={draft.birthday_day} aria-invalid={!!fields.birthday_day}>
			<option value={null}>{t('customers.day')}</option>
			{#each days as d (d)}<option value={d}>{d}</option>{/each}
		</select>
		<select class="input" aria-label={t('customers.birthday_month')} bind:value={draft.birthday_month} aria-invalid={!!fields.birthday_month}>
			<option value={null}>{t('customers.month')}</option>
			{#each months as m (m)}<option value={m}>{monthName(m)}</option>{/each}
		</select>
	</div>
	{#if fields.birthday_day || fields.birthday_month}<p class="text-sm text-danger" role="alert">{fields.birthday_day || fields.birthday_month}</p>{/if}
</fieldset>

<fieldset>
	<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('customers.offers')}</legend>
	<div class="flex flex-wrap gap-1.5">
		{#each offers as o (o.key)}
			<label class="cursor-pointer rounded-full px-3.5 py-1.5 text-sm font-bold ring-1 has-[:focus-visible]:shadow-[0_0_0_4px_rgb(227_46_18/0.12)] {draft.marketing_opt_in === o.value ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}">
				<input type="radio" class="sr-only" name="{id}-offers" value={o.value} bind:group={draft.marketing_opt_in} />
				{t(o.key)}
			</label>
		{/each}
	</div>
	<p class="mt-1.5 text-sm text-slate">{t('customers.offers_hint')}</p>
</fieldset>

<Field id="{id}-notes" label={t('customers.notes')} optional={t('common.optional')} error={fields.notes}>
	<textarea id="{id}-notes" class="input" rows="2" bind:value={draft.notes} placeholder={t('customers.notes_placeholder')}></textarea>
</Field>

<Field id="{id}-limit" label={t('customers.credit_limit')} hint={t('customers.credit_limit_hint')} error={fields.credit_limit_paise}>
	<div class="relative">
		<span class="pointer-events-none absolute inset-y-0 left-3 grid place-items-center text-slate">₹</span>
		<input id="{id}-limit" type="number" min="0" step="1" inputmode="decimal" class="input pl-7 tabular" bind:value={draft.credit_limit} aria-invalid={!!fields.credit_limit_paise} />
	</div>
</Field>
