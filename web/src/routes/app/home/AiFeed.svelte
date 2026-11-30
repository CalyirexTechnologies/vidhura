<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import MarkWatermark from '#lib/ui/MarkWatermark.svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { formatNumber } from '#lib/format.ts';
	import { has, i18n, t, type Lang } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { firstSentences, plain } from '../ai/shared.ts';
	import type { FeedItem, Severity } from './types.ts';

	// The AI Manager speaks in brand red: when something is red, the AI is talking (spec §17.3).
	// Its brief leads; under it, everything that needs this person now, most urgent first.
	let { location }: { location: string } = $props();

	const SHOWN = 5;

	let brief = $state<string | null>(null);
	let briefState = $state<'loading' | 'ready' | 'error'>('loading');
	let ideas = $state<number | null>(null);
	let credits = $state<string | null>(null);

	let items = $state<FeedItem[]>([]);
	let feedState = $state<'loading' | 'ready' | 'error'>('loading');
	let showAll = $state(false);
	let busy = $state<string | null>(null);
	let errors = $state<Record<string, string>>({});
	let done = $state('');
	let confirmItem = $state<FeedItem | null>(null);
	let confirmOpen = $state(false);
	let seq = 0;

	const canChat = $derived(app.can('ai.chat.use'));
	const canIdeas = $derived(app.can('ai.proposals.view'));
	const canApprove = $derived(app.can('ai.proposals.approve'));
	const shown = $derived(showAll ? items : items.slice(0, SHOWN));

	/** What the red band says when there is no brief: a count of what needs you. */
	const headline = $derived(
		feedState === 'loading'
			? t('home.feed.loading')
			: feedState === 'error'
				? t('home.feed.lead')
				: items.length === 0
					? t('home.feed.clear')
					: items.length === 1
						? t('home.feed.count_one')
						: t('home.feed.count', { count: formatNumber(items.length) })
	);

	// Each row keeps its key across reloads; two rows of the same kind are told apart by their title.
	const keyOf = (item: FeedItem) => item.action?.id ?? `${item.kind}:${item.title}`;
	// The server can send the same card twice (e.g. two outlets' drawers with one title): show it once, so the list's
	// keys stay unique and the feed never crashes.
	const unique = (list: FeedItem[]) => {
		const seen = new Set<string>();
		return list.filter((item) => !seen.has(keyOf(item)) && !!seen.add(keyOf(item)));
	};
	const isWinBack = (item: FeedItem) => item.title.trim().toLowerCase().startsWith('win back');
	const goLabel = (item: FeedItem) => (has(`home.feed.go.${item.kind}`) ? t(`home.feed.go.${item.kind}`) : t('home.feed.go'));

	// Severity is never colour alone: each row also has an icon and a word (Urgent / Needs a look / When you have time).
	// The AI's own ideas wear brand red.
	const tone: Record<Severity | 'idea', { bar: string; text: string; ring: string }> = {
		high: { bar: 'bg-danger-100/45', text: 'text-danger', ring: 'ring-danger/15' },
		medium: { bar: 'bg-warning-100/50', text: 'text-warning', ring: 'ring-warning/15' },
		low: { bar: 'bg-paper', text: 'text-slate', ring: 'ring-rule' },
		idea: { bar: 'bg-accent-100/60', text: 'text-accent-txt', ring: 'ring-accent-200' }
	};
	const look = (item: FeedItem) => tone[item.kind === 'proposal' ? 'idea' : item.severity];

	async function loadFeed(loc: string, quiet = false) {
		const mine = ++seq;
		if (!quiet) feedState = 'loading';
		try {
			const { data } = await api.GET('/api/home/feed/', { params: { query: loc ? { location: loc } : {} } });
			if (mine !== seq) return;
			if (data) {
				items = unique(data as FeedItem[]);
				feedState = 'ready';
			} else if (!quiet) feedState = 'error';
		} catch {
			if (mine === seq && !quiet) feedState = 'error';
		}
	}

	async function loadBrief(lang: Lang) {
		briefState = 'loading';
		try {
			const { data } = await api.GET('/api/ai/brief/', { params: { query: { language: lang } } });
			if (lang !== i18n.lang) return;
			brief = data ? firstSentences(plain(data.text), 2) : null;
			briefState = brief ? 'ready' : 'error';
		} catch {
			if (lang === i18n.lang) briefState = 'error';
		}
	}

	async function apply(item: FeedItem): Promise<boolean> {
		if (!item.action) return false;
		const key = keyOf(item);
		busy = key;
		errors[key] = '';
		done = '';
		let ok = false;
		try {
			const { data, error } = await api.POST('/api/ai/proposals/{id}/apply/', { params: { path: { id: item.action.id } } });
			if (data) {
				ok = true;
				items = items.filter((x) => keyOf(x) !== key);
				if (ideas) ideas -= 1;
				done = t(isWinBack(item) ? 'home.feed.done_win_back' : 'home.feed.done', { title: item.title });
			} else {
				// e.g. "Masala chai's price changed since this was proposed. Refresh proposals."
				errors[key] = readError(error).message || t('common.error');
			}
		} catch {
			errors[key] = t('home.feed.network');
		}
		busy = null;
		return ok;
	}

	// A win-back sends real WhatsApp messages, so it asks first; a price change applies with one tap.
	function onApply(item: FeedItem) {
		if (isWinBack(item)) {
			errors[keyOf(item)] = '';
			confirmItem = item;
			confirmOpen = true;
		} else apply(item);
	}

	async function confirmed() {
		if (confirmItem && (await apply(confirmItem))) confirmOpen = false;
	}

	$effect(() => {
		const loc = location;
		untrack(() => loadFeed(loc));
	});

	// The brief is written in the UI language: switching language fetches that language's brief.
	$effect(() => {
		const lang = i18n.lang;
		if (canChat) untrack(() => loadBrief(lang));
	});

	onMount(() => {
		if (canIdeas) {
			api.GET('/api/ai/proposals/', { params: { query: { status: 'open' } } }).then(
				({ data }) => (ideas = data ? data.length : null),
				() => {}
			);
		}
		if (app.can('business.credits.view')) {
			api.GET('/api/credits/').then(({ data }) => (credits = data ? String(data.balance) : null), () => {});
		}
	});
