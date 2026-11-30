<script module lang="ts">
	import { has, t } from '#lib/i18n/index.svelte.ts';
	import type { HistoryCard } from '#lib/ai/history.ts';

	/**
	 * A saved card's name in the UI language. A Focus card keeps the words it had then ("Bill · Table 4"); an Ask
	 * answer's figures are named by kind.
	 */
	export function cardLabel(card: HistoryCard, keepTitle = false): string {
		if (keepTitle && card.title) return card.title;
		const kind = card.kind === 'attention' ? 'needs_attention' : card.kind;
		for (const key of [`ai.tool.${kind}`, `focus.v.${kind}`]) if (has(key)) return t(key);
		return card.title || t('focus.v.other');
	}
</script>

<script lang="ts">
	import { onDestroy, tick, untrack } from 'svelte';
	import { cubicOut } from 'svelte/easing';
	import { fade, fly } from 'svelte/transition';
	import {
		deleteConversation,
		listConversations,
		loadConversation,
		renameConversation,
		type Conversation,
		type ConversationDetail
	} from '#lib/ai/history.ts';
	import { plain } from '#lib/ai/shared.ts';
	import { formatNumber } from '#lib/format.ts';
	import { i18n } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import VoiceNote from './VoiceNote.svelte';

	// History: this person's saved chats with Vidhura and their Focus visits, newest first, each row showing both sides
	// of the latest exchange. An Ask chat opens in the page to carry on; a Focus visit shows here as it was said (voice
	// notes included), with "Continue in Ask Vidhura".
	let {
		open = $bindable(false),
		current = null,
		busy = false,
		onopen,
		oncarry,
		onnew,
		ondeleted
	}: {
		open?: boolean;
		/** The conversation open in the page. */
		current?: string | null;
		/** An answer is on its way: opening another chat waits. */
		busy?: boolean;
		onopen: (detail: ConversationDetail) => void;
		oncarry: (visit: ConversationDetail) => Promise<boolean>;
		onnew: () => void;
		ondeleted: (id: string) => void;
	} = $props();

	let q = $state('');
	let items = $state<Conversation[]>([]);
	let pageNo = 1;
	let hasMore = $state(false);
	let loading = $state(false);
	let loadingMore = $state(false);
	let failed = $state(false);
	let request = 0;
	/** The Focus visit being read. */
	let visit = $state<ConversationDetail | null>(null);
	let opening = $state('');
	let note = $state('');
	let carrying = $state(false);
	/** A row's Rename and Delete, shown under it. */
	let menu = $state('');
	let renaming = $state('');
	let renameText = $state('');
	let confirming = $state('');
	let rowBusy = $state('');
	let rowError = $state('');
	let searchEl = $state<HTMLInputElement>();
	let panelEl = $state<HTMLElement>();
	let returnTo: HTMLElement | null = null;
	let searchTimer: ReturnType<typeof setTimeout> | undefined;

	async function load(more = false) {
		const mine = ++request;
		if (more) loadingMore = true;
		else {
			loading = true;
			pageNo = 1;
		}
		failed = false;
		const found = await listConversations({ q, page: more ? pageNo + 1 : 1 });
		if (mine !== request) return;
		loading = loadingMore = false;
		if (!found) {
			failed = !more || !items.length;
			return;
		}
		if (more) {
			pageNo += 1;
			const seen = new Set(items.map((c) => c.id));
			items = [...items, ...found.results.filter((c) => !seen.has(c.id))];
		} else items = found.results;
		hasMore = found.next;
	}

	// Opening: the list fresh (it changes with every answer), the search box ready on a computer.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			returnTo = document.activeElement instanceof HTMLElement ? document.activeElement : null;
			visit = null;
			note = menu = renaming = confirming = rowError = '';
			load();
			tick().then(() => {
				if (matchMedia('(pointer: fine)').matches) searchEl?.focus();
				else panelEl?.focus();
			});
		});
		return () => {
			returnTo?.focus({ preventScroll: true });
			returnTo = null;
		};
	});

	function onSearch() {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(() => load(), 300);
	}
	onDestroy(() => clearTimeout(searchTimer));

	function close() {
		open = false;
	}

	function onkeydown(event: KeyboardEvent) {
		if (!open || event.key !== 'Escape') return;
		event.preventDefault();
		if (visit) visit = null;
		else if (renaming || confirming || menu) renaming = confirming = menu = '';
		else close();
	}

	// ---- Grouped by day ----
	const dayKey = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
	const groups = $derived.by(() => {
		const now = new Date();
		const today = dayKey(now);
		const yesterday = dayKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1));
		const out: { key: string; label: string; items: Conversation[] }[] = [
			{ key: 'today', label: t('ai.hist.today'), items: [] },
			{ key: 'yesterday', label: t('ai.hist.yesterday'), items: [] },
			{ key: 'earlier', label: t('ai.hist.earlier'), items: [] }
		];
		for (const c of items) {
			const day = dayKey(new Date(c.updated_at));
			out[day === today ? 0 : day === yesterday ? 1 : 2].items.push(c);
		}
		return out.filter((g) => g.items.length);
	});

	function when(iso: string, group: string): string {
		const d = new Date(iso);
		if (group !== 'earlier') return new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit' }).format(d);
		const sameYear = d.getFullYear() === new Date().getFullYear();
		return new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }) }).format(d);
	}

	const longWhen = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }).format(new Date(iso));
	const titleOf = (c: Conversation) => c.title || t(c.source === 'focus' ? 'ai.hist.untitled_focus' : 'ai.hist.untitled');
	const count = (n: number) => (n === 1 ? t('ai.hist.messages_one') : t('ai.hist.messages', { n: formatNumber(n) }));

	// ---- Opening ----
	async function pick(c: Conversation) {
		if (opening) return;
		if (c.source === 'ask' && busy) {
			note = t('ai.hist.busy');
			return;
		}
		if (c.source === 'ask' && c.id === current) return close();
		note = '';
		opening = c.id;
		const found = await loadConversation(c.id);
		opening = '';
		if (found === 'gone') {
			items = items.filter((x) => x.id !== c.id);
			return;
		}
		if (!found) {
			note = t('ai.hist.open_error');
			return;
		}
		if (found.source === 'focus') {
			visit = found;
			await tick();
			panelEl?.querySelector<HTMLElement>('[data-visit-top]')?.focus();
			return;
		}
		onopen(found);
		close();
	}

	async function carryOn() {
		if (!visit || carrying) return;
		if (busy) {
			note = t('ai.hist.busy');
			return;
		}
		carrying = true;
		note = '';
		const ok = await oncarry(visit);
		carrying = false;
		if (ok) close();
		else note = t('ai.hist.continue_error');
	}

	function startNew() {
		onnew();
		close();
	}

	// ---- Rename and delete ----
	function toggleMenu(c: Conversation) {
		rowError = '';
		renaming = confirming = '';
		menu = menu === c.id ? '' : c.id;
	}

	async function startRename(c: Conversation) {
		menu = '';
		renaming = c.id;
		renameText = c.title;
		await tick();
		const input = document.getElementById(`rename-${c.id}`) as HTMLInputElement | null;
		input?.focus();
		input?.select();
	}

	async function saveRename(event: SubmitEvent, c: Conversation) {
		event.preventDefault();
		const title = renameText.trim();
		if (!title || title === c.title) {
			renaming = '';
			return;
		}
		rowBusy = c.id;
		rowError = '';
		const saved = await renameConversation(c.id, title);
		rowBusy = '';
		if (!saved) {
			rowError = t('ai.hist.rename_error');
			return;
		}
		items = items.map((x) => (x.id === c.id ? saved : x));
		renaming = '';
	}

	async function remove(c: Conversation) {
		rowBusy = c.id;
		rowError = '';
		const ok = await deleteConversation(c.id);
		rowBusy = '';
		if (!ok) {
			rowError = t('ai.hist.delete_error');
			return;
		}
		items = items.filter((x) => x.id !== c.id);
		confirming = '';
		ondeleted(c.id);
	}

	// Full screen on phones; a side sheet from tablet width up.
	function motion() {
		const media = (query: string) => typeof window !== 'undefined' && window.matchMedia(query).matches;
		const wide = media('(min-width: 640px)');
		return { x: wide ? 32 : 0, y: wide ? 0 : 24, opacity: 0, duration: media('(prefers-reduced-motion: reduce)') ? 0 : 200, easing: cubicOut };
	}
