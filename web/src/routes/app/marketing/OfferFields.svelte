<script lang="ts">
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Field from '#lib/ui/Field.svelte';
	import { cleanCode, type OfferDraft, type OfferKind } from './marketing.ts';

	// The fields of an offer, for the Offers sheet and for making one inline (campaign builder, creator form).
	// The caller validates with offerBody() and saves. `rules` shows minimum bill, cap, dates and uses up front;
	// otherwise they sit under "More rules".
	let {
		draft = $bindable(),
		fields = {},
		rules = false,
		showName = true
	}: { draft: OfferDraft; fields?: FieldErrors; rules?: boolean; showName?: boolean } = $props();

	const ids = $props.id();
	const KINDS: OfferKind[] = ['percent', 'flat'];
</script>

{#snippet more()}
	<div class="grid grid-cols-2 gap-3">
		<Field id="{ids}-min" label={t('mkt.offer.min_bill')} optional={t('common.optional')} error={fields.min_bill_paise}>
			<input id="{ids}-min" class="input tabular" inputmode="decimal" autocomplete="off" placeholder="₹" bind:value={draft.min_bill} aria-invalid={fields.min_bill_paise ? 'true' : undefined} />
		</Field>
		{#if draft.kind === 'percent'}
			<Field id="{ids}-max" label={t('mkt.offer.max_discount')} optional={t('common.optional')} error={fields.max_discount_paise}>
				<input id="{ids}-max" class="input tabular" inputmode="decimal" autocomplete="off" placeholder="₹" bind:value={draft.max_discount} aria-invalid={fields.max_discount_paise ? 'true' : undefined} />
			</Field>
		{:else}
			<div></div>
		{/if}
		<Field id="{ids}-from" label={t('mkt.offer.from')} optional={t('common.optional')} error={fields.valid_from}>
			<input id="{ids}-from" type="date" class="input" bind:value={draft.valid_from} aria-invalid={fields.valid_from ? 'true' : undefined} />
		</Field>
		<Field id="{ids}-until" label={t('mkt.offer.until')} optional={t('common.optional')} error={fields.valid_until}>
			<input id="{ids}-until" type="date" class="input" bind:value={draft.valid_until} aria-invalid={fields.valid_until ? 'true' : undefined} />
		</Field>
		<Field id="{ids}-uses" label={t('mkt.offer.max_uses')} optional={t('common.optional')} hint={t('mkt.offer.max_uses_hint')} error={fields.max_uses}>
			<input id="{ids}-uses" class="input tabular" inputmode="numeric" autocomplete="off" bind:value={draft.max_uses} aria-invalid={fields.max_uses ? 'true' : undefined} />
		</Field>
	</div>
{/snippet}

<div class="flex flex-col gap-4">
	<Field id="{ids}-code" label={t('mkt.offer.code')} hint={t('mkt.offer.code_hint')} error={fields.code}>
		<input
			id="{ids}-code"
			class="input font-bold tracking-wider uppercase"
			maxlength="20"
			autocomplete="off"
			autocapitalize="characters"
			spellcheck="false"
			value={draft.code}
			oninput={(e) => {
				draft.code = cleanCode(e.currentTarget.value);
				e.currentTarget.value = draft.code;
			}}
			aria-invalid={fields.code ? 'true' : undefined}
		/>
	</Field>
	{#if showName}
		<Field id="{ids}-name" label={t('mkt.offer.name')} optional={t('common.optional')} hint={t('mkt.offer.name_hint')} error={fields.name}>
			<input id="{ids}-name" class="input" maxlength="120" bind:value={draft.name} aria-invalid={fields.name ? 'true' : undefined} />
		</Field>
	{/if}
	<div class="grid grid-cols-[auto_1fr] items-end gap-3">
		<fieldset>
			<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('mkt.offer.kind')}</legend>
			<div class="grid grid-cols-2 gap-1 rounded-xl bg-wash p-1">
				{#each KINDS as k (k)}
					<button
						type="button"
						aria-pressed={draft.kind === k}
						onclick={() => (draft.kind = k)}
						class="min-h-10 rounded-lg px-3 text-sm font-bold whitespace-nowrap transition {draft.kind === k ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}"
					>{t(`mkt.offer.kind.${k}`)}</button>
				{/each}
			</div>
		</fieldset>
		<Field id="{ids}-value" label={draft.kind === 'percent' ? t('mkt.offer.value_percent') : t('mkt.offer.value_flat')} error={fields.value}>
			<input id="{ids}-value" class="input text-lg font-bold tabular" inputmode="decimal" autocomplete="off" bind:value={draft.value} aria-invalid={fields.value ? 'true' : undefined} />
		</Field>
	</div>
	{#if rules}
		{@render more()}
	{:else}
		<details class="group rounded-xl bg-wash p-3" open={!!(fields.min_bill_paise || fields.max_discount_paise || fields.valid_until || fields.valid_from || fields.max_uses)}>
			<summary class="cursor-pointer text-sm font-bold text-ink-2">{t('mkt.offer.more')}</summary>
			<div class="mt-3">{@render more()}</div>
		</details>
	{/if}
</div>