</script>

{#snippet severityIcon(item: FeedItem)}
	<svg viewBox="0 0 20 20" class="size-5 shrink-0" fill="currentColor" aria-hidden="true">
		{#if item.kind === 'proposal'}
			<path d="M10 2a5.5 5.5 0 0 0-3.2 9.98c.42.3.7.78.7 1.3v.47c0 .41.34.75.75.75h3.5c.41 0 .75-.34.75-.75v-.47c0-.52.28-1 .7-1.3A5.5 5.5 0 0 0 10 2ZM8 16.25c0-.41.34-.75.75-.75h2.5a.75.75 0 0 1 0 1.5h-2.5a.75.75 0 0 1-.75-.75Z" />
		{:else if item.severity === 'high'}
			<path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" />
		{:else if item.severity === 'medium'}
			<path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" />
		{:else}
			<path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm.75 11.5a.75.75 0 0 1-1.5 0v-4a.75.75 0 0 1 1.5 0v4ZM10 7.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" />
		{/if}
	</svg>
{/snippet}

<section class="mb-8 overflow-hidden rounded-2xl bg-paper ring-1 ring-accent-200" aria-labelledby="home-ai">
	<div class="relative overflow-hidden bg-accent p-5 text-on-dark sm:p-7">
		<div class="relative max-w-2xl">
			<h2 id="home-ai" class="eyebrow mb-3 !text-on-dark-2">{t('home.ai.eyebrow')}</h2>
			{#if canChat && briefState === 'loading'}
				<p class="flex items-center gap-2 text-lg font-semibold text-on-dark-2" role="status">
					<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
					{t('home.ai.loading')}
				</p>
			{:else if canChat && brief}
				<p class="text-xl leading-snug font-extrabold sm:text-2xl">{brief}</p>
			{:else}
				<p class="text-xl leading-snug font-extrabold sm:text-2xl">{headline}</p>
			{/if}
			<div class="mt-5 flex flex-wrap items-center gap-2">
				{#if canChat}
					<a href="/app/ai" class="rounded-lg bg-paper px-4 py-2.5 text-sm font-bold text-accent-txt transition hover:bg-accent-100">
						{t('home.ai.ask_vidhura')}
					</a>
				{/if}
				{#if canIdeas && ideas !== null}
					<a href="/app/ai#proposals" class="rounded-lg px-4 py-2.5 text-sm font-bold text-on-dark ring-1 ring-on-dark/50 transition hover:bg-on-dark/10">
						{ideas === 1 ? t('home.ai.idea_one') : ideas ? t('home.ai.ideas', { count: formatNumber(ideas) }) : t('home.ai.no_ideas')}
					</a>
				{/if}
				{#if credits !== null}
					<a href="/app/settings/credits" class="px-2 py-2.5 text-sm font-semibold text-on-dark-2 underline-offset-4 hover:underline">
						{t('home.ai.credits', { count: formatNumber(credits, 1) })}
					</a>
				{/if}
			</div>
		</div>
		<MarkWatermark class="pointer-events-none absolute -right-6 -bottom-8 size-44 opacity-20" />
	</div>

	<div class="p-4 sm:p-6">
		<div class="mb-3 flex items-center justify-between gap-3">
			<h3 class="text-lg font-extrabold">
				{t('home.feed.title')}{#if feedState === 'ready' && items.length}<span class="sr-only">: </span><span
						class="ml-2 rounded-full bg-accent px-2 py-0.5 align-middle text-sm text-paper tabular">{formatNumber(items.length)}</span
					>{/if}
			</h3>
		</div>

		<div class="flex flex-col gap-3" aria-live="polite">
			{#if done}<Notice kind="success">{done}</Notice>{/if}

			{#if feedState === 'loading'}
				<ul class="flex flex-col gap-2" aria-hidden="true">
					{#each [0, 1, 2] as i (i)}
						<li class="flex gap-3 rounded-xl p-4 ring-1 ring-rule">
							<span class="size-5 shrink-0 animate-pulse rounded-full bg-surface"></span>
							<span class="flex flex-1 flex-col gap-2">
								<span class="h-3 w-20 animate-pulse rounded bg-surface"></span>
								<span class="h-4 w-3/4 animate-pulse rounded bg-surface"></span>
							</span>
						</li>
					{/each}
				</ul>
				<p class="sr-only" role="status">{t('home.feed.loading')}</p>
			{:else if feedState === 'error'}
				<div class="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-wash p-4">
					<p class="text-sm font-semibold text-ink-2">{t('home.feed.error')}</p>
					<Button variant="secondary" onclick={() => loadFeed(location)}>{t('common.retry')}</Button>
				</div>
			{:else if !items.length}
				<p class="flex items-center gap-3 rounded-xl bg-success-100 p-4 font-semibold text-success">
					<svg viewBox="0 0 20 20" class="size-5 shrink-0" fill="currentColor" aria-hidden="true"
						><path
							d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z"
						/></svg
					>
					{t('home.feed.clear')}
				</p>
			{:else}
				<ul class="flex flex-col gap-2">
					{#each shown as item (keyOf(item))}
						{@const key = keyOf(item)}
						{@const style = look(item)}
						<li class="rounded-2xl px-4 py-3.5 ring-1 sm:pr-4 {style.bar} {style.ring}">
							<div class="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:gap-4">
								<div class="flex min-w-0 flex-1 gap-3">
									<span class="mt-0.5 {style.text}">{@render severityIcon(item)}</span>
									<div class="min-w-0 flex-1">
										<p class="eyebrow mb-0.5 {style.text}">
											{item.kind === 'proposal' ? t('home.feed.idea') : t(`home.feed.${item.severity}`)}
										</p>
										<p class="leading-snug font-bold [overflow-wrap:anywhere]">{item.title}</p>
										{#if item.detail}<p class="mt-0.5 text-sm text-ink-2">{item.detail}</p>{/if}
										{#if errors[key]}<div class="mt-2"><Notice kind="danger">{errors[key]}</Notice></div>{/if}
									</div>
								</div>
								{#if (item.action && canApprove) || item.href}
									<div class="flex shrink-0 flex-wrap items-center gap-2 pl-8 sm:justify-end sm:pl-0">
										{#if item.action?.type === 'apply_proposal' && canApprove}
											<Button loading={busy === key && !confirmOpen} disabled={busy !== null} onclick={() => onApply(item)}>
												{t('home.feed.apply')}
											</Button>
										{/if}
										{#if item.href}
											<Button variant={item.action && canApprove ? 'ghost' : 'secondary'} href={item.href}>{goLabel(item)}</Button>
										{/if}
									</div>
								{/if}
							</div>
						</li>
					{/each}
				</ul>
				{#if items.length > SHOWN}
					<button class="self-start rounded-md py-1 text-sm font-bold text-ink-2 hover:text-ink" onclick={() => (showAll = !showAll)} aria-expanded={showAll}>
						{showAll ? t('home.feed.fewer') : t('home.feed.more', { count: formatNumber(items.length - SHOWN) })}
					</button>
				{/if}
			{/if}
		</div>
	</div>
</section>

<Sheet bind:open={confirmOpen} title={t('home.feed.confirm_title')}>
	{#if confirmItem}
		{@const key = keyOf(confirmItem)}
		<div class="flex flex-col gap-4">
			<p class="text-lg font-bold">{t('home.feed.confirm_body')}</p>
			<div class="rounded-xl bg-wash p-3 text-sm">
				<p class="font-bold">{confirmItem.title}</p>
				{#if confirmItem.detail}<p class="mt-1 text-ink-2">{confirmItem.detail}</p>{/if}
			</div>
			<p class="text-sm text-slate">{t('home.feed.confirm_note')}</p>
			{#if errors[key]}<Notice kind="danger">{errors[key]}</Notice>{/if}
			<div class="flex flex-wrap justify-end gap-2">
				<Button variant="ghost" onclick={() => (confirmOpen = false)}>{t('common.cancel')}</Button>
				<Button loading={busy === key} onclick={confirmed}>{t('home.feed.send')}</Button>
			</div>
		</div>
	{/if}
</Sheet>
