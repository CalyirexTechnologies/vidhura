<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { aiProblem, plain, type AiProblem } from '#lib/ai/shared.ts';
	import { percent, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import LoadError from './LoadError.svelte';
	import BudgetsSheet from './BudgetsSheet.svelte';
	import MonthPicker from './MonthPicker.svelte';
	import TrendChart from './TrendChart.svelte';
	import { call, mainLabel, monthLabel, problem, whole, type ExpenseLine, type Main, type ProfitMonth } from './money.ts';

	// The month's profit statement, budgets, break-even, a six-month trend and a plain-words AI explanation.
	let {
		location,
		month = $bindable(),
		ongo
	}: { location: string; month: string; ongo: (tab: 'recurring' | 'expenses') => void } = $props();

	let months = $state<ProfitMonth[]>([]);
	let loading = $state(true);
	let error = $state('');
	let budgetsOpen = $state(false);
	let seq = 0;

	let asking = $state(false);
	let reply = $state('');
	let replyFor = $state('');
	let aiError = $state<AiProblem | null>(null);
	let aiMessage = $state('');

	const canManage = $derived(app.can('money.expenses.manage'));
	const canView = $derived(app.can('money.expenses.view'));
	const canAsk = $derived(app.can('ai.chat.use'));

	async function load(m: string, loc: string) {
		const mine = ++seq;
		loading = true;
		const res = await call(api.GET('/api/money/profit/', { params: { query: { month: m, months: 6, ...(loc ? { location: loc } : {}) } } }));
		if (mine !== seq) return;
		loading = false;
		if (res.data) {
			months = ((res.data as { months?: ProfitMonth[] }).months ?? []) as ProfitMonth[];
			error = '';
		} else error = problem(res);
	}

	$effect(() => {
		const m = month;
		const loc = location;
		untrack(() => load(m, loc));
	});

	const cur = $derived(months.at(-1) ?? null);
	const monthName = $derived(monthLabel(month));
	const lines = $derived((cur?.expenses ?? []).filter((e) => e.amount_paise || e.budget_paise));
	const spent = $derived(Object.fromEntries((cur?.expenses ?? []).map((e) => [e.main, e.amount_paise])) as Partial<Record<Main, number>>);
	const grossPct = $derived(cur && cur.net_sales_paise ? (cur.gross_profit_paise * 100) / cur.net_sales_paise : null);
	const lowCoverage = $derived(!!cur && cur.cost_coverage_pct !== null && cur.cost_coverage_pct < 80);
	const nothing = $derived(!!cur && !cur.bills && !cur.operating_expenses_paise && !lines.length);

	function used(e: ExpenseLine): { pct: number; tone: string; text: string } | null {
		if (!e.budget_paise) return null;
		const pct = (e.amount_paise * 100) / e.budget_paise;
		const over = e.amount_paise - e.budget_paise;
		if (over > 0) return { pct, tone: 'bg-danger', text: t('money.p.over_budget', { amount: rupees(whole(over)), budget: rupees(e.budget_paise) }) };
		return {
			pct,
			tone: pct >= 90 ? 'bg-warning' : 'bg-ink-2',
			text: t('money.p.of_budget', { budget: rupees(e.budget_paise), pct: percent(pct) })
		};
	}

	// Asked in English with the month in English; the AI answers in the person's language.
	async function ask() {
		asking = true;
		aiError = null;
		aiMessage = '';
		reply = '';
		const asked = month;
		const question = `Explain my profit for ${monthLabel(asked, { month: 'long', year: 'numeric' }, 'en-IN')} and what to cut`;
		try {
			const { data, error: err, response } = await api.POST('/api/ai/ask/', { body: { message: question, language: i18n.lang } });
			if (asked !== month) return;
			if (data) {
				reply = plain(data.reply);
				replyFor = asked;
			} else {
				aiError = aiProblem(response, err);
				if (aiError === 'other') aiMessage = problem({ error: err, status: response.status });
			}
		} catch {
			aiError = 'network';
		} finally {
			asking = false;
		}
	}

	$effect(() => {
		// a reply is about one month; changing the month clears it
		if (month !== untrack(() => replyFor)) {
			reply = '';
			aiError = null;
		}
	});
</script>

{#snippet row(label: string, amount: number, opts: { strong?: boolean; minus?: boolean; sub?: string; danger?: boolean } = {})}
	<div class="flex items-baseline justify-between gap-3 py-2.5">
		<div class="min-w-0">
			<p class={opts.strong ? 'font-extrabold' : 'font-semibold'}>{label}</p>
			{#if opts.sub}<p class="text-sm text-slate">{opts.sub}</p>{/if}
		</div>
		<p class="shrink-0 tabular {opts.strong ? 'text-lg font-extrabold' : 'font-semibold'} {opts.danger ? 'text-danger' : ''}">
			{opts.minus && amount ? '− ' : ''}{rupees(whole(amount))}
		</p>
	</div>
{/snippet}

<div class="mb-5 flex flex-wrap items-center justify-between gap-3">
	<MonthPicker bind:month />
	{#if canManage}<Button variant="secondary" onclick={() => (budgetsOpen = true)}>{t('money.budgets.set')}</Button>{/if}
</div>

{#if error}<div class="mb-4"><LoadError message={error} onretry={() => load(month, location)} /></div>{/if}

{#if loading && !cur}
	<div class="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]" aria-busy="true" aria-label={t('common.loading')}>
		<div class="h-96 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
		<div class="flex flex-col gap-4">
			<div class="h-40 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
			<div class="h-52 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
		</div>
	</div>
{:else if cur}
	<div class="grid gap-4 transition-opacity lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<!-- the statement -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="profit-title">
			<div class="mb-2 flex flex-wrap items-baseline justify-between gap-2">
				<h2 id="profit-title" class="text-lg font-extrabold">{t('money.p.title', { month: monthName })}</h2>
				<p class="text-xs font-semibold text-slate">{t('money.p.subtitle')}</p>
			</div>

			{#if nothing}
				<div class="flex flex-col items-center gap-3 py-6 text-center">
					<p class="text-slate">{t('money.p.empty')}</p>
					{#if canView}<Button variant="secondary" onclick={() => ongo('expenses')}>{t('money.p.go_expenses')}</Button>{/if}
				</div>
			{:else}
				<div class="divide-y divide-rule">
					{@render row(t('money.p.sales'), cur.sales_paise, { sub: t(cur.bills === 1 ? 'money.p.sales_sub_one' : 'money.p.sales_sub', { count: cur.bills }) })}
					{@render row(t('money.p.net_sales'), cur.net_sales_paise, { sub: t('money.p.net_sales_sub') })}
					<div>
						{@render row(t('money.p.cogs'), cur.cost_of_goods_paise, {
							minus: true,
							sub: cur.cost_coverage_pct === null ? '' : t('money.p.coverage', { pct: percent(cur.cost_coverage_pct) })
						})}
						{#if lowCoverage}
							<div class="mb-2.5">
								<Notice kind="warning">
									{t('money.p.coverage_low')}
									<a href="/app/catalog" class="ml-1 font-bold underline underline-offset-2">{t('money.p.add_costs')}</a>
								</Notice>
							</div>
						{/if}
					</div>
					{@render row(t('money.p.gross'), cur.gross_profit_paise, {
						strong: true,
						danger: cur.gross_profit_paise < 0,
						sub: grossPct === null ? '' : t('money.p.gross_sub', { pct: percent(grossPct) })
					})}

					<div class="py-2.5">
						<p class="font-semibold">{t('money.p.expenses')}</p>
						<p class="text-sm text-slate">{t('money.p.expenses_sub')}</p>
						{#if !lines.length}
							<p class="mt-2 text-sm text-slate">{t('money.p.no_expenses')}</p>
						{:else}
							<ul class="mt-2 flex flex-col gap-3">
								{#each lines as e (e.main)}
									{@const u = used(e)}
									<li>
										<div class="flex items-baseline justify-between gap-3 text-sm">
											<span class="min-w-0 {e.counted_in_cost_of_goods ? 'text-slate' : 'text-ink-2'}">{mainLabel(e.main, e.label)}</span>
											<span class="shrink-0 tabular {e.counted_in_cost_of_goods ? 'text-slate' : 'font-semibold'}">{rupees(whole(e.amount_paise))}</span>
										</div>
										{#if e.counted_in_cost_of_goods}<p class="text-xs text-slate">{t('money.p.in_cogs')}</p>{/if}
										{#if u}
											<div class="mt-1 h-1.5 overflow-hidden rounded-full bg-surface" role="img" aria-label={u.text}>
												<div class="h-full rounded-full {u.tone}" style="width: {Math.min(100, Math.max(2, u.pct))}%"></div>
											</div>
											<p class="mt-0.5 text-xs tabular {u.pct > 100 ? 'font-semibold text-danger' : 'text-slate'}">{u.text}</p>
										{/if}
									</li>
								{/each}
							</ul>
						{/if}
					</div>
					{@render row(t('money.p.total_expenses'), cur.operating_expenses_paise, { minus: true })}

					<div class="-mx-5 mt-1 -mb-5 rounded-b-2xl px-5 py-4 {cur.net_profit_paise < 0 ? 'bg-danger-100' : 'bg-success-100'}">
						<div class="flex items-baseline justify-between gap-3">
							<div class="min-w-0">
								<p class="font-extrabold">{cur.net_profit_paise < 0 ? t('money.p.net_loss') : t('money.p.net')}</p>
								<p class="text-sm text-ink-2">{cur.net_margin_pct === null ? t('money.p.no_sales') : t('money.p.margin', { pct: percent(cur.net_margin_pct) })}</p>
							</div>
							<p class="shrink-0 text-2xl font-extrabold tabular {cur.net_profit_paise < 0 ? 'text-danger' : 'text-success'}">{rupees(whole(cur.net_profit_paise))}</p>
						</div>
					</div>
				</div>
			{/if}
		</section>

		<div class="flex min-w-0 flex-col gap-4">
			<!-- the AI explains the month -->
			{#if canAsk}
				<section class="rounded-2xl bg-band p-5 text-on-dark" aria-labelledby="profit-ai">
					<h2 id="profit-ai" class="flex items-center gap-2 text-lg font-extrabold">
						<svg viewBox="0 0 20 20" class="size-5 text-accent-400" fill="currentColor" aria-hidden="true"><path d="M10 1.5a.75.75 0 0 1 .72.54l1.1 3.84a3 3 0 0 0 2.05 2.05l3.84 1.1a.75.75 0 0 1 0 1.44l-3.84 1.1a3 3 0 0 0-2.05 2.05l-1.1 3.84a.75.75 0 0 1-1.44 0l-1.1-3.84a3 3 0 0 0-2.05-2.05l-3.84-1.1a.75.75 0 0 1 0-1.44l3.84-1.1a3 3 0 0 0 2.05-2.05l1.1-3.84A.75.75 0 0 1 10 1.5Z" /></svg>
						{t('money.ai.title')}
					</h2>
					<p class="mt-1 text-sm text-on-dark-2">{t('money.ai.intro', { month: monthName })}</p>
					{#if asking}
						<div class="mt-4 flex flex-col gap-2" aria-busy="true" aria-label={t('money.ai.thinking')}>
							<span class="h-3 w-full animate-pulse rounded bg-on-dark/20"></span>
							<span class="h-3 w-5/6 animate-pulse rounded bg-on-dark/20"></span>
							<span class="h-3 w-2/3 animate-pulse rounded bg-on-dark/20"></span>
						</div>
					{:else if reply}
						<p class="mt-4 text-sm leading-relaxed whitespace-pre-line text-on-dark" aria-live="polite">{reply}</p>
					{:else if aiError}
						<p class="mt-4 rounded-lg bg-on-dark/10 px-3 py-2 text-sm text-on-dark" role="alert">
							{aiError === 'no_credits'
								? t('money.ai.no_credits')
								: aiError === 'unavailable'
									? t('money.ai.unavailable')
									: aiError === 'network'
										? t('money.offline')
										: aiMessage || t('common.error')}
						</p>
					{/if}
					<button
						type="button"
						class="mt-4 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-bold text-paper hover:bg-accent-500 disabled:opacity-60 sm:w-auto"
						disabled={asking}
						onclick={ask}
					>
						{reply ? t('money.ai.ask_again') : t('money.ai.ask')}
					</button>
				</section>
			{/if}

			<!-- break-even -->
			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="profit-break-even">
				<h2 id="profit-break-even" class="text-lg font-extrabold">{t('money.be.title')}</h2>
				{#if cur.break_even_sales_paise !== null}
					<p class="mt-2 text-2xl font-extrabold tabular">{t('money.be.amount', { amount: rupees(whole(cur.break_even_sales_paise)) })}</p>
					<p class="mt-1 text-sm text-ink-2">{t('money.be.explain', { amount: rupees(whole(cur.break_even_sales_paise)), fixed: rupees(whole(cur.monthly_fixed_costs_paise)) })}</p>
					{#if cur.net_sales_paise >= cur.break_even_sales_paise}
						<p class="mt-2 text-sm font-semibold text-success">{t('money.be.above', { month: monthName, amount: rupees(whole(cur.net_sales_paise - cur.break_even_sales_paise)) })}</p>
					{:else}
						<p class="mt-2 text-sm font-semibold text-warning">{t('money.be.below', { month: monthName, amount: rupees(whole(cur.break_even_sales_paise - cur.net_sales_paise)) })}</p>
					{/if}
				{:else if !cur.monthly_fixed_costs_paise}
					<p class="mt-2 text-sm text-ink-2">{t('money.be.no_fixed')}</p>
					<div class="mt-3"><Button variant="secondary" onclick={() => ongo('recurring')}>{t('money.be.add_bills')}</Button></div>
				{:else}
					<p class="mt-2 text-sm text-ink-2">{t('money.be.no_margin', { fixed: rupees(whole(cur.monthly_fixed_costs_paise)) })}</p>
				{/if}
			</section>

			<!-- six months -->
			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="profit-trend">
				<h2 id="profit-trend" class="mb-3 text-lg font-extrabold">{t('money.trend.title')}</h2>
				<TrendChart {months} selected={month} />
			</section>
		</div>
	</div>
{/if}

<BudgetsSheet bind:open={budgetsOpen} {spent} {monthName} onsaved={() => load(month, location)} />
