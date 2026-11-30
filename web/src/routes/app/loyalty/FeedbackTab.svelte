<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, percent } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Stars from '#lib/ui/Stars.svelte';
	import LoadError from './LoadError.svelte';
	import { call, dateOf, problem, type Feedback, type FeedbackSummary } from './loyalty.ts';

	// What customers said through the "Rate your visit" link on every bill. Happy customers (4–5★) are invited
	// to post on Google; unhappy ones come only to the owner, so it can be put right first.
	const DAYS = [7, 30, 90];
	const STARS = [5, 4, 3, 2, 1];

	let days = $state(30);
	let view = $state<FeedbackSummary | null>(null);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let error = $state('');
	let seq = 0;

	const canResolve = $derived(app.can('customers.records.manage'));

	async function load(d: number) {
		const mine = ++seq;
		const res = await call(api.GET('/api/feedback/summary/', { params: { query: { days: d } } }));
		if (mine !== seq) return;
		if (res.data) {
			view = res.data as unknown as FeedbackSummary;
			status = 'ready';
			error = '';
		} else {
			error = problem(res);
			status = 'error';
		}
	}

	$effect(() => {
		const d = days;
		untrack(() => {
			status = 'loading';
			load(d);
		});
	});

	const count = (s: number) => view?.by_stars[String(s)] ?? 0;
	const most = $derived(Math.max(1, ...STARS.map(count)));

	const summary = $derived.by(() => {
		if (!view) return [] as string[];
		const v = view;
		if (!v.responses) return [t('fb.ai.none')];
		const out = [
			t(v.responses === 1 ? 'fb.ai.rated_one' : 'fb.ai.rated', {
				n: formatNumber(v.responses),
				avg: formatNumber(v.average ?? 0, 1),
				pct: percent(v.happy_pct ?? 0)
			})
		];
		if (v.sent_to_google) out.push(v.sent_to_google === 1 ? t('fb.ai.google_one') : t('fb.ai.google', { n: formatNumber(v.sent_to_google) }));
		const fix = v.to_fix.length;
		out.push(fix ? (fix === 1 ? t('fb.ai.fix_one') : t('fb.ai.fix', { n: formatNumber(fix) })) : t('fb.ai.fix_none'));
		return out;
	});

	// ---- one star level's answers ----
	let rating = $state<number | null>(null);
	let list = $state<Feedback[]>([]);
	let listLoading = $state(false);
	let listError = $state('');

	async function loadList(r: number) {
		listLoading = true;
		const res = await call(api.GET('/api/feedback/', { params: { query: { rating: r } } }));
		if (rating !== r) return;
		listLoading = false;
		if (res.data) {
			list = res.data;
			listError = '';
		} else listError = problem(res);
	}

	function pick(r: number) {
		rating = rating === r ? null : r;
		list = [];
		if (rating !== null) loadList(rating);
	}

	// ---- putting things right ----
	let notes = $state<Record<string, string>>({});
	let resolving = $state('');
	let resolveError = $state<Record<string, string>>({});
	let resolvedNote = $state('');

	async function resolve(id: string) {
		resolving = id;
		resolveError = { ...resolveError, [id]: '' };
		const res = await call(api.PATCH('/api/feedback/{id}/', { params: { path: { id } }, body: { status: 'resolved', reply: (notes[id] ?? '').trim() } }));
		resolving = '';
		if (res.data) {
			if (view) view = { ...view, to_fix: view.to_fix.filter((f) => f.id !== id) };
			list = list.map((f) => (f.id === id ? res.data! : f));
			resolvedNote = t('fb.fix.done');
		} else resolveError = { ...resolveError, [id]: problem(res) };
	}

	const statusTone: Record<string, string> = {
		new: 'bg-info-100 text-info',
		seen: 'bg-surface text-slate',
		resolved: 'bg-success-100 text-success'
	};
</script>

