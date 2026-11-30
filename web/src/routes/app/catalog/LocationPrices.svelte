<script lang="ts">
	import type { components } from '#lib/api/schema.ts';
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { parseMoney } from './catalog.ts';

	// A different price at some locations (an airport outlet, a mall kiosk). Values are typed rupees keyed
	// "<location id>|<size key>" ("|base" when the item has no sizes); an empty box means the usual price.
	type Location = components['schemas']['SessionLocation'];
	type Size = { key: number; name: string; price: string };

	let {
		values = $bindable(),
		locations,
		sizes,
		basePrice,
		disabled = false,
		error = ''
	}: { values: Record<string, string>; locations: Location[]; sizes: Size[]; basePrice: string; disabled?: boolean; error?: string } = $props();

	function usual(text: string): string {
		const paise = parseMoney(text);
		return paise && !Number.isNaN(paise) ? rupees(paise) : '';
	}
</script>

{#snippet priceBox(key: string, label: string, placeholder: string)}
	<input
		class="input text-sm tabular disabled:bg-wash disabled:text-slate"
		inputmode="decimal"
		autocomplete="off"
		{placeholder}
		{disabled}
		value={values[key] ?? ''}
		oninput={(e) => (values[key] = e.currentTarget.value)}
		aria-label={label}
	/>
{/snippet}

<div class="flex flex-col gap-3">
	<p class="text-sm text-slate">{disabled ? t('catalog.f.price_locked') : t('catalog.loc.hint')}</p>
	{#each locations as loc (loc.id)}
		<div class="flex flex-col gap-2">
			<p class="text-sm font-bold">{loc.name}{#if loc.city}<span class="font-normal text-slate">{` · ${loc.city}`}</span>{/if}</p>
			{#if sizes.length}
				{#each sizes as s, i (s.key)}
					<div class="grid grid-cols-[minmax(0,1fr)_7rem] items-center gap-2">
						<span class="min-w-0 truncate text-sm">{s.name || `${t('catalog.f.variant_name')} ${i + 1}`}</span>
						{@render priceBox(`${loc.id}|${s.key}`, `${loc.name}: ${s.name || t('catalog.f.variant_name')}`, usual(s.price))}
					</div>
				{/each}
			{:else}
				<div class="grid grid-cols-[minmax(0,1fr)_7rem] items-center gap-2">
					<span class="text-sm">{t('catalog.loc.price')}</span>
					{@render priceBox(`${loc.id}|base`, `${loc.name}: ${t('catalog.loc.price')}`, usual(basePrice))}
				</div>
			{/if}
		</div>
	{/each}
	{#if error}<p class="text-sm text-danger" role="alert">{error}</p>{/if}
</div>
