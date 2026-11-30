<script lang="ts">
	import { command } from '#lib/ai/command.svelte.ts';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { liveVariants, pctPrice, type Category, type Item } from './catalog.ts';

	// Changes many items at once (POST /api/catalog/item-extras/bulk/). Price changes need catalog.prices.manage.
	type Op = components['schemas']['OpEnum'];

	let {
		selected,
		categories,
		onclear,
		onchanged
	}: {
		selected: Item[];
		categories: Category[];
		onclear: () => void;
		onchanged: (updated: Item[], message: string) => void;
	} = $props();

	const PREVIEW = 5;
	const DIRECTIONS = ['up', 'down'] as const;
	const canPrice = $derived(app.can('catalog.prices.manage'));
	const count = $derived(selected.length);

	let busy = $state<Op | ''>('');
	let error = $state('');

	// On phones the round Ask Vidhura button sits above this bar, which sticks 0.75rem (12px) from the bottom.
	let barHeight = $state(0);
	$effect(() => {
		command.footBar = barHeight + 12;
		return () => (command.footBar = 0);
	});

	// Price by %
	let priceOpen = $state(false);
	let direction = $state<'up' | 'down'>('up');
	let pctText = $state('');
	let priceError = $state('');
	const pct = $derived.by(() => {
		const clean = pctText.trim().replace(',', '.').replace('%', '');
		return /^\d{1,3}(\.\d{1,2})?$/.test(clean) ? Number(clean) : NaN;
	});
	const pctProblem = $derived.by(() => {
		if (!pctText.trim()) return '';
		if (Number.isNaN(pct) || pct <= 0) return t('catalog.bulk.pct_bad');
		if (direction === 'up' && pct > 100) return t('catalog.bulk.pct_max_up');
		if (direction === 'down' && pct > 50) return t('catalog.bulk.pct_max_down');
		return '';
	});
	const signed = $derived(direction === 'up' ? pct : -pct);
	const ready = $derived(!!pctText.trim() && !pctProblem);
	// Items priced at the counter (price 0) are left alone by the server.
	const priced = $derived(selected.filter((i) => i.price_paise > 0));
	const preview = $derived(
		priced.slice(0, PREVIEW).map((i) => ({ id: i.id, name: i.name, before: i.price_paise, after: ready ? pctPrice(i.price_paise, signed) : i.price_paise }))
	);
	const withSizes = $derived(selected.some((i) => liveVariants(i).length > 0));

	// Move to category
	let moveOpen = $state(false);
	let moveTo = $state('');
	let moveError = $state('');

	function failure(res: { response: Response; error?: unknown } | null): string {
		if (res?.response.status === 403) return t('catalog.not_allowed');
		const parsed = readError(res?.error);
		return parsed.message || Object.values(parsed.fields)[0] || t('common.error');
	}

	async function run(op: Op, value = ''): Promise<string> {
		busy = op;
		error = '';
		const res = await api
			.POST('/api/catalog/item-extras/bulk/', { body: { item_ids: selected.map((i) => i.id), op, value } })
			.catch(() => null);
		busy = '';
		if (!res?.data) return failure(res);
		const n = res.data.length;
		const name = categories.find((c) => c.id === value)?.name ?? '';
		onchanged(res.data, t(`catalog.bulk.done.${op}`, { n, name }));
		return '';
	}

	async function quick(op: Op) {
		error = await run(op);
	}

	function openPrice() {
		direction = 'up';
		pctText = '';
		priceError = '';
		priceOpen = true;
	}

	async function applyPrice(event: SubmitEvent) {
		event.preventDefault();
		if (!ready) {
			priceError = pctProblem || t('catalog.bulk.pct_bad');
			return;
		}
		priceError = await run('price_pct', String(signed));
		if (!priceError) priceOpen = false;
	}

	function openMove() {
		moveTo = '';
		moveError = '';
		moveOpen = true;
	}

	async function applyMove(event: SubmitEvent) {
		event.preventDefault();
		if (!moveTo) {
			moveError = t('catalog.bulk.pick_category');
			return;
		}
		moveError = await run('set_category', moveTo);
		if (!moveError) moveOpen = false;
	}

	const action =
		'inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-paper/10 px-3 py-2 text-sm font-bold whitespace-nowrap ring-1 ring-paper/25 transition hover:bg-paper/20 disabled:cursor-not-allowed disabled:opacity-40';
</script>

