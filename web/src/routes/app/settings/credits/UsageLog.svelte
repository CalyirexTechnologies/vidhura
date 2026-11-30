<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import {
		AUTO,
		call,
		isoDate,
		monthStart,
		problem,
		signedCredits,
		usageOption,
		usageParams,
		usageWhat,
		usageWho,
		type UsagePage,
		type UsageQuery,
		type UsageRow
	} from './credits.ts';

	// Every credit used or added, newest first: when, who, what, credits and what they are worth. This month by default;
	// filter by dates, person and what used them, page through, or download it all as a spreadsheet (CSV).
	let since = $state(monthStart());
	let until = $state(isoDate(new Date()));
	let person = $state('');
	let feature = $state('');
	let pageNo = $state(1);

	let data = $state<UsagePage | null>(null);
	let loading = $state(true);
	let error = $state('');
	let exporting = $state(false);
	let exportError = $state('');
	let seq = 0;

	const query = (): UsageQuery => ({ since, until, person, feature });
	const filtered = $derived(!!(person || feature || since !== monthStart() || until !== isoDate(new Date())));

	async function load(n: number, q: UsageQuery) {
		const mine = ++seq;
		loading = true;
		const res = await call(api.GET('/api/credits/usage/', { params: { query: { ...usageParams(q), page: n } } }));
		if (mine !== seq) return;
		loading = false;
		if (!res.data) {
			error = problem(res);
			return;
		}
		error = '';
		data = res.data;
		pageNo = res.data.page;
	}

	// Any filter change starts again from the newest.
	$effect(() => {
		const q = { since, until, person, feature };
		untrack(() => load(1, q));
	});

	function go(n: number) {
		load(n, query());
		document.getElementById('credits-usage')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}

	function reset() {
		since = monthStart();
		until = isoDate(new Date());
		person = feature = '';
	}

	async function exportCsv() {
		exporting = true;
		exportError = '';
		const res = await call(api.GET('/api/credits/usage/export/', { params: { query: usageParams(query()) }, parseAs: 'blob' }));
		exporting = false;
		if (!(res.data instanceof Blob)) {
			exportError = problem(res);
			return;
		}
		const url = URL.createObjectURL(res.data);
		const a = document.createElement('a');
		a.href = url;
		a.download = `credits-${since}-to-${until}.csv`;
		document.body.appendChild(a);
		a.click();
		a.remove();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}

	const when = (iso: string) =>
		new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }).format(new Date(iso));
	const added = (r: UsageRow) => Number(r.credits) > 0;
	const value = (r: UsageRow) => `≈ ${rupees(r.value_paise, { decimals: r.value_paise < 10_000 })}`;
	const detail = (r: UsageRow) => (r.kind !== 'consume' && r.kind !== 'purchase' ? r.note : '');
</script>

