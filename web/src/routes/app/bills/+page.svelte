<script lang="ts">
	import { onDestroy, onMount, tick } from 'svelte';
	import { beforeNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import { command } from '#lib/ai/command.svelte.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { readLocal, writeLocal } from '../home/types.ts';
	import BillCard from './BillCard.svelte';
	import { BillDesk, type Bill } from './bills.svelte.ts';
	import DropZone from './DropZone.svelte';

	// Upload bills: drop in the day's bills, Vidhura reads each one (two at a time), and each becomes a card to check.
	// Stock invoices are saved as stock purchases, everything else as expenses. Nothing is saved without a tap.
	const LOCATION_KEY = 'eq.bills.location';

	const desk = new BillDesk();
	const sum = $derived(desk.summary);
	const canUse = $derived(desk.canStock || desk.canExpense);
	const locations = $derived(app.session?.locations ?? []);

	// Back to the screen that sent the person here (only places inside the app).
	const back = $derived.by(() => {
		const to = page.url.searchParams.get('back') ?? '';
		return to.startsWith('/app') && !to.startsWith('//') ? to : '';
	});
	const backLabel = $derived(
		back.startsWith('/app/money') ? t('bills.back.money') : back.startsWith('/app/inventory') ? t('bills.back.inventory') : back === '/app' ? t('bills.back.home') : t('bills.back')
	);

	function startLocation(): string {
		const list = app.session?.locations ?? [];
		const saved = readLocal(LOCATION_KEY) ?? readLocal('eq.inventory.location');
		return list.find((l) => l.id === saved)?.id ?? list[0]?.id ?? '';
	}
	desk.location = startLocation();

	onMount(() => {
		if (canUse) desk.start();
	});
	onDestroy(() => desk.dispose());

	function addFiles(files: File[]) {
		desk.add(files);
	}

	// One card open at a time; opening one brings it into view.
	async function toggle(b: Bill) {
		const opening = !b.open;
		for (const o of desk.bills) o.open = false;
		b.open = opening;
		if (!opening) return;
		await tick();
		document.getElementById(`bill-${b.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}

	// After a save, the next bill waiting to be checked opens.
	function saved() {
		const next = desk.bills.find((b) => b.status === 'ready' && b.kind !== 'not_a_bill');
		if (next) toggle(next);
	}

	const allDone = $derived(sum.count > 0 && sum.saved > 0 && !sum.unsaved && !sum.reading);
	const canSeeExpenses = $derived(app.can('money.expenses.view'));
	const canSeeStock = $derived(app.can('inventory.stock.view'));

	const parts = $derived(
		[
			sum.count === 1 ? t('bills.sum.bills_one') : t('bills.sum.bills', { n: formatNumber(sum.count) }),
			sum.reading ? t('bills.sum.reading', { n: formatNumber(sum.reading) }) : '',
			sum.saved ? t('bills.sum.saved', { n: formatNumber(sum.saved) }) : '',
			sum.saved ? t('bills.sum.filed', { amount: rupees(sum.filed) }) : '',
			sum.check ? t('bills.sum.check', { n: formatNumber(sum.check) }) : '',
			sum.look ? (sum.look === 1 ? t('bills.sum.look_one') : t('bills.sum.look', { n: formatNumber(sum.look) })) : ''
		].filter(Boolean)
	);

	// On phones the round Ask button sits above the summary bar.
	let barHeight = $state(0);
	$effect(() => {
		if (!sum.count) return;
		command.footBar = barHeight + 12;
		return () => (command.footBar = 0);
	});

	// Leaving with bills not saved yet: ask in the page first (closing the tab gets the browser's own question).
	let leaveOpen = $state(false);
	let leaving = false;
	let leaveTo: { url: URL; delta?: number } | null = null;
	beforeNavigate((nav) => {
		if (leaving || !desk.summary.unsaved) return;
		if (nav.type === 'leave') {
			nav.cancel();
			return;
		}
		if (!nav.to || nav.to.url.pathname === page.url.pathname) return;
		nav.cancel();
		leaveTo = { url: nav.to.url, delta: nav.type === 'popstate' ? nav.delta : undefined };
		leaveOpen = true;
	});

	function leave() {
		const to = leaveTo;
		leaving = true;
		leaveOpen = false;
		if (!to) return;
		if (to.delta) history.go(to.delta);
		else goto(to.url);
	}

	// Files dropped anywhere on the screen are taken too, rather than the browser opening them.
	const hasFiles = (e: DragEvent) => [...(e.dataTransfer?.types ?? [])].includes('Files');
	function onWindowDragOver(e: DragEvent) {
		if (hasFiles(e)) e.preventDefault();
	}
	function onWindowDrop(e: DragEvent) {
		if (!hasFiles(e)) return;
		e.preventDefault();
		if (!canUse) return;
		const files = [...(e.dataTransfer?.files ?? [])];
		if (files.length) addFiles(files);
	}
</script>

<svelte:window ondragover={onWindowDragOver} ondrop={onWindowDrop} />

{#if back}
	<a href={back} class="-mt-2 mb-3 inline-flex min-h-11 items-center gap-1.5 rounded-lg pr-3 text-sm font-bold text-ink-2 hover:text-ink">
		<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.27-5.27a.75.75 0 0 1 0-1.06l5.27-5.27a.75.75 0 0 1 1.06 0Z" /></svg>
		{backLabel}
	</a>
{/if}

<PageHeader eyebrow={app.session?.tenant.name} title={t('bills.title')} intro={t('bills.intro')}>
	{#snippet actions()}
		{#if canUse && locations.length > 1}
			<label class="sr-only" for="bills-location">{t('bills.location')}</label>
			<select
				id="bills-location"
				class="input min-h-11 w-auto max-w-[14rem] py-2 text-sm font-semibold"
				bind:value={desk.location}
				onchange={() => writeLocal(LOCATION_KEY, desk.location)}
			>
				{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
			</select>
		{/if}
	{/snippet}
</PageHeader>

{#if !canUse}
	<Notice kind="warning">{t('bills.no_access')}</Notice>
{:else}
	<div class="flex flex-col gap-4">
		{#if desk.creditsOut}
			<div class="flex flex-col gap-2">
				<Notice kind="warning">{t('bills.err.credits_all')}</Notice>
				{#if desk.canCredits}<div><Button variant="secondary" class="min-h-11" href="/app/settings/credits">{t('bills.top_up')}</Button></div>{/if}
			</div>
		{/if}

		{#if allDone}
			<section class="flex flex-col gap-3 rounded-2xl bg-success-100 p-4 sm:p-5" aria-labelledby="bills-done">
				<div class="flex items-start gap-3 text-success">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-5 shrink-0" fill="currentColor" aria-hidden="true"
						><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
					>
					<div>
						<h2 id="bills-done" class="font-extrabold">{t('bills.done.title')}</h2>
						<p class="text-sm text-ink">{t('bills.done.text', { amount: rupees(sum.filed) })}</p>
					</div>
				</div>
				<div class="flex flex-wrap gap-2">
					{#if sum.toExpenses && canSeeExpenses}<Button variant="secondary" class="min-h-11" href="/app/money?tab=expenses">{t('bills.go.expenses')}</Button>{/if}
					{#if sum.toStock && canSeeStock}<Button variant="secondary" class="min-h-11" href="/app/inventory?tab=purchases">{t('bills.go.purchases')}</Button>{/if}
				</div>
			</section>
		{/if}

		<DropZone compact={sum.count > 0} onfiles={addFiles} />

		{#if desk.categoriesError && desk.canExpense}<Notice kind="warning">{desk.categoriesError}</Notice>{/if}

		{#if sum.count}
			<ul class="flex flex-col gap-3" aria-label={t('bills.list')}>
				{#each desk.bills as b (b.id)}
					<BillCard bill={b} {desk} ontoggle={toggle} onsaved={saved} />
				{/each}
			</ul>

			<div bind:clientHeight={barHeight} class="sticky bottom-3 z-20 mt-2 rounded-2xl bg-ink p-3 text-paper shadow-2xl sm:p-4">
				<div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
					<p class="flex flex-wrap gap-x-1.5 gap-y-0.5 text-sm font-semibold" aria-live="polite">
						{#each parts as part, i (i)}
							<span class="whitespace-nowrap">{#if i}<span class="mr-1.5 text-on-dark-mute" aria-hidden="true">·</span>{/if}{part}</span>
						{/each}
					</p>
					<div class="flex flex-wrap gap-2">
						{#if sum.failed > 1}
							<button type="button" class="inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-bold text-paper ring-1 ring-dark-edge hover:bg-band" onclick={() => desk.retryFailed()}>
								{t('bills.retry_all')}
							</button>
						{/if}
						{#if allDone}
							{#if sum.toExpenses && canSeeExpenses}<a href="/app/money?tab=expenses" class="inline-flex min-h-11 items-center rounded-lg bg-paper px-3 text-sm font-bold text-ink hover:bg-accent-100">{t('bills.go.expenses')}</a>{/if}
							{#if sum.toStock && canSeeStock}<a href="/app/inventory?tab=purchases" class="inline-flex min-h-11 items-center rounded-lg bg-paper px-3 text-sm font-bold text-ink hover:bg-accent-100">{t('bills.go.purchases')}</a>{/if}
						{/if}
					</div>
				</div>
			</div>
		{/if}
	</div>
{/if}

<Sheet bind:open={leaveOpen} title={t('bills.leave.title')}>
	<div class="flex flex-col gap-5">
		<p class="text-ink-2">{desk.summary.unsaved === 1 ? t('bills.leave.text_one') : t('bills.leave.text', { n: formatNumber(desk.summary.unsaved) })}</p>
		<div class="flex flex-col gap-2 sm:flex-row-reverse">
			<Button class="min-h-12" onclick={() => (leaveOpen = false)}>{t('bills.leave.stay')}</Button>
			<Button variant="danger" class="min-h-12" onclick={leave}>{t('bills.leave.go')}</Button>
		</div>
	</div>
</Sheet>
