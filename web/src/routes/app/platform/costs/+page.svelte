<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { featureLabel, templateLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';

	// Vidhura staff only: what each business really cost us in provider bills in a month, against the credits it was
	// charged (at the smallest pack's price per credit), and the margin. Business owners never see this page or its numbers.
	type Costs = components['schemas']['PlatformCostsOut'];
	type Business = components['schemas']['PlatformBusinessOut'];

	const isStaff = $derived(!!app.me?.user.is_platform_staff);
	let month = $state('');
	let data = $state<Costs | null>(null);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	async function load(m: string) {
		const mine = ++seq;
		loading = true;
		try {
			const { data: out, response } = await api.GET('/api/platform/costs/', { params: { query: m ? { month: m } : {} } });
			if (mine !== seq) return;
			if (out) {
				data = out;
				month = out.month;
				error = '';
			} else error = response.status === 403 ? t('platform.no_access') : t('platform.error');
		} catch {
			if (mine === seq) error = t('platform.error');
		}
		if (mine === seq) loading = false;
	}

	// This month first; picking another month loads that one.
	$effect(() => {
		if (isStaff) untrack(() => load(''));
	});

	const monthName = (key: string) => {
		const [y, m] = key.split('-').map(Number);
		return new Intl.DateTimeFormat(i18n.locale, { month: 'long', year: 'numeric' }).format(new Date(y, m - 1, 1));
	};
	const money = (paise: number) => rupees(paise, { decimals: Math.abs(paise) < 100_000 });
	const pct = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${formatNumber(v, 1)}%`);
	const tone = (paise: number) => (paise < 0 ? 'text-danger' : '');
	const topCost = $derived(Math.max(1, ...(data?.by_provider.map((p) => p.cost_paise) ?? [1])));
	const label = (f: { feature: string; label: string }) => featureLabel(f);
	const businesses = $derived(data ? [...data.businesses, ...(data.platform.events ? [data.platform] : [])] : []);
	const nameOf = (b: Business) => (b.tenant_id ? b.name : t('platform.no_business'));
</script>

<PageHeader eyebrow={t('platform.eyebrow')} title={t('platform.title')} intro={t('platform.intro')}>
	{#snippet actions()}
		{#if isStaff && data}
			<label class="flex items-center gap-2 text-sm font-semibold text-ink-2">
				<span class="sr-only sm:not-sr-only">{t('platform.month')}</span>
				<select class="input min-h-11 py-2" bind:value={month} onchange={() => load(month)} aria-label={t('platform.month')}>
					{#each data.months as m (m)}<option value={m}>{monthName(m)}</option>{/each}
				</select>
			</label>
		{/if}
	{/snippet}
</PageHeader>

{#if !app.me}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !isStaff}
	<Notice kind="warning">{t('platform.no_access')}</Notice>
{:else if error && !data}
	<Notice kind="danger">
		{error}
		<button type="button" class="ml-1 min-h-11 font-bold underline underline-offset-2" onclick={() => load(month)}>{t('common.retry')}</button>
	</Notice>
{:else if !data}
	<div class="grid gap-3 sm:grid-cols-3" aria-busy="true" aria-label={t('common.loading')}>
		{#each [0, 1, 2] as i (i)}<div class="h-28 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
{:else}
	<div class="flex flex-col gap-6 transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
		<!-- The month at a glance -->
		<section class="grid gap-3 sm:grid-cols-3" aria-label={t('platform.totals')}>
			<div class="rounded-2xl bg-ink p-5 text-on-dark">
				<p class="eyebrow !text-on-dark-mute">{t('platform.cost')}</p>
				<p class="mt-1 text-3xl font-extrabold tabular">{money(data.totals.cost_paise)}</p>
				<p class="mt-1 text-sm text-on-dark-2 tabular">{t('platform.calls', { n: formatNumber(data.totals.events) })}</p>
			</div>
			<div class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
				<p class="eyebrow">{t('platform.charged')}</p>
				<p class="mt-1 text-3xl font-extrabold tabular">{money(data.totals.credits_value_paise)}</p>
				<p class="mt-1 text-sm text-slate tabular">
					{t('platform.credits', { n: formatNumber(data.totals.credits, 1) })} · {t('platform.per_credit', { rate: rupees(Number(data.paise_per_credit), { decimals: true }) })}
				</p>
			</div>
			<div class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
				<p class="eyebrow">{t('platform.margin')}</p>
				<p class="mt-1 text-3xl font-extrabold tabular {tone(data.totals.margin_paise)}">{money(data.totals.margin_paise)}</p>
				<p class="mt-1 text-sm text-slate tabular">{t('platform.margin_pct', { pct: pct(data.totals.margin_pct) })}</p>
			</div>
		</section>

		{#if data.unpriced.length || data.estimated_paise || data.simulated_events}
			<div class="flex flex-col gap-2">
				{#if data.unpriced.length}
					<Notice kind="warning">
						{t('platform.unpriced', { list: data.unpriced.map((u) => `${u.provider}/${u.sku} (${formatNumber(u.events)})`).join(', ') })}
					</Notice>
				{/if}
				<p class="text-sm text-slate">
					{#if data.estimated_paise}{t('platform.estimated', { amount: money(data.estimated_paise) })}{/if}
					{#if data.simulated_events}{t('platform.simulated', { n: formatNumber(data.simulated_events) })}{/if}
				</p>
			</div>
		{/if}

		<!-- Who we paid -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6" aria-labelledby="platform-providers">
			<h2 id="platform-providers" class="mb-3 text-lg font-extrabold">{t('platform.by_provider')}</h2>
			{#if !data.by_provider.length}
				<p class="text-slate">{t('platform.nothing')}</p>
			{:else}
				<ul class="flex flex-col gap-3">
					{#each data.by_provider as p (p.provider)}
						<li>
							<div class="mb-1 flex justify-between gap-3 text-sm">
								<span class="font-semibold">{p.provider}</span>
								<span class="tabular"><span class="font-bold">{money(p.cost_paise)}</span> <span class="text-slate">· {t('platform.calls', { n: formatNumber(p.events) })}</span></span>
							</div>
							<div class="h-2 rounded-full bg-surface" aria-hidden="true">
								<div class="h-2 rounded-full bg-accent" style="width: {Math.max(1, (p.cost_paise / topCost) * 100)}%"></div>
							</div>
						</li>
					{/each}
				</ul>
			{/if}
		</section>

		<!-- Business by business -->
		<section aria-labelledby="platform-businesses">
			<h2 id="platform-businesses" class="mb-3 text-lg font-extrabold">{t('platform.by_business')}</h2>
			{#if !businesses.length}
				<p class="rounded-2xl bg-paper p-5 text-slate ring-1 ring-rule">{t('platform.nothing')}</p>
			{:else}
				<div class="overflow-hidden rounded-2xl bg-paper ring-1 ring-rule">
					<div
						class="hidden grid-cols-[minmax(0,1fr)_7.5rem_9rem_7.5rem_5rem] gap-x-4 border-b border-rule bg-wash px-5 py-2 text-xs font-bold tracking-wide text-slate uppercase md:grid"
						aria-hidden="true"
					>
						<span>{t('platform.col.business')}</span>
						<span class="text-right">{t('platform.col.cost')}</span>
						<span class="text-right">{t('platform.col.charged')}</span>
						<span class="text-right">{t('platform.col.margin')}</span>
						<span class="text-right">%</span>
					</div>
					<ul class="divide-y divide-rule">
						{#each businesses as b (b.tenant_id || 'platform')}
							<li>
								<details class="group">
									<summary class="flex min-h-11 cursor-pointer list-none flex-col gap-2 px-4 py-3 hover:bg-wash sm:px-5 md:grid md:grid-cols-[minmax(0,1fr)_7.5rem_9rem_7.5rem_5rem] md:items-center md:gap-x-4">
										<span class="flex min-w-0 items-center gap-2">
											<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition group-open:rotate-90" fill="currentColor" aria-hidden="true"
												><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
											>
											<span class="min-w-0">
												<span class="block truncate font-bold">{nameOf(b)}</span>
												{#if b.template}<span class="block text-xs text-slate">{templateLabel(b.template)}</span>{/if}
											</span>
										</span>
										<!-- Phone: the three numbers side by side under the name. -->
										<span class="grid grid-cols-3 gap-2 pl-6 text-sm md:hidden">
											<span><span class="block text-xs text-slate">{t('platform.col.cost')}</span><span class="font-bold tabular">{money(b.cost_paise)}</span></span>
											<span><span class="block text-xs text-slate">{t('platform.col.charged')}</span><span class="font-bold tabular">{money(b.credits_value_paise)}</span></span>
											<span
												><span class="block text-xs text-slate">{t('platform.col.margin')}</span><span class="font-bold tabular {tone(b.margin_paise)}"
													>{money(b.margin_paise)}</span
												></span
											>
										</span>
										<span class="hidden text-right font-bold tabular md:block">{money(b.cost_paise)}</span>
										<span class="hidden text-right tabular md:block">
											<span class="font-bold">{money(b.credits_value_paise)}</span>
											<span class="block text-xs text-slate">{t('platform.credits', { n: formatNumber(b.credits, 1) })}</span>
										</span>
										<span class="hidden text-right font-bold tabular md:block {tone(b.margin_paise)}">{money(b.margin_paise)}</span>
										<span class="hidden text-right text-sm text-slate tabular md:block">{pct(b.margin_pct)}</span>
									</summary>
									<div class="grid gap-5 border-t border-rule bg-wash/60 px-4 py-4 sm:px-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
										<div class="min-w-0">
											<h3 class="eyebrow mb-2">{t('platform.by_provider')}</h3>
											<ul class="flex flex-col gap-1 text-sm">
												{#each b.by_provider as p (p.provider)}
													<li class="flex justify-between gap-3">
														<span class="font-semibold">{p.provider}</span>
														<span class="tabular">{money(p.cost_paise)} <span class="text-slate">· {formatNumber(p.events)}</span></span>
													</li>
												{:else}
													<li class="text-slate">{t('platform.no_cost')}</li>
												{/each}
											</ul>
										</div>
										<div class="min-w-0">
											<h3 class="eyebrow mb-2">{t('platform.by_feature')}</h3>
											<div class="overflow-x-auto">
												<table class="w-full min-w-[26rem] text-sm">
													<thead>
														<tr class="text-left text-xs text-slate">
															<th class="py-1 pr-3 font-semibold">{t('platform.col.feature')}</th>
															<th class="py-1 pr-3 text-right font-semibold">{t('platform.col.cost')}</th>
															<th class="py-1 pr-3 text-right font-semibold">{t('platform.col.credits')}</th>
															<th class="py-1 pr-3 text-right font-semibold">{t('platform.col.charged')}</th>
															<th class="py-1 text-right font-semibold">{t('platform.col.margin')}</th>
														</tr>
													</thead>
													<tbody class="divide-y divide-rule">
														{#each b.by_feature as f (f.feature)}
															<tr>
																<td class="py-1.5 pr-3">
																	<span class="font-semibold">{label(f)}</span>
																	{#if !f.billable}<span class="ml-1 text-xs text-slate">{t('platform.in_plan')}</span>{/if}
																</td>
																<td class="py-1.5 pr-3 text-right tabular">{money(f.cost_paise)}</td>
																<td class="py-1.5 pr-3 text-right tabular">{formatNumber(f.credits, 1)}</td>
																<td class="py-1.5 pr-3 text-right tabular">{money(f.credits_value_paise)}</td>
																<td class="py-1.5 text-right font-semibold tabular {tone(f.margin_paise)}">{money(f.margin_paise)}</td>
															</tr>
														{/each}
													</tbody>
												</table>
											</div>
										</div>
									</div>
								</details>
							</li>
						{/each}
					</ul>
				</div>
			{/if}
		</section>
	</div>
{/if}
