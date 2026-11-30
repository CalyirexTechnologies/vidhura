<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { page } from '$app/state';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import {
		actorName,
		call,
		creditAmount,
		creditPerson,
		CREDITS_MODULE,
		dayHeading,
		dayOf,
		daysAgo,
		isoDate,
		moduleName,
		problem,
		riskLabel,
		timeOf,
		toParams,
		type CreditDay,
		type Entry,
		type Filters,
		type Query,
		type Watch
	} from './audit.ts';
	import EntrySheet from './EntrySheet.svelte';
	import Watchdog from './Watchdog.svelte';

	// The audit log as a watchdog: the week's risky actions and anything unusual today on top, then every entry by day
	// with filters, an entry's before → after, and the accountant's CSV. Nothing here can be edited or deleted.
	const canSee = $derived(app.can('audit.log.view'));

	// A link such as ?risky=1&person=<id> opens the log already filtered.
	const linked = page.url.searchParams;
	let risky = $state(linked.get('risky') === '1');
	let moduleKey = $state(linked.get('module') ?? '');
	let person = $state(linked.get('person') ?? '');
	let since = $state(linked.get('since') ?? '');
	let until = $state(linked.get('until') ?? '');
	let search = $state(linked.get('q') ?? '');
	let q = $state(linked.get('q') ?? '');
	let moreFilters = $state(!!(linked.get('module') || linked.get('person') || linked.get('since') || linked.get('until')));

	let entries = $state<Entry[]>([]);
	let count = $state(0);
	let pageNo = $state(1);
	let more = $state(false);
	let loading = $state(true);
	let error = $state('');
	let seq = 0;

	let filters = $state<Filters>({ people: [], modules: [] });
	let watch = $state<Watch | null>(null);
	let watchFailed = $state(false);

	let selected = $state<Entry | null>(null);
	let sheetOpen = $state(false);
	let exporting = $state(false);
	let exportError = $state('');
	let sentinel = $state<HTMLElement>();

	const current = (): Query => ({ risky, module: moduleKey, person, since, until, q });
	const active = $derived([moduleKey, person, since, until, q.trim()].filter(Boolean).length);

	async function load(n: number, f: Query) {
		const mine = ++seq;
		loading = true;
		const res = await call(api.GET('/api/audit/', { params: { query: { page: n, ...toParams(f) } } }));
		if (mine !== seq) return;
		loading = false;
		if (!res.data) {
			error = problem(res);
			return;
		}
		error = '';
		entries = n === 1 ? res.data.results : [...entries, ...res.data.results];
		count = res.data.count;
		more = !!res.data.next;
		pageNo = n;
	}

	function loadMore() {
		if (more && !loading && !error) load(pageNo + 1, current());
	}

	async function loadWatch() {
		watchFailed = false;
		const res = await call(api.GET('/api/audit/summary/', { params: { query: { days: 7 } } }));
		if (res.data) watch = res.data as unknown as Watch;
		else watchFailed = true;
	}

	onMount(async () => {
		loadWatch();
		const res = await call(api.GET('/api/audit/filters/'));
		if (res.data) filters = res.data;
	});

	// Typing waits a moment before searching.
	$effect(() => {
		const text = search;
		const id = setTimeout(() => (q = text), 350);
		return () => clearTimeout(id);
	});

	// Any filter change starts the list again from the newest entry.
	$effect(() => {
		const f = { risky, module: moduleKey, person, since, until, q };
		if (!canSee) return;
		untrack(() => load(1, f));
	});

	// The Credits view: each day's total per person, shown under that day's heading.
	let creditDays = $state<CreditDay[]>([]);
	let creditSeq = 0;
	$effect(() => {
		const on = moduleKey === CREDITS_MODULE && canSee;
		const f = { since, until, person };
		const mine = ++creditSeq;
		if (!on) {
			creditDays = [];
			return;
		}
		untrack(async () => {
			const query = { since: f.since || daysAgo(30), ...(f.until ? { until: f.until } : {}), ...(f.person ? { person: f.person } : {}) };
			const res = await call(api.GET('/api/audit/credits/', { params: { query } }));
			if (mine === creditSeq) creditDays = (res.data as CreditDay[] | undefined) ?? [];
		});
	});
	const creditsOn = (day: string) => creditDays.filter((c) => c.day === day);

	// "Load more" by itself when the end of the list scrolls into view (re-armed after every page).
	$effect(() => {
		const el = sentinel;
		void entries.length;
		if (!el || typeof IntersectionObserver === 'undefined') return;
		const io = new IntersectionObserver((seen) => seen[0]?.isIntersecting && loadMore(), { rootMargin: '480px 0px' });
		io.observe(el);
		return () => io.disconnect();
	});

	const days = $derived.by(() => {
		const out: { day: string; items: Entry[] }[] = [];
		for (const e of entries) {
			const day = dayOf(e.created_at);
			const last = out.at(-1);
			if (last?.day === day) last.items.push(e);
			else out.push({ day, items: [e] });
		}
		return out;
	});

	/** From the watchdog: show just those entries, and bring the list into view. */
	function pick(f: Partial<Query>) {
		if (f.risky !== undefined) risky = f.risky;
		if (f.module !== undefined) moduleKey = f.module;
		if (f.person !== undefined) person = f.person;
		if (f.since !== undefined) since = f.since;
		if (f.until !== undefined) until = f.until;
		if (f.q !== undefined) search = q = f.q;
		if (moduleKey || person || since || until) moreFilters = true;
		document.getElementById('audit-list')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}

	function clearFilters() {
		moduleKey = person = since = until = '';
		search = q = '';
	}

	function openEntry(e: Entry) {
		selected = e;
		sheetOpen = true;
	}

	async function exportCsv() {
		exporting = true;
		exportError = '';
		const res = await call(api.GET('/api/audit/export/', { params: { query: toParams(current()) }, parseAs: 'blob' }));
		exporting = false;
		if (!(res.data instanceof Blob)) {
			exportError = problem(res);
			return;
		}
		const url = URL.createObjectURL(res.data);
		const a = document.createElement('a');
		a.href = url;
		a.download = `audit-${isoDate(new Date())}.csv`;
		document.body.appendChild(a);
		a.click();
		a.remove();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}

	const chip = (on: boolean) =>
		`inline-flex min-h-11 items-center gap-1.5 rounded-full px-4 text-sm font-bold ring-1 transition ${on ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}`;
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('audit.title')} intro={t('audit.intro2')}>
	{#snippet actions()}
		{#if canSee}
			<Button variant="secondary" class="min-h-11" loading={exporting} onclick={exportCsv}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
					><path d="M10.75 2.75a.75.75 0 0 0-1.5 0v8.69L6.28 8.47a.75.75 0 0 0-1.06 1.06l4.25 4.25a.75.75 0 0 0 1.06 0l4.25-4.25a.75.75 0 1 0-1.06-1.06l-2.97 2.97V2.75Z" /><path d="M3.5 12.75a.75.75 0 0 0-1.5 0v2.5A2.75 2.75 0 0 0 4.75 18h10.5A2.75 2.75 0 0 0 18 15.25v-2.5a.75.75 0 0 0-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5Z" /></svg
				>
				{t('audit.export')}
			</Button>
		{/if}
	{/snippet}
</PageHeader>

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !canSee}
	<Notice kind="warning">{t('audit.no_access')}</Notice>
{:else}
	<div class="pb-20 sm:pb-0">
		{#if exportError}<div class="mb-4"><Notice kind="danger">{exportError}</Notice></div>{/if}

		<Watchdog {watch} failed={watchFailed} people={filters.people} onpick={pick} />

		<div id="audit-list" class="mb-4 flex scroll-mt-24 flex-col gap-3">
			<div class="flex flex-wrap items-center gap-2">
				<div class="flex gap-1.5" role="group" aria-label={t('audit.filter.risky')}>
					<button type="button" class={chip(!risky)} aria-pressed={!risky} onclick={() => (risky = false)}>{t('audit.filter.all')}</button>
					<button type="button" class={chip(risky)} aria-pressed={risky} onclick={() => (risky = true)}>
						<svg viewBox="0 0 20 20" class="size-4 {risky ? '' : 'text-warning'}" fill="currentColor" aria-hidden="true"
							><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
						>
						{t('audit.filter.risky')}
					</button>
				</div>
				<label class="relative order-last min-w-0 basis-full sm:order-none sm:basis-auto sm:flex-1">
					<span class="sr-only">{t('audit.filter.search')}</span>
					<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate" fill="currentColor" aria-hidden="true"
						><path fill-rule="evenodd" d="M9 3.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11ZM2 9a7 7 0 1 1 12.45 4.39l3.08 3.08a.75.75 0 1 1-1.06 1.06l-3.08-3.08A7 7 0 0 1 2 9Z" clip-rule="evenodd" /></svg
					>
					<input type="search" class="input min-h-11 w-full pl-9" placeholder={t('audit.filter.search_ph')} bind:value={search} />
				</label>
				<button
					type="button"
					class="ml-auto inline-flex min-h-11 items-center gap-1.5 rounded-full px-4 text-sm font-bold ring-1 ring-rule-2 hover:bg-surface sm:hidden"
					aria-expanded={moreFilters}
					aria-controls="audit-more-filters"
					onclick={() => (moreFilters = !moreFilters)}
				>
					<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
						><path d="M2.75 5.5a.75.75 0 0 0 0 1.5h14.5a.75.75 0 0 0 0-1.5H2.75ZM5 10a.75.75 0 0 1 .75-.75h8.5a.75.75 0 0 1 0 1.5h-8.5A.75.75 0 0 1 5 10Zm3 3.75a.75.75 0 0 1 .75-.75h2.5a.75.75 0 0 1 0 1.5h-2.5a.75.75 0 0 1-.75-.75Z" /></svg
					>
					{t('audit.filter.more')}
					{#if active - (q.trim() ? 1 : 0) > 0}<span class="rounded-full bg-ink px-1.5 text-xs leading-5 text-paper tabular">{active - (q.trim() ? 1 : 0)}</span>{/if}
				</button>
			</div>

			<div id="audit-more-filters" class="{moreFilters ? 'grid' : 'hidden'} grid-cols-2 gap-x-2 gap-y-3 sm:grid sm:grid-cols-4">
				<label class="flex min-w-0 flex-col gap-1 text-sm font-semibold text-ink-2">
					{t('audit.filter.module')}
					<select class="input min-h-11 w-full py-2" bind:value={moduleKey}>
						<option value="">{t('audit.filter.all_modules')}</option>
						{#each filters.modules as m (m.key)}<option value={m.key}>{moduleName(m.key, app.template, m.label)}</option>{/each}
					</select>
				</label>
				<label class="flex min-w-0 flex-col gap-1 text-sm font-semibold text-ink-2">
					{t('audit.filter.person')}
					<select class="input min-h-11 w-full py-2" bind:value={person}>
						<option value="">{t('audit.filter.everyone')}</option>
						{#each filters.people as p (p.membership_id)}<option value={p.membership_id}>{p.name}</option>{/each}
					</select>
				</label>
				<label class="flex min-w-0 flex-col gap-1 text-sm font-semibold text-ink-2">
					{t('audit.filter.since')}
					<input type="date" class="input min-h-11 w-full py-2" bind:value={since} max={until || undefined} />
				</label>
				<label class="flex min-w-0 flex-col gap-1 text-sm font-semibold text-ink-2">
					{t('audit.filter.until')}
					<input type="date" class="input min-h-11 w-full py-2" bind:value={until} min={since || undefined} />
				</label>
			</div>

			<div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm text-slate">
				<p class="flex items-center gap-3" aria-live="polite">
					{#if !loading || entries.length}<span class="tabular">{t('audit.count', { shown: formatNumber(entries.length), count: formatNumber(count) })}</span>{/if}
					{#if active}
						<button type="button" class="min-h-11 font-bold text-ink underline underline-offset-2" onclick={clearFilters}>{t('audit.filter.clear')}</button>
					{/if}
				</p>
				<p class="flex items-center gap-1.5">
					<svg viewBox="0 0 20 20" class="size-3.5 shrink-0" fill="currentColor" aria-hidden="true"
						><path fill-rule="evenodd" d="M10 1a4.5 4.5 0 0 0-4.5 4.5V9H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6a2 2 0 0 0-2-2h-.5V5.5A4.5 4.5 0 0 0 10 1Zm3 8V5.5a3 3 0 1 0-6 0V9h6Z" clip-rule="evenodd" /></svg
					>
					{t('audit.locked')}
				</p>
			</div>
		</div>

		{#if error && !entries.length}
			<Notice kind="danger">
				{error}
				<button type="button" class="ml-1 min-h-11 font-bold underline underline-offset-2" onclick={() => load(1, current())}>{t('common.retry')}</button>
			</Notice>
		{:else if loading && !entries.length}
			<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
				{#each [0, 1, 2, 3] as i (i)}<div class="h-16 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
			</div>
		{:else if !entries.length}
			<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
				<p class="text-slate">{active || risky ? t('audit.empty_filter') : t('audit.empty')}</p>
				{#if active || risky}<Button variant="secondary" onclick={() => (clearFilters(), (risky = false))}>{t('audit.filter.clear')}</Button>{/if}
			</div>
		{:else}
			<div class="flex flex-col gap-5 transition-opacity {loading && pageNo === 1 ? 'opacity-60' : ''}">
				{#each days as g (g.day)}
					{@const dayCredits = creditsOn(g.day)}
					<section aria-label={dayHeading(g.day)}>
						<h2 class="eyebrow mb-1.5 px-1">{dayHeading(g.day)}</h2>
						{#if dayCredits.length}
							<p class="mb-2 flex flex-wrap gap-x-3 gap-y-1 px-1 text-sm text-ink-2">
								<span class="text-slate">{t('audit.credits.day_total')}</span>
								{#each dayCredits as c (c.membership_id || 'auto')}
									<span><span class="font-semibold">{creditPerson(c)}</span> <span class="text-slate tabular">{creditAmount(c)}</span></span>
								{/each}
							</p>
						{/if}
						<ol class="divide-y divide-rule overflow-hidden rounded-2xl bg-paper ring-1 ring-rule">
							{#each g.items as e (e.id)}
								<li>
									<button
										type="button"
										class="grid min-h-11 w-full grid-cols-[3.75rem_minmax(0,1fr)_auto] items-start gap-x-3 px-4 py-3 text-left transition hover:bg-wash sm:grid-cols-[4.5rem_minmax(0,1fr)_auto] sm:px-5 {e.risk ? 'bg-warning-100/40' : ''}"
										onclick={() => openEntry(e)}
									>
										<time class="pt-0.5 text-sm text-slate tabular" datetime={e.created_at}>{timeOf(e.created_at)}</time>
										<span class="min-w-0">
											<span class="flex flex-wrap items-center gap-x-2 gap-y-1">
												<span class="font-bold">{actorName(e.actor_label)}</span>
												<span class="rounded-full bg-surface px-2 py-0.5 text-xs font-bold text-ink-2">{moduleName(e.module, app.template)}</span>
												{#if e.risk}
													<span class="inline-flex items-center gap-1 rounded-full bg-warning-100 px-2 py-0.5 text-xs font-bold text-warning ring-1 ring-warning/20">
														<svg viewBox="0 0 20 20" class="size-3" fill="currentColor" aria-hidden="true"
															><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
														>
														{riskLabel(e)}
													</span>
												{/if}
											</span>
											<span class="mt-0.5 block text-ink-2 [overflow-wrap:anywhere]">{e.summary}</span>
										</span>
										<svg viewBox="0 0 20 20" class="mt-1 size-4 text-slate" fill="currentColor" aria-hidden="true"
											><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
										>
									</button>
								</li>
							{/each}
						</ol>
					</section>
				{/each}
			</div>

			<div bind:this={sentinel} class="mt-5 flex flex-col items-center gap-2 text-sm text-slate">
				{#if error}
					<Notice kind="danger">
						{error}
						<button type="button" class="ml-1 min-h-11 font-bold underline underline-offset-2" onclick={() => load(pageNo + 1, current())}>{t('common.retry')}</button>
					</Notice>
				{:else if more}
					<Button variant="secondary" class="min-h-11" {loading} onclick={loadMore}>{loading ? t('audit.loading_more') : t('audit.more')}</Button>
				{:else}
					<p>{t('audit.end')}</p>
				{/if}
			</div>
		{/if}
	</div>
{/if}

<EntrySheet bind:open={sheetOpen} entry={selected} />