<section id="credits-usage" class="mb-8 scroll-mt-24 min-w-0 rounded-2xl bg-paper ring-1 ring-rule" aria-labelledby="credits-usage-title" aria-busy={loading}>
	<div class="flex flex-wrap items-start justify-between gap-x-4 gap-y-3 px-4 pt-5 sm:px-5">
		<div class="min-w-0">
			<h2 id="credits-usage-title" class="text-lg font-extrabold">{t('credits.usage.title')}</h2>
			<p class="mt-0.5 text-sm text-slate">{t('credits.usage.intro')}</p>
		</div>
		<Button variant="secondary" class="min-h-11" loading={exporting} disabled={!data?.count} onclick={exportCsv}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
				><path d="M10.75 2.75a.75.75 0 0 0-1.5 0v8.69L6.28 8.47a.75.75 0 0 0-1.06 1.06l4.25 4.25a.75.75 0 0 0 1.06 0l4.25-4.25a.75.75 0 1 0-1.06-1.06l-2.97 2.97V2.75Z" /><path d="M3.5 12.75a.75.75 0 0 0-1.5 0v2.5A2.75 2.75 0 0 0 4.75 18h10.5A2.75 2.75 0 0 0 18 15.25v-2.5a.75.75 0 0 0-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5Z" /></svg
			>
			{t('credits.usage.csv')}
		</Button>
	</div>

	{#if exportError}<div class="px-4 pt-3 sm:px-5"><Notice kind="danger">{exportError}</Notice></div>{/if}

	<div class="grid grid-cols-2 gap-x-2 gap-y-3 px-4 pt-4 sm:grid-cols-4 sm:px-5">
		<label class="flex min-w-0 flex-col gap-1 text-sm font-semibold text-ink-2">
			{t('credits.usage.from')}
			<input type="date" class="input min-h-11 w-full py-2" bind:value={since} max={until || undefined} required />
		</label>
		<label class="flex min-w-0 flex-col gap-1 text-sm font-semibold text-ink-2">
			{t('credits.usage.to')}
			<input type="date" class="input min-h-11 w-full py-2" bind:value={until} min={since || undefined} required />
		</label>
		<label class="flex min-w-0 flex-col gap-1 text-sm font-semibold text-ink-2">
			{t('credits.usage.who')}
			<select class="input min-h-11 w-full py-2" bind:value={person}>
				<option value="">{t('credits.usage.everyone')}</option>
				<option value={AUTO}>{t('credits.usage.auto')}</option>
				{#each data?.people ?? [] as p (p.key)}<option value={p.key}>{p.label}</option>{/each}
			</select>
		</label>
		<label class="flex min-w-0 flex-col gap-1 text-sm font-semibold text-ink-2">
			{t('credits.usage.what')}
			<select class="input min-h-11 w-full py-2" bind:value={feature}>
				<option value="">{t('credits.usage.everything')}</option>
				{#each data?.features ?? [] as f (f.key)}<option value={f.key}>{usageOption(f)}</option>{/each}
			</select>
		</label>
	</div>

	<div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 pt-3 pb-3 text-sm sm:px-5" aria-live="polite">
		{#if data}
			<p class="text-slate tabular">
				<span class="font-bold text-ink">{t('credits.usage.used', { n: formatNumber(data.totals.used, 1) })}</span>
				<span>· ≈ {rupees(data.totals.used_value_paise, { decimals: true })}</span>
				{#if Number(data.totals.added) > 0}<span>· {t('credits.usage.added', { n: formatNumber(data.totals.added, 1) })}</span>{/if}
			</p>
		{/if}
		{#if filtered}<button type="button" class="min-h-11 font-bold text-ink underline underline-offset-2" onclick={reset}>{t('credits.usage.reset')}</button>{/if}
	</div>

	{#if error && !data}
		<div class="px-4 pb-5 sm:px-5">
			<Notice kind="danger">
				{error}
				<button type="button" class="ml-1 min-h-11 font-bold underline underline-offset-2" onclick={() => load(pageNo, query())}>{t('common.retry')}</button>
			</Notice>
		</div>
	{:else if !data}
		<div class="flex flex-col gap-2 px-4 pb-5 sm:px-5" aria-label={t('common.loading')}>
			{#each [0, 1, 2, 3] as i (i)}<div class="h-12 animate-pulse rounded-xl bg-surface"></div>{/each}
		</div>
	{:else if !data.results.length}
		<p class="border-t border-rule px-4 py-6 text-center text-slate sm:px-5">{filtered ? t('credits.usage.none_filtered') : t('credits.usage.none')}</p>
	{:else}
		<div
			class="hidden grid-cols-[8.5rem_minmax(0,1fr)_minmax(0,11rem)_6rem_6.5rem] gap-x-4 border-y border-rule bg-wash px-5 py-2 text-xs font-bold tracking-wide text-slate uppercase sm:grid"
			aria-hidden="true"
		>
			<span>{t('credits.usage.col.when')}</span>
			<span>{t('credits.usage.col.what')}</span>
			<span>{t('credits.usage.col.who')}</span>
			<span class="text-right">{t('credits.usage.col.credits')}</span>
			<span class="text-right">{t('credits.usage.col.value')}</span>
		</div>
		<ul class="divide-y divide-rule border-t border-rule transition-opacity sm:border-t-0 {loading ? 'opacity-60' : ''}">
			{#each data.results as r (r.id)}
				<li class="px-4 py-3 sm:px-5">
					<!-- Phone: what and credits on top, who and when under them. -->
					<div class="flex items-start justify-between gap-3 sm:hidden">
						<div class="min-w-0">
							<p class="font-semibold [overflow-wrap:anywhere]">
								{usageWhat(r)}
								{#if r.simulated}<span class="ml-1 rounded-full bg-surface px-1.5 py-0.5 text-xs font-bold text-slate">{t('credits.usage.test')}</span>{/if}
							</p>
							<p class="text-sm text-slate">
								{usageWho(r)} · <time datetime={r.at}>{when(r.at)}</time>
							</p>
							{#if detail(r)}<p class="text-sm text-slate">{detail(r)}</p>{/if}
						</div>
						<div class="shrink-0 text-right tabular">
							<p class="font-bold {added(r) ? 'text-success' : ''}">{signedCredits(r.credits)}</p>
							<p class="text-sm text-slate">{value(r)}</p>
						</div>
					</div>
					<!-- Wider screens: one row, in columns. -->
					<div class="hidden grid-cols-[8.5rem_minmax(0,1fr)_minmax(0,11rem)_6rem_6.5rem] items-baseline gap-x-4 sm:grid">
						<time class="text-sm text-slate tabular" datetime={r.at}>{when(r.at)}</time>
						<span class="min-w-0">
							<span class="font-semibold">{usageWhat(r)}</span>
							{#if r.simulated}<span class="ml-1 rounded-full bg-surface px-1.5 py-0.5 text-xs font-bold text-slate">{t('credits.usage.test')}</span>{/if}
							{#if detail(r)}<span class="text-sm text-slate"> · {detail(r)}</span>{/if}
						</span>
						<span class="min-w-0 truncate text-sm {r.who ? 'text-ink-2' : 'text-slate'}" title={usageWho(r)}>{usageWho(r)}</span>
						<span class="text-right font-bold tabular {added(r) ? 'text-success' : ''}">{signedCredits(r.credits)}</span>
						<span class="text-right text-sm text-slate tabular">{value(r)}</span>
					</div>
				</li>
			{/each}
		</ul>
		{#if data.pages > 1}
			<nav class="flex items-center justify-between gap-3 border-t border-rule px-4 py-3 sm:px-5" aria-label={t('credits.usage.pages')}>
				<Button variant="secondary" class="min-h-11" disabled={pageNo <= 1 || loading} onclick={() => go(pageNo - 1)}>{t('credits.usage.newer')}</Button>
				<span class="text-sm text-slate tabular">{t('credits.usage.page', { n: formatNumber(pageNo), of: formatNumber(data.pages) })}</span>
				<Button variant="secondary" class="min-h-11" disabled={pageNo >= data.pages || loading} onclick={() => go(pageNo + 1)}>{t('credits.usage.older')}</Button>
			</nav>
		{/if}
	{/if}
</section>
