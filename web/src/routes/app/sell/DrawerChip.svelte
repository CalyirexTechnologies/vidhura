<script lang="ts">
	// The cash drawer at this location: open it with a float, see the cash that should be in it, close it with a count.
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { attempts, sendOnce } from '#lib/api/idempotency.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatDateTime, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, problem, toPaise } from './helpers.ts';

	type Shift = components['schemas']['ShiftOut'];
	type Figures = { opening_float_paise: number; cash_sales_paise: number; cash_refunds_paise: number; expected_paise: number };

	let { location, refresh = 0 }: { location: string; refresh?: number } = $props();

	let status = $state<'loading' | 'open' | 'closed' | 'hidden'>('loading');
	let shift = $state<Shift | null>(null);
	let open = $state(false);
	let float = $state('');
	let counted = $state('');
	let note = $state('');
	let busy = $state(false);
	let error = $state('');
	let result = $state<{ expected: number; counted: number } | null>(null);

	const figures = $derived((shift?.figures ?? {}) as Partial<Figures>);
	// Closing twice (a double tap, a retry after a dropped connection) must not close or count twice.
	const closeKeys = attempts();
	const difference = $derived(result ? result.counted - result.expected : 0);

	async function load(loc: string) {
		const res = await call(api.GET('/api/drawer/current/', { params: { query: { location: loc } } }));
		if (loc !== location) return; // the location changed while this was loading
		if (res.data) {
			shift = res.data;
			status = 'open';
		} else if (res.status === 404) {
			shift = null;
			status = 'closed';
		} else if (status === 'loading') {
			status = 'hidden';
		}
	}

	$effect(() => {
		const loc = location;
		if (loc && refresh >= 0) untrack(() => load(loc));
	});

	function start() {
		error = '';
		result = null;
		float = '';
		counted = '';
		note = '';
		open = true;
		load(location);
	}

	async function openDrawer(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		error = '';
		const res = await call(api.POST('/api/drawer/open/', { body: { location, opening_float_paise: toPaise(float) } }));
		busy = false;
		if (!res.data) {
			error = problem(res);
			if (res.status) load(location);
			return;
		}
		shift = res.data;
		status = 'open';
		open = false;
	}

	async function closeDrawer(event: SubmitEvent) {
		event.preventDefault();
		if (!shift) return;
		busy = true;
		error = '';
		const id = shift.id;
		const body = { counted_paise: toPaise(counted), note: note.trim() };
		const key = closeKeys.keyFor({ id, ...body });
		const res = await call(sendOnce(key, (headers) => api.POST('/api/drawer/{id}/close/', { params: { path: { id } }, body, headers })));
		busy = false;
		if (!res.data) {
			error = problem(res);
			return;
		}
		closeKeys.done();
		result = { expected: res.data.expected_paise ?? figures.expected_paise ?? 0, counted: res.data.counted_paise ?? toPaise(counted) };
		shift = null;
		status = 'closed';
	}
</script>

{#if status !== 'hidden'}
	<button
		type="button"
		class="inline-flex min-h-10 items-center gap-2 rounded-full bg-paper px-3.5 text-sm font-bold whitespace-nowrap ring-1 ring-rule-2 transition hover:bg-wash"
		onclick={start}
	>
		<span class="size-2.5 rounded-full {status === 'open' ? 'bg-success' : 'bg-rule-2'}" aria-hidden="true"></span>
		{#if status === 'open'}
			{t('sell.drawer.open_chip')}
			<span class="font-semibold text-slate tabular">{rupees(figures.expected_paise)}</span>
		{:else if status === 'closed'}
			{t('sell.drawer.closed_chip')}
		{:else}
			{t('sell.drawer.title')}
		{/if}
	</button>
{/if}

<Sheet bind:open title={t('sell.drawer.title')}>
	<div class="flex flex-col gap-4">
		{#if error}<Notice kind="danger">{error}</Notice>{/if}

		{#if result}
			<div class="flex flex-col gap-2 rounded-2xl bg-wash p-4">
				<div class="flex justify-between gap-3"><span>{t('sell.drawer.expected')}</span><span class="font-bold tabular">{rupees(result.expected)}</span></div>
				<div class="flex justify-between gap-3"><span>{t('sell.drawer.counted')}</span><span class="font-bold tabular">{rupees(result.counted)}</span></div>
			</div>
			<Notice kind={difference === 0 ? 'success' : difference > 0 ? 'info' : 'danger'}>
				{difference === 0
					? t('sell.drawer.matches')
					: difference > 0
						? t('sell.drawer.extra', { amount: rupees(difference) })
						: t('sell.drawer.short', { amount: rupees(-difference) })}
			</Notice>
			<div class="flex justify-end"><Button onclick={() => (open = false)}>{t('common.close')}</Button></div>
		{:else if status === 'open' && shift}
			<p class="text-sm text-slate">{t('sell.drawer.opened_at', { time: formatDateTime(shift.created_at) })}</p>
			<dl class="flex flex-col gap-2 rounded-2xl bg-wash p-4">
				<div class="flex justify-between gap-3"><dt>{t('sell.drawer.float')}</dt><dd class="tabular">{rupees(figures.opening_float_paise)}</dd></div>
				<div class="flex justify-between gap-3"><dt>{t('sell.drawer.cash_sales')}</dt><dd class="tabular">+{rupees(figures.cash_sales_paise)}</dd></div>
				{#if figures.cash_refunds_paise}
					<div class="flex justify-between gap-3"><dt>{t('sell.drawer.cash_refunds')}</dt><dd class="tabular">−{rupees(figures.cash_refunds_paise)}</dd></div>
				{/if}
				<div class="flex justify-between gap-3 border-t border-rule pt-2 font-extrabold">
					<dt>{t('sell.drawer.expected')}</dt><dd class="text-lg tabular">{rupees(figures.expected_paise)}</dd>
				</div>
			</dl>
			<form class="flex flex-col gap-4" onsubmit={closeDrawer}>
				<Field id="drawer-counted" label={t('sell.drawer.count_label')} hint={t('sell.drawer.count_hint')}>
					<input id="drawer-counted" class="input text-lg tabular" inputmode="decimal" autocomplete="off" required bind:value={counted} />
				</Field>
				<Field id="drawer-note" label={t('sell.drawer.note')} optional={t('common.optional')}>
					<input id="drawer-note" class="input" autocomplete="off" bind:value={note} />
				</Field>
				<div class="flex justify-end gap-2">
					<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
					<Button type="submit" variant="danger" loading={busy} disabled={!counted.trim()}>{t('sell.drawer.close')}</Button>
				</div>
			</form>
		{:else}
			<p class="text-slate">{t('sell.drawer.closed_intro')}</p>
			<form class="flex flex-col gap-4" onsubmit={openDrawer}>
				<Field id="drawer-float" label={t('sell.drawer.float_label')} hint={t('sell.drawer.float_hint')}>
					<input id="drawer-float" class="input text-lg tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={float} />
				</Field>
				<div class="flex justify-end gap-2">
					<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
					<Button type="submit" loading={busy}>{t('sell.drawer.open')}</Button>
				</div>
			</form>
		{/if}
	</div>
</Sheet>
