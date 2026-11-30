<script lang="ts">
	// "Rate your visit": the page the QR on a paid bill opens. Public: no sign-in, no app shell. The signed token in
	// the link is the key (backend feedback/views.py). Plain fetch, so nothing of a signed-in session is sent.
	import { page } from '$app/state';
	import { onMount, tick } from 'svelte';
	import { readError } from '#lib/api/errors.ts';
	import { i18n, LANGS, t } from '#lib/i18n/index.svelte.ts';

	type Visit = {
		business: string;
		location: string;
		visit_on: string;
		items: string[];
		first_name: string;
		submitted: boolean;
		rating: number | null;
		google_url: string;
	};
	type Sent = { thanks: boolean; rating: number; google_url: string };

	const token = $derived(page.params.token ?? '');
	const base = $derived(`/api/public/feedback/${encodeURIComponent(token)}/`);

	let visit = $state<Visit | null>(null);
	let view = $state<'loading' | 'ask' | 'thanks' | 'bad' | 'offline'>('loading');
	let rating = $state(0);
	let hover = $state(0);
	let comment = $state('');
	let sending = $state(false);
	let problem = $state('');
	let googleUrl = $state('');
	let sentRating = $state(0);

	const shown = $derived(hover || rating);
	const happy = $derived(sentRating >= 4);

	onMount(() => {
		// First visit on this phone: follow the phone's language when we have it.
		let stored: string | null = null;
		try {
			stored = localStorage.getItem('eq.lang');
		} catch {
			// storage blocked
		}
		if (!stored) {
			const wanted = (navigator.languages ?? [navigator.language]).map((l) => l.slice(0, 2)).find((l) => LANGS.some((x) => x.code === l));
			if (wanted) i18n.set(wanted);
		}
		load();
	});

	async function load() {
		view = 'loading';
		try {
			const r = await fetch(base, { credentials: 'omit', headers: { Accept: 'application/json' } });
			if (r.status === 429) {
				problem = t('rate.busy');
				view = 'offline';
				return;
			}
			if (!r.ok) {
				view = 'bad';
				return;
			}
			const data = (await r.json()) as Visit;
			visit = data;
			if (data.submitted) {
				sentRating = data.rating ?? 0;
				rating = data.rating ?? 0;
				googleUrl = data.google_url ?? '';
				view = 'thanks';
			} else {
				view = 'ask';
			}
		} catch {
			problem = t('rate.offline');
			view = 'offline';
		}
	}

	async function send(event: SubmitEvent) {
		event.preventDefault();
		if (!rating || sending) return;
		sending = true;
		problem = '';
		try {
			const r = await fetch(base, {
				method: 'POST',
				credentials: 'omit',
				headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-App-CSRF': '1' },
				body: JSON.stringify({ rating, comment: comment.trim() })
			});
			const body = await r.json().catch(() => null);
			if (!r.ok) {
				problem = r.status === 429 ? t('rate.busy') : readError(body).message || t('rate.failed');
				return;
			}
			const sent = body as Sent;
			sentRating = sent.rating;
			googleUrl = sent.google_url ?? '';
			view = 'thanks';
			await tick();
			document.getElementById('rate-thanks')?.focus();
		} catch {
			problem = t('rate.offline');
		} finally {
			sending = false;
		}
	}

	/** Counted for the owner ("reviews the bills brought"); keepalive lets it finish while Google opens. */
	function wentToGoogle() {
		try {
			fetch(`${base}google/`, { method: 'POST', credentials: 'omit', keepalive: true, headers: { 'X-App-CSRF': '1' } }).catch(() => {});
		} catch {
			// counting is best effort; the review matters more
		}
	}

	function changeAnswer() {
		rating = sentRating;
		comment = '';
		problem = '';
		view = 'ask';
	}

	function onStarKey(event: KeyboardEvent) {
		const step = event.key === 'ArrowRight' || event.key === 'ArrowUp' ? 1 : event.key === 'ArrowLeft' || event.key === 'ArrowDown' ? -1 : 0;
		if (!step) return;
		event.preventDefault();
		rating = Math.min(5, Math.max(1, (rating || (step > 0 ? 0 : 6)) + step));
		document.getElementById(`star-${rating}`)?.focus();
	}

	const when = $derived.by(() => {
		if (!visit?.visit_on) return '';
		const d = new Date(`${visit.visit_on}T00:00:00`);
		return Number.isNaN(d.getTime()) ? '' : new Intl.DateTimeFormat(i18n.locale, { weekday: 'long', day: 'numeric', month: 'long' }).format(d);
	});
	const items = $derived.by(() => {
		const list = visit?.items ?? [];
		if (!list.length) return '';
		const fmt = new Intl.ListFormat(i18n.locale, { style: 'long', type: 'conjunction' });
		return list.length > 3 ? fmt.format([...list.slice(0, 2), t('rate.more', { n: list.length - 2 })]) : fmt.format(list);
	});
	const initial = $derived((visit?.business ?? '').trim().charAt(0).toUpperCase() || '★');
	const STAR = 'M12 2.6l2.9 6 6.5.8-4.8 4.5 1.2 6.5L12 17.3l-5.8 3.1 1.2-6.5L2.6 9.4l6.5-.8L12 2.6Z';
