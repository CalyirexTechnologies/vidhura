<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatDateTime, formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { featureLabel, unitLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import {
		bestPack,
		call,
		daysLeft,
		extraPercent,
		problem,
		roundish,
		shownStatus,
		unitCosts,
		type PackKey,
		type Packs,
		type Purchase,
		type PurchaseStatus,
		type Summary
	} from './credits.ts';
	import PaySheet from './PaySheet.svelte';
	import UsageLog from './UsageLog.svelte';

	// Credits as the client sees them: what is left and how long it lasts, where it went this month, buying a pack by
	// UPI (owners only) and past purchases. Clients never see our costs or provider prices here (spec §18).
	let summary = $state<Summary | null>(null);
	let packs = $state<Packs | null>(null);
	let purchases = $state<Purchase[]>([]);
	let loadError = $state('');
	let sheetOpen = $state(false);
	let sheet = $state<ReturnType<typeof PaySheet>>();

	const canSee = $derived(app.can('business.credits.view'));
	const canBuy = $derived(app.can('business.subscription.manage'));

	async function loadSummary() {
		const res = await call(api.GET('/api/credits/'));
		if (res.data) {
			summary = res.data;
			loadError = '';
		} else if (!summary) loadError = problem(res);
	}

	async function loadPacks() {
		const res = await call(api.GET('/api/credits/packs/'));
		if (res.data) packs = res.data;
	}

	async function loadPurchases() {
		const res = await call(api.GET('/api/credits/purchases/'));
		if (!res.data) return;
		purchases = res.data;
		// A QR paid while nobody was watching: asking about it once adds the credits.
		const waiting = res.data.filter((p) => shownStatus(p) === 'pending');
		if (!waiting.length) return;
		const fresh = await Promise.all(waiting.map((p) => call(api.GET('/api/credits/purchases/{id}/', { params: { path: { id: p.id } } }))));
		const byId = new Map(fresh.flatMap((r) => (r.data ? [[r.data.id, r.data] as const] : [])));
		purchases = purchases.map((p) => byId.get(p.id) ?? p);
		if ([...byId.values()].some((p) => p.status === 'paid')) loadSummary();
	}

	function reload() {
		loadSummary();
		loadPurchases();
	}

	onMount(() => {
		loadSummary();
		loadPacks();
		loadPurchases();
	});

	const days = $derived(summary ? daysLeft(summary) : null);
	const daysText = $derived.by(() => {
		if (!summary) return '';
		if (days === null) return t('credits.no_pace');
		if (days === 0) return t('credits.today_left');
		if (days === 1) return t('credits.day_left');
		if (days > 365) return t('credits.year_plus');
		return t('credits.days_left', { n: formatNumber(days) });
	});
	const lowDays = $derived(days !== null && days < 7);

	const used = $derived(Number(summary?.used_this_month ?? 0));
	const maxUse = $derived(Math.max(1, ...(summary?.by_feature.map((f) => Number(f.credits)) ?? [1])));
	const costs = $derived(unitCosts(summary?.rates));
	const best = $derived(bestPack(packs?.packs ?? []));

	// Token and character prices are tiny per unit, so show them per 1,000 (and listening per minute): no misleading rounding.
	function rate(unit: string, n: string): string {
		if (unit === 'seconds') return t('credits.per', { n: formatNumber(Number(n) * 60, 2), unit: unitLabel('minutes') });
		const perThousand = unit.endsWith('tokens') || unit === 'characters';
		const value = perThousand ? Number(n) * 1000 : Number(n);
		return t('credits.per', { n: formatNumber(value, 2), unit: unitLabel(perThousand ? `${unit}_k` : unit) });
	}

	const STATUS_STYLE: Record<PurchaseStatus, string> = {
		paid: 'bg-success-100 text-success',
		pending: 'bg-warning-100 text-warning',
		failed: 'bg-danger-100 text-danger',
		expired: 'bg-surface text-slate',
		cancelled: 'bg-surface text-slate'
	};

	function buy(key: string, credits: number) {
		sheet?.buy(key as PackKey, credits);
	}
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('credits.title')} intro={t('credits.intro2')}>
	{#snippet actions()}
		{#if app.me?.user.is_platform_staff}
			<Button variant="secondary" class="min-h-11" href="/app/platform/costs">{t('credits.staff_costs')}</Button>
		{/if}
		{#if canBuy && packs?.can_pay}
			<Button variant="accent" class="min-h-11" href="#buy">{t('credits.buy')}</Button>
		{/if}
	{/snippet}
</PageHeader>

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !canSee}
	<Notice kind="warning">{t('credits.no_access')}</Notice>
{:else if !summary && loadError}
	<Notice kind="danger">
		{loadError}
		<button type="button" class="ml-1 min-h-11 font-bold underline underline-offset-2" onclick={loadSummary}>{t('common.retry')}</button>
	</Notice>
{:else if !summary}
	<div class="grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]" aria-busy="true" aria-label={t('common.loading')}>
		<div class="h-52 animate-pulse rounded-2xl bg-ink/80"></div>
		<div class="h-52 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
	</div>
{:else}
	{#if summary.low_balance}<div class="mb-4"><Notice kind="warning">{t('credits.low')}</Notice></div>{/if}

	<div class="mb-8 grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
		<section class="relative flex min-w-0 flex-col overflow-hidden rounded-2xl bg-ink p-5 text-on-dark sm:p-7" aria-labelledby="credits-left">
			<h2 id="credits-left" class="eyebrow mb-2 !text-on-dark-mute">{t('credits.balance')}</h2>
			<p class="text-5xl font-extrabold tabular sm:text-6xl">{formatNumber(summary.balance, 1)}</p>
			<p class="mt-3 inline-flex w-fit items-center gap-2 rounded-full px-3 py-1 text-sm font-bold {lowDays ? 'bg-accent text-paper' : 'bg-white/10 text-on-dark-2'}">
				{daysText}
			</p>
			{#if Number(summary.balance) > 0}
				<p class="mt-4 max-w-sm text-on-dark-2">
					{t('credits.balance_buys', {
						answers: formatNumber(roundish(Number(summary.balance) / costs.answer)),
						offers: formatNumber(roundish(Number(summary.balance) / costs.offer))
					})}
				</p>
			{/if}
			<div class="min-h-6 flex-1" aria-hidden="true"></div>
			<div class="flex flex-wrap gap-x-6 gap-y-1 border-t border-dark-edge pt-4 text-sm text-on-dark-2">
				{#if Number(summary.monthly_allowance) > 0}
					<span class="tabular">{t('credits.of_allowance', { used: formatNumber(used, 1), allowance: formatNumber(summary.monthly_allowance, 0) })}</span>
				{:else}
					<span class="tabular">{t('credits.used_short', { n: formatNumber(used, 1) })}</span>
				{/if}
			</div>
			{#if !canBuy}<p class="mt-2 text-sm text-on-dark-mute">{t('credits.ask_owner')}</p>{/if}
		</section>

		<section class="min-w-0 rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6" aria-labelledby="credits-where">
			<div class="mb-4 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
				<h2 id="credits-where" class="text-lg font-extrabold">{t('credits.by_feature')}</h2>
				{#if used > 0}<span class="text-sm font-semibold text-slate tabular">{t('credits.total_used', { n: formatNumber(used, 1) })}</span>{/if}
			</div>
			{#if !summary.by_feature.length}
				<p class="text-slate">{t('credits.none_used')}</p>
			{:else}
				<ul class="flex flex-col gap-3.5">
					{#each summary.by_feature as f (f.feature)}
						{@const n = Number(f.credits)}
						<li>
							<div class="mb-1.5 flex justify-between gap-3 text-sm">
								<span class="min-w-0 font-semibold">{featureLabel(f)}</span>
								<span class="shrink-0 tabular">
									<span class="font-bold">{formatNumber(n, 1)}</span>
									<span class="text-slate"> · {t('credits.share', { pct: formatNumber(used ? (n / used) * 100 : 0) })}</span>
								</span>
							</div>
							<div class="h-2.5 rounded-full bg-surface" aria-hidden="true">
								<div class="h-2.5 rounded-full bg-accent" style="width: {Math.max(2, (n / maxUse) * 100)}%"></div>
							</div>
						</li>
					{/each}
				</ul>
			{/if}
		</section>
	</div>

	<UsageLog />

	{#if canBuy}
		<section id="buy" class="mb-8 scroll-mt-24" aria-labelledby="credits-buy">
			<div class="mb-4">
				<h2 id="credits-buy" class="text-2xl font-extrabold">{t('credits.buy')}</h2>
				<p class="mt-1 text-slate">{t('credits.buy_intro')}</p>
			</div>
			{#if packs && !packs.can_pay}<div class="mb-4"><Notice kind="warning">{t('credits.cant_pay')}</Notice></div>{/if}
			{#if !packs}
				<div class="grid gap-3 sm:grid-cols-3" aria-busy="true" aria-label={t('common.loading')}>
					{#each [0, 1, 2] as i (i)}<div class="h-64 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
				</div>
			{:else}
				<ul class="grid gap-4 pt-2 sm:grid-cols-3">
					{#each packs.packs as p (p.key)}
						{@const extra = extraPercent(p, packs.packs)}
						{@const isBest = p.key === best}
						<li class="relative flex min-w-0 flex-col gap-3 rounded-2xl bg-paper p-5 {isBest ? 'ring-2 ring-accent' : 'ring-1 ring-rule'}">
							{#if isBest}
								<span class="absolute -top-3 left-4 rounded-full bg-accent px-2.5 py-0.5 text-xs font-bold tracking-wide text-paper uppercase">{t('credits.pack.best')}</span>
							{/if}
							<div class="flex flex-wrap items-center justify-between gap-2">
								<p class="text-xl font-extrabold tabular">{t('credits.pack.credits', { n: formatNumber(p.credits) })}</p>
								{#if extra}<span class="rounded-full bg-success-100 px-2 py-0.5 text-xs font-bold text-success">{t('credits.pack.extra', { n: extra })}</span>{/if}
							</div>
							<div>
								<p class="text-3xl font-extrabold tabular">{rupees(p.total_paise)}</p>
								<p class="mt-0.5 text-sm text-slate tabular">
									{t('credits.pack.gst', { price: rupees(p.price_paise), gst: rupees(p.gst_paise) })}
									· {t('credits.pack.per_credit', { rate: rupees(Math.round(p.price_paise / p.credits), { decimals: true }) })}
								</p>
							</div>
							<p class="flex items-start gap-2 text-sm text-ink-2">
								<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-accent" fill="currentColor" aria-hidden="true"
									><path d="M10 1.5a.75.75 0 0 1 .7.48l1.62 4.2 4.2 1.62a.75.75 0 0 1 0 1.4l-4.2 1.62-1.62 4.2a.75.75 0 0 1-1.4 0l-1.62-4.2-4.2-1.62a.75.75 0 0 1 0-1.4l4.2-1.62 1.62-4.2A.75.75 0 0 1 10 1.5Z" /></svg
								>
								{t('credits.pack.buys', { answers: formatNumber(roundish(p.credits / costs.answer)), offers: formatNumber(roundish(p.credits / costs.offer)) })}
							</p>
							<Button variant={isBest ? 'accent' : 'primary'} class="mt-auto min-h-11 w-full" disabled={!packs.can_pay} onclick={() => buy(p.key, p.credits)}>
								{t('credits.pack.buy', { amount: rupees(p.total_paise) })}
							</Button>
						</li>
					{/each}
				</ul>
			{/if}
			<p class="mt-4 flex items-start gap-2 text-sm text-slate">
				<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
					><path fill-rule="evenodd" d="M4.5 2A1.5 1.5 0 0 0 3 3.5v13.75a.75.75 0 0 0 1.16.63L6 16.7l1.84 1.18a.75.75 0 0 0 .82 0L10.5 16.7l1.84 1.18a.75.75 0 0 0 .82 0L15 16.7l1.84 1.18A.75.75 0 0 0 18 17.25V3.5A1.5 1.5 0 0 0 16.5 2h-12ZM6 6.75A.75.75 0 0 1 6.75 6h6.5a.75.75 0 0 1 0 1.5h-6.5A.75.75 0 0 1 6 6.75Zm.75 2.75a.75.75 0 0 0 0 1.5h3.5a.75.75 0 0 0 0-1.5h-3.5Z" clip-rule="evenodd" /></svg
				>
				<span>
					{t('credits.expenses_note')}
					{#if app.can('money.expenses.view')}<a href="/app/money?tab=expenses" class="font-bold text-ink underline underline-offset-2">{t('credits.see_expenses')}</a>{/if}
				</span>
			</p>
		</section>
	{/if}

	<div class="grid items-start gap-6 lg:grid-cols-2">
		<section class="min-w-0 rounded-2xl bg-paper ring-1 ring-rule" aria-labelledby="credits-history">
			<h2 id="credits-history" class="px-5 pt-5 pb-2 text-lg font-extrabold">{t('credits.history')}</h2>
			{#if !purchases.length}
				<p class="px-5 pb-5 text-slate">{t('credits.history_empty')}</p>
			{:else}
				<ul class="divide-y divide-rule">
					{#each purchases as p (p.id)}
						{@const status = shownStatus(p)}
						<li class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-3.5">
							<div class="min-w-0">
								<p class="font-bold">
									{t('credits.history_row', { n: formatNumber(p.credits) })}
									<span class="font-semibold text-slate tabular">· {rupees(p.amount_paise)}</span>
								</p>
								<p class="text-sm text-slate tabular">
									{formatDateTime(p.created_at)}
									{#if p.invoice_number}· {t('credits.invoice', { n: p.invoice_number })}{/if}
								</p>
							</div>
							<div class="flex items-center gap-2">
								<span class="rounded-full px-2.5 py-0.5 text-xs font-bold {STATUS_STYLE[status]}">{t(`credits.status.${status}`)}</span>
								{#if status === 'pending' && canBuy}
									<Button variant="secondary" class="min-h-11" onclick={() => sheet?.resume(p)}>{t('credits.resume')}</Button>
								{/if}
							</div>
						</li>
					{/each}
				</ul>
			{/if}
		</section>

		<section class="min-w-0 rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="credits-rates">
			<h2 id="credits-rates" class="mb-3 text-lg font-extrabold">{t('credits.rates')}</h2>
			<ul class="divide-y divide-rule text-sm">
				{#each summary.rates as r (r.feature)}
					<li class="flex flex-wrap justify-between gap-x-3 gap-y-0.5 py-2.5">
						<span class="font-semibold">{featureLabel(r)}</span>
						<span class="text-slate tabular">{Object.entries(r.per_unit).map(([unit, n]) => rate(unit, n)).join(' · ')}</span>
					</li>
				{/each}
			</ul>
		</section>
	</div>
{/if}

<PaySheet bind:this={sheet} bind:open={sheetOpen} sandbox={packs?.sandbox ?? false} balance={summary?.balance ?? null} onchange={reload} />