{#if status === 'error' && !view}
	<LoadError message={error} onretry={() => ((status = 'loading'), load(days))} />
{:else}
	<section class="mb-4 overflow-hidden rounded-2xl bg-accent p-5 text-on-dark sm:p-7" aria-labelledby="fb-ai" aria-busy={status === 'loading'}>
		<h2 id="fb-ai" class="eyebrow mb-3 !text-on-dark-2">{t('fb.ai.eyebrow')}</h2>
		{#if !view}
			<p class="flex items-center gap-2 text-lg font-semibold text-on-dark-2" role="status">
				<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
				{t('fb.ai.loading')}
			</p>
		{:else}
			<p class="max-w-2xl text-lg leading-snug font-extrabold sm:text-xl">
				{#each summary as sentence, i (i)}<span class={i === 0 ? '' : 'font-bold text-on-dark-2'}>{sentence}</span>{' '}{/each}
			</p>
		{/if}
	</section>
	<p class="mb-5 flex items-start gap-2 text-sm text-ink-2">
		<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm.75 11.5a.75.75 0 0 1-1.5 0v-4a.75.75 0 0 1 1.5 0v4ZM10 7.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg>
		{t('fb.flow')}
	</p>

	{#if error}<div class="mb-4"><LoadError message={error} onretry={() => load(days)} /></div>{/if}

	<div class="mb-4 flex flex-wrap items-center gap-2" role="group" aria-label={t('loy.days.label')}>
		<span class="text-sm font-semibold text-ink-2">{t('loy.days.label')}</span>
		{#each DAYS as d (d)}
			<button
				type="button"
				aria-pressed={days === d}
				onclick={() => (days = d)}
				class="min-h-10 rounded-full px-3.5 text-sm font-bold ring-1 transition {days === d ? 'bg-ink text-paper ring-ink' : 'bg-paper text-ink-2 ring-rule hover:ring-rule-2'}"
			>{t('loy.days.n', { n: formatNumber(d) })}</button>
		{/each}
	</div>

	{#if view}
		<div class="grid gap-4 transition-opacity lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] {status === 'loading' ? 'opacity-60' : ''}">
			<div class="flex min-w-0 flex-col gap-4">
				<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="fb-stars">
					<h2 id="fb-stars" class="text-lg font-extrabold">{t('fb.stars.title')}</h2>
					<p class="mb-3 text-sm text-slate">{t('fb.stars.hint')}</p>
					<ul class="flex flex-col gap-1">
						{#each STARS as s (s)}
							{@const n = count(s)}
							<li>
								<button
									type="button"
									aria-pressed={rating === s}
									onclick={() => pick(s)}
									class="flex min-h-11 w-full items-center gap-3 rounded-lg px-2 text-left transition hover:bg-wash {rating === s ? 'bg-wash ring-1 ring-ink' : ''}"
								>
									<span class="w-8 shrink-0 text-sm font-bold tabular" aria-hidden="true">{s}★</span>
									<span class="h-3 min-w-0 flex-1 overflow-hidden rounded-full bg-surface" aria-hidden="true">
										<span class="block h-full rounded-full {s >= 4 ? 'bg-success' : s === 3 ? 'bg-warning' : 'bg-danger'}" style="width: {(n * 100) / most}%"></span>
									</span>
									<span class="w-10 shrink-0 text-right text-sm font-bold tabular" aria-hidden="true">{formatNumber(n)}</span>
									<span class="sr-only">{t(s === 1 ? 'fb.stars.row_one' : 'fb.stars.row', { stars: s, n: formatNumber(n) })}</span>
								</button>
							</li>
						{/each}
					</ul>
					<details class="mt-3 text-sm">
						<summary class="inline-flex min-h-10 cursor-pointer items-center font-bold text-accent-txt">{t('fb.stars.as_table')}</summary>
						<table class="mt-2 w-full text-left tabular">
							<thead><tr class="text-xs text-slate"><th class="py-1 font-semibold">{t('fb.stars.col_stars')}</th><th class="py-1 text-right font-semibold">{t('fb.stars.col_count')}</th><th class="py-1 text-right font-semibold">{t('fb.stars.col_share')}</th></tr></thead>
							<tbody class="divide-y divide-rule">
								{#each STARS as s (s)}
									<tr><td class="py-1.5">{s}★</td><td class="py-1.5 text-right">{formatNumber(count(s))}</td><td class="py-1.5 text-right">{view.responses ? percent((count(s) * 100) / view.responses) : '—'}</td></tr>
								{/each}
							</tbody>
						</table>
					</details>
				</section>

				<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="fb-recent">
					<h2 id="fb-recent" class="mb-2 text-lg font-extrabold">{t('fb.recent.title')}</h2>
					{#if !view.recent_comments.length}
						<p class="text-sm text-slate">{t('fb.recent.none')}</p>
					{:else}
						<ul class="flex flex-col divide-y divide-rule">
							{#each view.recent_comments as c, i (i)}
								<li class="py-3">
									<div class="flex items-center justify-between gap-3"><Stars rating={c.rating} /><span class="text-xs text-slate">{dateOf(c.at)}</span></div>
									<p class="mt-1 text-sm">{c.comment}</p>
								</li>
							{/each}
						</ul>
					{/if}
				</section>
			</div>

			<div class="flex min-w-0 flex-col gap-4">
				{#if rating !== null}
					<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="fb-list">
						<div class="mb-2 flex items-center justify-between gap-3">
							<h2 id="fb-list" class="text-lg font-extrabold">{t('fb.list.title', { stars: rating })}</h2>
							<Button variant="ghost" onclick={() => pick(rating ?? 0)}>{t('common.close')}</Button>
						</div>
						{#if listError}<Notice kind="danger">{listError}</Notice>{/if}
						{#if listLoading}
							<p class="text-sm text-slate" role="status">{t('common.loading')}</p>
						{:else if !list.length}
							<p class="text-sm text-slate">{t('fb.list.none')}</p>
						{:else}
							<ul class="flex flex-col divide-y divide-rule">
								{#each list as f (f.id)}
									<li class="py-3 text-sm">
										<div class="flex flex-wrap items-center justify-between gap-2">
											<span class="font-semibold">{[f.customer_name || t('fb.someone'), f.bill_number ? t('fb.bill', { n: f.bill_number }) : ''].filter(Boolean).join(' · ')}</span>
											<span class="flex items-center gap-2">
												{#if f.went_to_google}<span class="rounded-full bg-info-100 px-2 py-0.5 text-xs font-bold text-info">{t('fb.went_google')}</span>{/if}
												<span class="rounded-full px-2 py-0.5 text-xs font-bold {statusTone[f.status ?? 'new']}">{t(`fb.status.${f.status ?? 'new'}`)}</span>
											</span>
										</div>
										<p class="mt-1">{f.comment || t('fb.no_comment')}</p>
										{#if f.reply}<p class="mt-1 text-slate">{t('fb.fix.what_done', { note: f.reply })}</p>{/if}
										<p class="mt-1 text-xs text-slate">{dateOf(f.created_at)}</p>
									</li>
								{/each}
							</ul>
						{/if}
					</section>
				{/if}

				<section aria-labelledby="fb-fix">
					<h2 id="fb-fix" class="mb-1 text-lg font-extrabold">{t('fb.fix.title')}</h2>
					<p class="mb-3 text-sm text-slate">{t('fb.fix.intro')}</p>
					{#if resolvedNote}<div class="mb-3"><Notice kind="success">{resolvedNote}</Notice></div>{/if}
					{#if !view.to_fix.length}
						<p class="rounded-2xl bg-paper p-5 text-sm text-slate ring-1 ring-rule">{t('fb.fix.none')}</p>
					{:else}
						<ul class="flex flex-col gap-3">
							{#each view.to_fix as f (f.id)}
								<li class="rounded-2xl bg-paper p-4 ring-1 {f.rating <= 2 ? 'ring-danger/40' : 'ring-rule'}">
									<div class="flex flex-wrap items-center justify-between gap-2">
										<Stars rating={f.rating} />
										<span class="text-xs text-slate">{[f.customer || t('fb.someone'), f.bill ? t('fb.bill', { n: f.bill }) : '', dateOf(f.at)].filter(Boolean).join(' · ')}</span>
									</div>
									<p class="mt-2 text-sm">{f.comment || t('fb.no_comment')}</p>
									{#if canResolve}
										<div class="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
											<div class="flex min-w-0 flex-1 flex-col gap-1.5">
												<label for="fb-note-{f.id}" class="text-xs font-semibold text-ink-2">{t('fb.fix.note')}</label>
												<input id="fb-note-{f.id}" class="input py-2 text-sm" maxlength="1000" placeholder={t('fb.fix.note_hint')} bind:value={notes[f.id]} />
											</div>
											<Button variant="secondary" loading={resolving === f.id} disabled={!!resolving} onclick={() => resolve(f.id)}>{t('fb.fix.resolve')}</Button>
										</div>
										{#if resolveError[f.id]}<p class="mt-2 text-sm text-danger" role="alert">{resolveError[f.id]}</p>{/if}
									{/if}
								</li>
							{/each}
						</ul>
					{/if}
				</section>
			</div>
		</div>
	{/if}
{/if}