</script>

<svelte:window {onkeydown} />

{#snippet chips(list: HistoryCard[], keepTitle: boolean)}
	<ul class="flex flex-wrap gap-1.5" aria-label={t('ai.chat.looked_at')}>
		{#each list as card, i (i)}
			<li class="inline-flex items-center gap-1.5 rounded-full bg-surface px-2.5 py-0.5 text-xs font-semibold text-ink-2">
				<svg viewBox="0 0 20 20" class="size-3.5 shrink-0 text-accent-txt" fill="currentColor" aria-hidden="true"
					><path d="M3 15.25a.75.75 0 0 1 .75-.75h12.5a.75.75 0 0 1 0 1.5H3.75a.75.75 0 0 1-.75-.75ZM5 12V8.75a.75.75 0 0 1 1.5 0V12H5Zm4 0V5.75a.75.75 0 0 1 1.5 0V12H9Zm4 0V9.75a.75.75 0 0 1 1.5 0V12H13Z" /></svg
				>
				{cardLabel(card, keepTitle)}
			</li>
		{/each}
	</ul>
{/snippet}

{#if open}
	<div class="fixed inset-0 z-40 hidden bg-ink/30 backdrop-blur-[2px] sm:block" role="presentation" onclick={close} transition:fade={{ duration: 150 }}></div>
	<div
		bind:this={panelEl}
		class="fixed inset-0 z-50 flex flex-col bg-paper outline-none sm:inset-y-2 sm:right-2 sm:left-auto sm:w-[28rem] sm:rounded-2xl sm:shadow-2xl sm:ring-1 sm:ring-rule"
		role="dialog"
		aria-modal="true"
		aria-labelledby="history-title"
		tabindex="-1"
		transition:fly={motion()}
	>
		{#if visit}
			<!-- A Focus visit, as it was said -->
			<div class="flex items-center gap-2 border-b border-rule px-3 pt-[max(0.75rem,env(safe-area-inset-top))] pb-3 sm:px-4 sm:pt-4">
				<button
					type="button"
					class="inline-flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm font-bold text-ink-2 hover:bg-surface hover:text-ink"
					onclick={() => (visit = null)}
					data-visit-top
				>
					<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="currentColor" aria-hidden="true"
						><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.25-5.25a.75.75 0 0 1 0-1.06l5.25-5.25a.75.75 0 0 1 1.06 0Z" /></svg
					>
					{t('ai.hist.back')}
				</button>
				<h2 id="history-title" class="sr-only">{titleOf(visit)}</h2>
				<button type="button" class="ml-auto grid size-11 shrink-0 place-items-center rounded-full text-slate transition hover:bg-surface hover:text-ink" onclick={close} aria-label={t('common.close')}>
					<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg>
				</button>
			</div>
			<div class="min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-5">
				<p class="mb-1 inline-flex items-center gap-1.5 rounded-full bg-band px-2.5 py-0.5 text-xs font-bold text-on-dark">{t('ai.hist.focus')}</p>
				<p class="text-xl font-extrabold [overflow-wrap:anywhere]" aria-hidden="true">{titleOf(visit)}</p>
				<p class="mt-1 text-sm text-slate">{t('ai.hist.visit_meta', { when: longWhen(visit.started_at) })} · {count(visit.message_count)}</p>
				<p class="mt-3 rounded-xl bg-wash px-3.5 py-2.5 text-sm text-ink-2 ring-1 ring-rule">{t('ai.hist.read_only')}</p>
				<ol class="mt-4 flex flex-col gap-3">
					{#each visit.messages as m (m.id)}
						<li class="flex flex-col gap-1.5 {m.role === 'user' ? 'items-end' : 'items-start'}">
							{#if m.text}
								{#if m.role === 'user'}
									<p class="max-w-[88%] rounded-2xl rounded-br-md bg-ink px-3.5 py-2 text-sm break-words whitespace-pre-line text-paper">
										<span class="sr-only">{t('ai.chat.you')}:</span>{m.text}
									</p>
								{:else}
									<div class="max-w-[92%] rounded-2xl rounded-bl-md bg-accent-100 px-3.5 py-2.5 ring-1 ring-accent-200">
										<p class="eyebrow mb-0.5 !text-accent-txt">{t('app.name')}</p>
										<p class="text-sm leading-relaxed break-words whitespace-pre-line text-ink">{plain(m.text)}</p>
									</div>
								{/if}
							{/if}
							{#if m.audio_url}
								<VoiceNote url={m.audio_url} seconds={m.audio_seconds} who={m.role === 'user' ? t('ai.chat.you') : t('app.name')} />
							{/if}
							{#if m.card}
								{@render chips(m.card.kinds?.length ? m.card.kinds.map((kind) => ({ kind })) : [m.card], true)}
							{/if}
						</li>
					{/each}
				</ol>
			</div>
			<div class="border-t border-rule px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-5 sm:pb-4">
				{#if note}<p class="mb-2 text-sm text-danger" role="alert">{note}</p>{/if}
				<Button variant="accent" class="w-full" loading={carrying} onclick={carryOn}>{t('ai.hist.continue')}</Button>
			</div>
		{:else}
			<!-- The list -->
			<div class="border-b border-rule px-4 pt-[max(0.75rem,env(safe-area-inset-top))] pb-3 sm:px-5 sm:pt-5">
				<div class="flex items-center justify-between gap-3">
					<div class="min-w-0">
						<h2 id="history-title" class="text-xl font-bold">{t('ai.hist.title')}</h2>
						<p class="mt-0.5 flex items-center gap-1.5 text-xs text-slate">
							<svg viewBox="0 0 20 20" class="size-3.5 shrink-0" fill="currentColor" aria-hidden="true"
								><path fill-rule="evenodd" d="M10 1.5a4 4 0 0 0-4 4V8H5.5A1.5 1.5 0 0 0 4 9.5v7A1.5 1.5 0 0 0 5.5 18h9a1.5 1.5 0 0 0 1.5-1.5v-7A1.5 1.5 0 0 0 14.5 8H14V5.5a4 4 0 0 0-4-4Zm2.5 6.5V5.5a2.5 2.5 0 0 0-5 0V8h5Z" clip-rule="evenodd" /></svg
							>
							{t('ai.hist.private')}
						</p>
					</div>
					<button type="button" class="-mr-1.5 grid size-11 shrink-0 place-items-center rounded-full text-slate transition hover:bg-surface hover:text-ink" onclick={close} aria-label={t('common.close')}>
						<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg>
					</button>
				</div>
				<div class="mt-3 flex items-center gap-2">
					<label class="relative min-w-0 flex-1">
						<span class="sr-only">{t('ai.hist.search')}</span>
						<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate" fill="currentColor" aria-hidden="true"
							><path fill-rule="evenodd" d="M8.5 3a5.5 5.5 0 1 0 3.4 9.83l3.63 3.64a.75.75 0 1 0 1.06-1.06l-3.63-3.64A5.5 5.5 0 0 0 8.5 3ZM4.5 8.5a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z" clip-rule="evenodd" /></svg
						>
						<input bind:this={searchEl} type="search" class="input !pl-9" placeholder={t('ai.hist.search')} autocomplete="off" bind:value={q} oninput={onSearch} />
					</label>
					<Button variant="secondary" disabled={busy} onclick={startNew}>
						<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M10.75 4.75a.75.75 0 0 0-1.5 0v4.5h-4.5a.75.75 0 0 0 0 1.5h4.5v4.5a.75.75 0 0 0 1.5 0v-4.5h4.5a.75.75 0 0 0 0-1.5h-4.5v-4.5Z" /></svg>
						{t('ai.hist.new')}
					</Button>
				</div>
				{#if note}<p class="mt-2 text-sm text-warning" role="status">{note}</p>{/if}
			</div>

			<div class="min-h-0 flex-1 overflow-y-auto px-2 pt-2 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-3" aria-busy={loading}>
				{#if loading && !items.length}
					<div class="flex flex-col gap-2 p-2" aria-hidden="true">
						{#each [0, 1, 2, 3] as row (row)}
							<div class="rounded-xl p-3">
								<span class="block h-3.5 w-2/3 animate-pulse rounded bg-surface"></span>
								<span class="mt-2 block h-3 w-5/6 animate-pulse rounded bg-surface"></span>
							</div>
						{/each}
					</div>
					<p class="sr-only" role="status">{t('common.loading')}</p>
				{:else if failed}
					<div class="px-3 py-6 text-center">
						<p class="text-sm text-ink-2" role="alert">{t('ai.hist.load_error')}</p>
						<Button variant="secondary" class="mt-3" onclick={() => load()}>{t('common.retry')}</Button>
					</div>
				{:else if !items.length}
					<p class="px-3 py-8 text-center text-sm text-slate">{q.trim() ? t('ai.hist.no_match', { q: q.trim() }) : t('ai.hist.empty')}</p>
				{:else}
					{#each groups as group (group.key)}
						<section class="mb-2" aria-labelledby="hist-{group.key}">
							<h3 id="hist-{group.key}" class="eyebrow px-3 pt-3 pb-1.5">{group.label}</h3>
							<ul class="flex flex-col gap-0.5">
								{#each group.items as c (c.id)}
									{@const isCurrent = c.source === 'ask' && c.id === current}
									<li>
										<div class="flex items-start gap-1 rounded-xl transition {isCurrent ? 'bg-accent-100 ring-1 ring-accent-200' : 'hover:bg-wash'}">
											<button
												type="button"
												class="min-w-0 flex-1 rounded-xl py-2.5 pl-3 text-left disabled:opacity-60"
												aria-current={isCurrent ? 'true' : undefined}
												disabled={!!opening && opening !== c.id}
												onclick={() => pick(c)}
											>
												<span class="flex min-w-0 items-center gap-2">
													<span class="truncate font-bold text-ink">{titleOf(c)}</span>
												{#if c.has_voice}
													<svg viewBox="0 0 20 20" class="size-3.5 shrink-0 text-accent-txt" fill="currentColor" role="img" aria-label={t('ai.hist.has_voice')}
														><path d="M10 2.5a2.75 2.75 0 0 0-2.75 2.75v4.5a2.75 2.75 0 0 0 5.5 0v-4.5A2.75 2.75 0 0 0 10 2.5Z" /><path
															d="M5.5 9.25a.75.75 0 0 0-1.5 0 6 6 0 0 0 5.25 5.95v1.55a.75.75 0 0 0 1.5 0V15.2A6 6 0 0 0 16 9.25a.75.75 0 0 0-1.5 0 4.5 4.5 0 0 1-9 0Z"
														/></svg
													>
												{/if}
													{#if c.source === 'focus'}<span class="shrink-0 rounded-full bg-band px-2 py-px text-[0.6875rem] font-bold text-on-dark">{t('ai.hist.focus')}</span>{/if}
												</span>
												{#if c.last_question}
												<span class="mt-0.5 block truncate text-sm text-ink-2"><span class="font-semibold text-slate">{t('ai.chat.you')}:</span> {c.last_question}</span>
											{/if}
											{#if c.snippet}
												<span class="block truncate text-sm text-ink-2"><span class="font-semibold text-slate">{t('app.name')}:</span> {plain(c.snippet)}</span>
											{/if}
												<span class="mt-1 flex items-center gap-1.5 text-xs text-slate">
													<span class="tabular">{when(c.updated_at, group.key)}</span>
													{#if isCurrent}<span aria-hidden="true">·</span><span class="font-bold text-accent-txt">{t('ai.hist.current')}</span>{/if}
													{#if opening === c.id}
														<span class="size-3 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
														<span class="sr-only" role="status">{t('ai.hist.loading_chat')}</span>
													{/if}
												</span>
											</button>
											<button
												type="button"
												class="mt-1 mr-1 grid size-11 shrink-0 place-items-center rounded-lg text-slate hover:bg-surface hover:text-ink"
												aria-label={t('ai.hist.actions', { title: titleOf(c) })}
												aria-expanded={menu === c.id}
												onclick={() => toggleMenu(c)}
											>
												<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"
													><path d="M10 6a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3Zm0 5.5a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3Zm0 5.5a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3Z" /></svg
												>
											</button>
										</div>

										{#if menu === c.id}
											<div class="flex gap-2 px-3 pt-1 pb-2">
												<Button variant="secondary" class="flex-1" onclick={() => startRename(c)}>{t('ai.hist.rename')}</Button>
												<Button variant="danger" class="flex-1" onclick={() => ((confirming = c.id), (menu = ''))}>{t('ai.hist.delete')}</Button>
											</div>
										{:else if renaming === c.id}
											<form class="flex flex-col gap-2 px-3 pt-1 pb-2" onsubmit={(e) => saveRename(e, c)}>
												<label for="rename-{c.id}" class="sr-only">{t('ai.hist.rename_label')}</label>
												<input id="rename-{c.id}" class="input" maxlength="120" autocomplete="off" bind:value={renameText} />
												<div class="flex gap-2">
													<Button type="submit" class="flex-1" loading={rowBusy === c.id} disabled={!renameText.trim()}>{t('common.save')}</Button>
													<Button variant="secondary" class="flex-1" onclick={() => (renaming = '')}>{t('common.cancel')}</Button>
												</div>
											</form>
										{:else if confirming === c.id}
											<div class="mx-3 mt-1 mb-2 rounded-xl bg-danger-100 p-3" role="group" aria-label={t('ai.hist.delete')}>
												<p class="text-sm font-semibold text-danger">{t('ai.hist.delete_confirm')}</p>
												<div class="mt-2 flex gap-2">
													<Button variant="danger" class="flex-1" loading={rowBusy === c.id} onclick={() => remove(c)}>{t('ai.hist.delete')}</Button>
													<Button variant="secondary" class="flex-1" onclick={() => (confirming = '')}>{t('common.cancel')}</Button>
												</div>
											</div>
										{/if}
										{#if rowError && (renaming === c.id || confirming === c.id)}<p class="px-3 pb-2 text-sm text-danger" role="alert">{rowError}</p>{/if}
									</li>
								{/each}
							</ul>
						</section>
					{/each}
					{#if hasMore}
						<div class="px-3 pt-1 pb-3">
							<Button variant="ghost" class="w-full" loading={loadingMore} onclick={() => load(true)}>{t('ai.hist.more')}</Button>
						</div>
					{/if}
				{/if}
			</div>
		{/if}
	</div>
{/if}