</script>

<svelte:head>
	<title>{visit?.business ? `${t('rate.page_title')} · ${visit.business}` : t('rate.page_title')}</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<div class="min-h-dvh bg-[radial-gradient(120%_60%_at_50%_0%,var(--color-accent-100),var(--color-wash)_70%)] px-4 pt-5 pb-10">
	<div class="mx-auto flex w-full max-w-md flex-col gap-5">
		<nav class="flex justify-end" aria-label={t('common.language')}>
			<ul class="flex gap-1 rounded-full bg-paper/80 p-1 ring-1 ring-rule backdrop-blur">
				{#each LANGS as l (l.code)}
					<li>
						<button
							type="button"
							lang={l.code}
							aria-pressed={i18n.lang === l.code}
							onclick={() => i18n.set(l.code)}
							class="min-h-9 rounded-full px-3 text-sm font-bold transition {i18n.lang === l.code ? 'bg-ink text-paper' : 'text-ink-2 hover:bg-surface'}"
						>{l.label}</button>
					</li>
				{/each}
			</ul>
		</nav>

		{#if view === 'loading'}
			<div class="flex flex-col items-center gap-3 rounded-3xl bg-paper p-10 text-slate ring-1 ring-rule" role="status">
				<span class="size-6 animate-spin rounded-full border-2 border-slate border-r-transparent" aria-hidden="true"></span>
				{t('common.loading')}
			</div>
		{:else if view === 'bad'}
			<section class="flex flex-col items-center gap-3 rounded-3xl bg-paper px-6 py-10 text-center ring-1 ring-rule">
				<span class="grid size-14 place-items-center rounded-full bg-surface text-slate" aria-hidden="true">
					<svg viewBox="0 0 24 24" class="size-7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
						><path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z" /><path d="M9 8h6M9 12h6M9 16h3" /></svg
					>
				</span>
				<h1 class="text-3xl">{t('rate.bad_title')}</h1>
				<p class="text-ink-2">{t('rate.bad_body')}</p>
			</section>
		{:else if view === 'offline'}
			<section class="flex flex-col items-center gap-4 rounded-3xl bg-paper px-6 py-10 text-center ring-1 ring-rule">
				<p class="text-ink-2">{problem}</p>
				<button type="button" class="min-h-11 rounded-lg bg-ink px-5 font-bold text-paper" onclick={load}>{t('common.retry')}</button>
			</section>
		{:else if visit}
			<header class="flex items-center gap-3 px-1">
				<span class="grid size-12 shrink-0 place-items-center rounded-2xl bg-accent text-xl font-extrabold text-paper shadow-md" aria-hidden="true">{initial}</span>
				<div class="min-w-0">
					<p class="truncate font-extrabold">{visit.business}</p>
					<p class="truncate text-sm text-slate">{visit.location}</p>
				</div>
			</header>

			{#if view === 'ask'}
				<form class="flex flex-col gap-6 rounded-3xl bg-paper p-6 shadow-lg ring-1 ring-rule" onsubmit={send}>
					<div>
						<p class="mb-1 font-semibold text-accent-txt">{visit.first_name ? t('rate.hi_name', { name: visit.first_name }) : t('rate.hi')}</p>
						<h1 class="text-[2rem] leading-tight">{t('rate.question', { business: visit.business })}</h1>
						{#if when || items}
							<p class="mt-2 text-sm text-slate">{[when, items].filter(Boolean).join(' · ')}</p>
						{/if}
					</div>

					<div>
						<div
							class="flex justify-between gap-1"
							role="radiogroup"
							aria-label={t('rate.stars_label')}
						>
							{#each [1, 2, 3, 4, 5] as n (n)}
								<button
									id="star-{n}"
									type="button"
									role="radio"
									aria-checked={rating === n}
									aria-label={t(`rate.star.${n}`)}
									tabindex={rating ? (rating === n ? 0 : -1) : n === 1 ? 0 : -1}
									onclick={() => (rating = n)}
									onmouseenter={() => (hover = n)}
									onmouseleave={() => (hover = 0)}
									onkeydown={onStarKey}
									class="grid aspect-square w-full max-w-16 place-items-center rounded-2xl transition active:scale-90 {n <= shown ? 'text-warning' : 'text-rule-2 hover:text-slate'}"
								>
									<svg viewBox="0 0 24 24" class="size-full p-1 drop-shadow-sm transition {n <= shown ? 'scale-105' : ''}" aria-hidden="true">
										<path d={STAR} fill={n <= shown ? 'currentColor' : 'none'} stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
									</svg>
								</button>
							{/each}
						</div>
						<p class="mt-2 h-6 text-center font-bold text-ink-2" aria-live="polite">{shown ? t(`rate.star.${shown}`) : t('rate.tap')}</p>
					</div>

					<div class="flex flex-col gap-1.5">
						<label for="rate-comment" class="text-sm font-semibold text-ink-2">
							{rating && rating <= 3 ? t('rate.comment_low') : t('rate.comment')}
							<span class="font-normal text-slate">({t('common.optional')})</span>
						</label>
						<textarea
							id="rate-comment"
							class="input min-h-24 text-base"
							rows="3"
							maxlength="1000"
							placeholder={rating && rating <= 3 ? t('rate.comment_low_eg') : t('rate.comment_eg')}
							bind:value={comment}
						></textarea>
					</div>

					{#if problem}<p class="rounded-xl bg-danger-100 px-4 py-3 text-sm font-semibold text-danger" role="alert">{problem}</p>{/if}

					<button
						type="submit"
						disabled={!rating || sending}
						class="inline-flex min-h-13 items-center justify-center gap-2 rounded-xl bg-accent px-6 text-lg font-bold text-paper shadow-md transition hover:bg-accent-600 disabled:cursor-not-allowed disabled:bg-rule-2 disabled:shadow-none"
					>
						{#if sending}<span class="size-5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
						{t('rate.send')}
					</button>
				</form>
			{:else}
				<section id="rate-thanks" tabindex="-1" class="flex flex-col items-center gap-4 rounded-3xl bg-paper px-6 py-9 text-center shadow-lg ring-1 ring-rule outline-none" aria-live="polite">
					<span class="flex gap-0.5 text-warning" aria-label={t('rate.you_gave', { n: sentRating })} role="img">
						{#each [1, 2, 3, 4, 5] as n (n)}
							<svg viewBox="0 0 24 24" class="size-7 {n <= sentRating ? '' : 'text-rule-2'}" aria-hidden="true"><path d={STAR} fill="currentColor" /></svg>
						{/each}
					</span>
					{#if happy}
						<h1 class="text-[2rem] leading-tight">{visit.first_name ? t('rate.thanks_name', { name: visit.first_name }) : t('rate.thanks')}</h1>
						{#if googleUrl}
							<p class="text-lg text-ink-2">{t('rate.google_ask')}</p>
							<a
								href={googleUrl}
								target="_blank"
								rel="noopener noreferrer"
								onclick={wentToGoogle}
								class="mt-1 inline-flex min-h-13 w-full items-center justify-center gap-2 rounded-xl bg-ink px-6 text-lg font-bold text-paper shadow-md transition hover:bg-ink-2"
							>
								<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"><path d="M10 1.5l2.47 5.3 5.78.6-4.33 3.9 1.23 5.7L10 14.1l-5.15 2.9 1.23-5.7L1.75 7.4l5.78-.6L10 1.5Z" /></svg>
								{t('rate.google_button')}
							</a>
							<p class="text-sm text-slate">{t('rate.google_note')}</p>
						{:else}
							<p class="text-lg text-ink-2">{t('rate.glad', { business: visit.business })}</p>
						{/if}
					{:else}
						<h1 class="text-[2rem] leading-tight">{t('rate.sorry_title')}</h1>
						<p class="text-lg text-ink-2">{t('rate.sorry_body')}</p>
					{/if}
					<button type="button" class="mt-2 text-sm font-semibold text-slate underline underline-offset-4 hover:text-ink" onclick={changeAnswer}>{t('rate.change')}</button>
				</section>
			{/if}
		{/if}

		{#if view === 'ask' || view === 'thanks'}<p class="text-center text-xs text-slate">{t('rate.footer')}</p>{/if}
	</div>
</div>
