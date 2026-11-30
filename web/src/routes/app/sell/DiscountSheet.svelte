<script lang="ts">
	// A discount (flat rupees or percent, with a reason) or an offer code. One or the other, never both.
	import { untrack } from 'svelte';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { rupeeInput, toPaise } from './helpers.ts';

	type Discount = components['schemas']['DiscountInRequest'];

	let {
		open = $bindable(false),
		discount,
		offerCode,
		canDiscount = true,
		onapply
	}: {
		open?: boolean;
		discount: Discount | null;
		offerCode: string;
		canDiscount?: boolean;
		/** Checks with the server and applies; returns an error message, or '' when it worked. */
		onapply: (discount: Discount | null, offerCode: string) => Promise<string>;
	} = $props();

	let tab = $state<'discount' | 'offer'>('discount');
	let kind = $state<'flat' | 'percent'>('percent');
	let value = $state('');
	let reason = $state('');
	let code = $state('');
	let error = $state('');
	let busy = $state(false);

	$effect(() => {
		if (!open) return;
		untrack(() => {
			error = '';
			tab = offerCode || !canDiscount ? 'offer' : 'discount';
			kind = discount?.kind ?? 'percent';
			value = discount ? (discount.kind === 'flat' ? rupeeInput(Number(discount.value)) : String(Number(discount.value))) : '';
			reason = discount?.reason ?? '';
			code = offerCode;
		});
	});

	const amount = $derived(Number(value.replace(/[,\s₹%]/g, '')));
	const valid = $derived(
		tab === 'offer' ? code.trim().length > 0 : Number.isFinite(amount) && amount > 0 && (kind === 'flat' || amount <= 100)
	);
	const applied = $derived(!!discount || !!offerCode);

	async function apply(event: SubmitEvent) {
		event.preventDefault();
		if (!valid || busy) return;
		busy = true;
		error =
			tab === 'offer'
				? await onapply(null, code.trim())
				: await onapply({ kind, value: kind === 'flat' ? String(toPaise(value)) : String(amount), reason: reason.trim() }, '');
		busy = false;
		if (!error) open = false;
	}

	async function remove() {
		busy = true;
		error = await onapply(null, '');
		busy = false;
		if (!error) open = false;
	}

	const KINDS = ['percent', 'flat'] as const;
	const seg = (on: boolean) =>
		`min-h-10 flex-1 rounded-lg px-3 text-sm font-bold transition ${on ? 'bg-paper text-ink shadow-sm ring-1 ring-rule-2' : 'text-slate hover:text-ink'}`;
</script>

<Sheet bind:open title={t('sell.discount.title')}>
	<form class="flex flex-col gap-4" onsubmit={apply}>
		{#if canDiscount}
			<div class="flex gap-1 rounded-xl bg-wash p-1" role="tablist" aria-label={t('sell.discount.title')}>
				<button type="button" role="tab" aria-selected={tab === 'discount'} class={seg(tab === 'discount')} onclick={() => ((tab = 'discount'), (error = ''))}>{t('sell.discount.tab')}</button>
				<button type="button" role="tab" aria-selected={tab === 'offer'} class={seg(tab === 'offer')} onclick={() => ((tab = 'offer'), (error = ''))}>{t('sell.discount.offer_tab')}</button>
			</div>
		{/if}

		{#if tab === 'discount'}
			<div class="flex gap-2" role="radiogroup" aria-label={t('sell.discount.kind')}>
				{#each KINDS as k (k)}
					<button
						type="button"
						role="radio"
						aria-checked={kind === k}
						class="min-h-11 flex-1 rounded-xl px-3 text-sm font-bold ring-1 transition {kind === k ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-wash'}"
						onclick={() => (kind = k)}
					>
						{k === 'percent' ? t('sell.discount.percent') : t('sell.discount.flat')}
					</button>
				{/each}
			</div>
			<Field id="disc-value" label={kind === 'percent' ? t('sell.discount.value_percent') : t('sell.discount.value_flat')}>
				<input id="disc-value" class="input text-lg tabular" inputmode="decimal" autocomplete="off" bind:value placeholder={kind === 'percent' ? '10' : '50'} />
			</Field>
			<Field id="disc-reason" label={t('sell.discount.reason')} optional={t('common.optional')} hint={t('sell.discount.reason_hint')}>
				<input id="disc-reason" class="input" autocomplete="off" bind:value={reason} />
			</Field>
		{:else}
			<Field id="offer-code" label={t('sell.discount.code')} hint={t('sell.discount.code_hint')}>
				<input id="offer-code" class="input text-lg font-bold uppercase" autocomplete="off" autocapitalize="characters" spellcheck="false" bind:value={code} />
			</Field>
		{/if}

		{#if error}<Notice kind="danger">{error}</Notice>{/if}

		<div class="flex flex-wrap justify-end gap-2">
			{#if applied}<Button variant="danger" disabled={busy} onclick={remove}>{t('sell.discount.remove')}</Button>{/if}
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" disabled={!valid} loading={busy}>{t('sell.discount.apply')}</Button>
		</div>
	</form>
</Sheet>