{#snippet spinner(op: Op)}
	{#if busy === op}<span class="size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
{/snippet}

<div
	bind:offsetHeight={barHeight}
	class="sticky bottom-3 z-20 mt-5 rounded-2xl bg-ink p-3 text-paper shadow-2xl sm:p-4"
	role="region"
	aria-label={t('catalog.bulk.bar')}
>
	<div class="flex items-center justify-between gap-3">
		<p class="font-bold" aria-live="polite">{count ? t('catalog.bulk.count', { n: count }) : t('catalog.bulk.none')}</p>
		{#if count}
			<button type="button" class="min-h-10 rounded-lg px-3 text-sm font-semibold text-on-dark-2 hover:bg-paper/10" onclick={onclear}>
				{t('catalog.bulk.clear')}
			</button>
		{/if}
	</div>
	{#if error}<p class="mt-2 rounded-lg bg-danger-100 px-3 py-2 text-sm font-semibold text-danger" role="alert">{error}</p>{/if}
	<div class="mt-2 flex flex-wrap gap-2">
		{#if canPrice}
			<button type="button" class={action} disabled={!count || !!busy} onclick={openPrice}>{t('catalog.bulk.price')}</button>
		{/if}
		<button type="button" class={action} disabled={!count || !!busy} onclick={openMove}>{t('catalog.bulk.move')}</button>
		<button type="button" class={action} disabled={!count || !!busy} onclick={() => quick('sold_out')}>
			{@render spinner('sold_out')}{t('catalog.sold_out_today')}
		</button>
		<button type="button" class={action} disabled={!count || !!busy} onclick={() => quick('back_on_sale')}>
			{@render spinner('back_on_sale')}{t('catalog.bulk.back_on_sale')}
		</button>
		<button type="button" class={action} disabled={!count || !!busy} onclick={() => quick('deactivate')}>
			{@render spinner('deactivate')}{t('catalog.bulk.switch_off')}
		</button>
		<button type="button" class={action} disabled={!count || !!busy} onclick={() => quick('activate')}>
			{@render spinner('activate')}{t('catalog.bulk.switch_on')}
		</button>
	</div>
</div>

<Sheet bind:open={priceOpen} title={t('catalog.bulk.price_title')}>
	<form class="flex flex-col gap-4" onsubmit={applyPrice} novalidate>
		{#if priceError}<Notice kind="danger">{priceError}</Notice>{/if}
		<p class="text-sm text-slate">{t('catalog.bulk.price_intro', { n: count })}</p>
		<div class="grid grid-cols-2 gap-1 rounded-xl bg-wash p-1" role="group" aria-label={t('catalog.bulk.direction')}>
			{#each DIRECTIONS as d (d)}
				<button
					type="button"
					aria-pressed={direction === d}
					onclick={() => (direction = d)}
					class="rounded-lg px-3 py-2 text-sm font-bold transition {direction === d ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}"
				>
					{t(`catalog.bulk.${d}`)}
				</button>
			{/each}
		</div>
		<Field id="bulk-pct" label={t('catalog.bulk.pct')} error={pctProblem} hint={t('catalog.bulk.round_hint')}>
			<input
				id="bulk-pct"
				class="input tabular"
				inputmode="decimal"
				autocomplete="off"
				maxlength="6"
				bind:value={pctText}
				aria-invalid={pctProblem ? 'true' : undefined}
			/>
		</Field>

		<div>
			<p class="mb-2 text-sm font-semibold text-ink-2">{t('catalog.bulk.preview')}</p>
			<ul class="divide-y divide-rule rounded-xl bg-wash px-3">
				{#each preview as row (row.id)}
					<li class="flex items-center justify-between gap-3 py-2 text-sm">
						<span class="min-w-0 truncate">{row.name}</span>
						<span class="shrink-0 tabular whitespace-nowrap">
							<span class="text-slate">{rupees(row.before)}</span>
							<span aria-hidden="true"> → </span><span class="sr-only">{t('catalog.bulk.becomes')}</span>
							<span class="font-bold {row.after > row.before ? 'text-success' : row.after < row.before ? 'text-danger' : ''}">{rupees(row.after)}</span>
						</span>
					</li>
				{:else}
					<li class="py-2 text-sm text-slate">{t('catalog.bulk.nothing_priced')}</li>
				{/each}
			</ul>
			{#if priced.length > PREVIEW}<p class="mt-1.5 text-sm text-slate">{t('catalog.bulk.more', { n: formatNumber(priced.length - PREVIEW) })}</p>{/if}
			{#if priced.length < count}<p class="mt-1.5 text-sm text-slate">{t('catalog.bulk.open_skipped', { n: count - priced.length })}</p>{/if}
			{#if withSizes}<p class="mt-1.5 text-sm text-slate">{t('catalog.bulk.sizes_note')}</p>{/if}
		</div>

		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (priceOpen = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy === 'price_pct'} disabled={!ready || !priced.length}>
				{t('catalog.bulk.apply_price', { n: priced.length })}
			</Button>
		</div>
	</form>
</Sheet>

<Sheet bind:open={moveOpen} title={t('catalog.bulk.move_title')}>
	<form class="flex flex-col gap-4" onsubmit={applyMove} novalidate>
		{#if moveError}<Notice kind="danger">{moveError}</Notice>{/if}
		<p class="text-sm text-slate">{t('catalog.bulk.move_intro', { n: count })}</p>
		{#if !categories.length}
			<p class="text-slate">{t('catalog.cat.empty')}</p>
		{:else}
			<fieldset class="flex flex-col gap-1">
				<legend class="sr-only">{t('catalog.f.category')}</legend>
				{#each categories as c (c.id)}
					<label class="flex min-h-11 items-center gap-3 rounded-lg px-2 hover:bg-wash">
						<input type="radio" name="bulk-cat" value={c.id} class="size-4 accent-ink" bind:group={moveTo} />
						<span class="size-3 shrink-0 rounded-full ring-1 ring-rule-2" style:background-color={c.color || 'transparent'}></span>
						<span class="font-semibold">{c.name}</span>
						{#if c.is_active === false}<span class="text-sm text-slate">({t('catalog.cat.hidden')})</span>{/if}
					</label>
				{/each}
			</fieldset>
		{/if}
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (moveOpen = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy === 'set_category'} disabled={!categories.length}>{t('catalog.bulk.move_apply', { n: count })}</Button>
		</div>
	</form>
</Sheet>
