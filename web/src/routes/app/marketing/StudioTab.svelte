<script lang="ts">
	import { onDestroy, onMount, tick } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import AiWriter from './AiWriter.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import LoadFailed from './LoadFailed.svelte';
	import {
		aiProblem,
		dateLabel,
		hashtagText,
		offerLive,
		offerValue,
		QUALITIES,
		readHashtags,
		run,
		sayProblem,
		type AiProblem,
		type Draft,
		type Post,
		type Quality,
		type Size
	} from './marketing.ts';

	// Instagram studio: the AI writes three captions with hashtags and a picture idea, the picture is made from that
	// idea (OpenAI, the business's credits), and the post is saved here to copy, download and post by hand.
	let { data }: { data: MarketingData } = $props();

	type Composer = {
		id: string | null;
		caption: string;
		tags: string;
		prompt: string;
		image_url: string;
		status: 'draft' | 'posted';
		offer: string | null;
		posted_at: string | null;
	};
	const SIZES: { size: Size; key: string }[] = [
		{ size: '1024x1024', key: 'square' },
		{ size: '1024x1536', key: 'story' }
	];

	const canCredits = $derived(app.can('business.credits.view'));

	let posts = $state<Post[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let loadProblem = $state('');

	let goal = $state('');
	let offerForWriting = $state('');
	let draftIndex = $state(-1);
	let composer = $state<Composer | null>(null);
	let quality = $state<Quality>('medium');
	let size = $state<Size>('1024x1024');
	let making = $state(false);
	let elapsed = $state(0);
	let timer: ReturnType<typeof setInterval> | undefined;
	let imageProblem = $state<AiProblem | null>(null);
	let saving = $state(false);
	let note = $state('');
	let problem = $state('');
	let copied = $state(false);

	async function load() {
		const res = await run(api.GET('/api/marketing/posts/'));
		if (res.data) {
			posts = res.data;
			status = 'ready';
		} else {
			loadProblem = sayProblem(res.problem);
			status = 'error';
		}
	}

	onMount(() => {
		load();
		data.loadOffers();
	});
	onDestroy(() => clearInterval(timer));

	const liveOffers = $derived(data.offers.filter(offerLive));
	const tags = $derived(composer ? readHashtags(composer.tags) : []);
	const fullText = $derived(composer ? [composer.caption.trim(), hashtagText(tags)].filter(Boolean).join('\n\n') : '');
	const progress = $derived(Math.min(95, Math.round((elapsed / 30) * 100)));

	async function show() {
		note = '';
		problem = '';
		imageProblem = null;
		copied = false;
		await tick();
		document.getElementById('mkt-composer')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
	}

	function useDraft(d: Draft, i: number) {
		draftIndex = i;
		composer = {
			id: null,
			caption: d.text,
			tags: hashtagText(d.hashtags),
			prompt: d.image_idea,
			image_url: '',
			status: 'draft',
			offer: offerForWriting || null,
			posted_at: null
		};
		show();
	}

	function writeOwn() {
		draftIndex = -1;
		composer = { id: null, caption: '', tags: '', prompt: '', image_url: '', status: 'draft', offer: offerForWriting || null, posted_at: null };
		show();
	}

	function openPost(p: Post) {
		draftIndex = -1;
		composer = {
			id: p.id,
			caption: p.caption,
			tags: hashtagText(Array.isArray(p.hashtags) ? (p.hashtags as string[]) : []),
			prompt: p.image_prompt ?? '',
			image_url: p.image_url ?? '',
			status: p.status ?? 'draft',
			offer: p.offer ?? null,
			posted_at: p.posted_at
		};
		show();
	}

	async function makePicture() {
		if (!composer) return;
		const prompt = composer.prompt.trim();
		if (!prompt) {
			imageProblem = { kind: 'other', message: t('mkt.studio.prompt_needed') };
			return;
		}
		making = true;
		imageProblem = null;
		elapsed = 0;
		timer = setInterval(() => (elapsed += 1), 1000);
		const res = await run(api.POST('/api/marketing/images/', { body: { prompt, quality, size } }));
		clearInterval(timer);
		making = false;
		const url = (res.data as unknown as { url?: string } | null)?.url;
		if (url && composer) {
			composer.image_url = url;
			return;
		}
		imageProblem = res.data ? { kind: 'other', message: t('common.error') } : aiProblem(res, t('mkt.studio.images_down'));
	}

	async function save(nextStatus: 'draft' | 'posted') {
		if (!composer) return;
		if (!composer.caption.trim()) {
			problem = t('mkt.studio.caption_needed');
			return;
		}
		saving = true;
		problem = '';
		note = '';
		const body = {
			platform: 'instagram',
			caption: composer.caption.trim(),
			hashtags: tags,
			image_url: composer.image_url,
			image_prompt: composer.prompt.trim().slice(0, 2000),
			status: nextStatus,
			offer: composer.offer
		};
		const res = composer.id
			? await run(api.PATCH('/api/marketing/posts/{id}/', { params: { path: { id: composer.id } }, body }))
			: await run(api.POST('/api/marketing/posts/', { body }));
		saving = false;
		if (!res.data) {
			problem = sayProblem(res.problem);
			return;
		}
		const saved = res.data;
		const i = posts.findIndex((p) => p.id === saved.id);
		if (i === -1) posts = [saved, ...posts];
		else posts[i] = saved;
		composer.id = saved.id;
		composer.status = saved.status ?? nextStatus;
		composer.posted_at = saved.posted_at;
		note = nextStatus === 'posted' ? t('mkt.studio.marked') : t('mkt.studio.saved');
	}

	async function copy() {
		try {
			await navigator.clipboard.writeText(fullText);
		} catch {
			// Older browsers and plain-http pages: copy through a hidden text box.
			const box = document.createElement('textarea');
			box.value = fullText;
			box.setAttribute('readonly', '');
			box.style.position = 'fixed';
			box.style.opacity = '0';
			document.body.appendChild(box);
			box.select();
			document.execCommand('copy');
			box.remove();
		}
		copied = true;
		setTimeout(() => (copied = false), 2500);
	}

	const seg = (on: boolean) =>
		`min-h-10 rounded-lg px-3 text-sm font-bold whitespace-nowrap transition ${on ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}`;
</script>

<section class="mb-6 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="mkt-studio-write">
	<h2 id="mkt-studio-write" class="mb-1 text-lg font-extrabold">{t('mkt.studio.write_title')}</h2>
	<p class="mb-4 text-sm text-slate">{t('mkt.studio.write_intro')}</p>
	{#if liveOffers.length}
		<div class="mb-4 max-w-sm">
			<Field id="mkt-studio-offer" label={t('mkt.studio.offer')} optional={t('common.optional')}>
				<select id="mkt-studio-offer" class="input" bind:value={offerForWriting}>
					<option value="">{t('mkt.b.no_offer')}</option>
					{#each liveOffers as o (o.id)}<option value={o.id}>{o.code} · {offerValue(o)}</option>{/each}
				</select>
			</Field>
		</div>
	{/if}
	<AiWriter channel="instagram" offer={offerForWriting || null} bind:goal chosen={draftIndex} onpick={useDraft} />
	<p class="mt-4 text-sm text-slate">
		{t('mkt.b.or')} <button type="button" class="font-bold text-ink underline underline-offset-4" onclick={writeOwn}>{t('mkt.studio.write_own')}</button>
	</p>
</section>

{#if composer}
	<section id="mkt-composer" class="mb-8 scroll-mt-4 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="mkt-composer-title">
		<div class="mb-4 flex items-start justify-between gap-3">
			<div>
				<h2 id="mkt-composer-title" class="text-lg font-extrabold">{composer.id ? t('mkt.studio.your_post') : t('mkt.studio.new_post')}</h2>
				{#if composer.status === 'posted'}
					<p class="text-sm font-semibold text-success">{composer.posted_at ? t('mkt.studio.posted_on', { date: dateLabel(composer.posted_at) }) : t('mkt.studio.status.posted')}</p>
				{:else if composer.id}
					<p class="text-sm text-slate">{t('mkt.studio.status.draft')}</p>
				{/if}
			</div>
			<Button variant="ghost" onclick={() => (composer = null)}>{t('common.close')}</Button>
		</div>

		<div class="grid grid-cols-1 gap-6 lg:grid-cols-2">
			<div class="flex min-w-0 flex-col gap-4">
				<Field id="mkt-caption" label={t('mkt.studio.caption')}>
					<textarea id="mkt-caption" class="input min-h-32 resize-y" maxlength="2200" rows="5" bind:value={composer.caption}></textarea>
				</Field>
				<Field id="mkt-tags" label={t('mkt.studio.hashtags')} hint={t('mkt.studio.hashtags_hint')}>
					<input id="mkt-tags" class="input" autocomplete="off" spellcheck="false" bind:value={composer.tags} />
				</Field>

				<div class="flex flex-col gap-4 rounded-2xl bg-wash p-4">
					<p class="font-extrabold">{t('mkt.studio.picture')}</p>
					<Field id="mkt-prompt" label={t('mkt.studio.prompt')} hint={t('mkt.studio.prompt_hint')}>
						<textarea id="mkt-prompt" class="input min-h-24 resize-y" maxlength="2000" rows="3" bind:value={composer.prompt}></textarea>
					</Field>
					<fieldset>
						<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('mkt.studio.quality')}</legend>
						<div class="grid grid-cols-3 gap-1 rounded-xl bg-surface p-1">
							{#each QUALITIES as q (q)}
								<button type="button" aria-pressed={quality === q} onclick={() => (quality = q)} class={seg(quality === q)}>{t(`mkt.studio.quality.${q}`)}</button>
							{/each}
						</div>
						<p class="mt-1.5 text-sm text-slate">{t(`mkt.studio.quality.${quality}.hint`)}</p>
					</fieldset>
					<fieldset>
						<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('mkt.studio.size')}</legend>
						<div class="grid grid-cols-2 gap-1 rounded-xl bg-surface p-1">
							{#each SIZES as s (s.size)}
								<button type="button" aria-pressed={size === s.size} onclick={() => (size = s.size)} class={seg(size === s.size)}>{t(`mkt.studio.size.${s.key}`)}</button>
							{/each}
						</div>
					</fieldset>
					<div class="flex flex-wrap items-center gap-3">
						<button
							type="button"
							class="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-accent px-4 text-sm font-bold text-paper transition hover:bg-accent-500 disabled:opacity-60"
							disabled={making}
							onclick={makePicture}
						>
							{#if making}
								<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
							{:else}
								<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"
									><path d="M4 3a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2H4Zm2.5 3a1.5 1.5 0 1 1 0 3 1.5 1.5 0 0 1 0-3ZM4 15l3.6-4.5 2.4 3 3.2-4.2L16 15H4Z" /></svg
								>
							{/if}
							{making ? t('mkt.studio.making') : composer.image_url ? t('mkt.studio.make_again') : t('mkt.studio.make')}
						</button>
						<span class="text-sm text-slate">{t('mkt.write.credits')}</span>
					</div>
					{#if imageProblem}
						<div class="flex flex-col gap-2">
							<Notice kind={imageProblem.kind === 'other' ? 'danger' : 'warning'}>{imageProblem.message}</Notice>
							{#if imageProblem.kind === 'credits' && canCredits}<div><Button variant="secondary" href="/app/settings/credits">{t('mkt.top_up')}</Button></div>{/if}
						</div>
					{/if}
				</div>
			</div>

			<div class="flex min-w-0 flex-col gap-4">
				{#if making}
					<div class="flex flex-col gap-3 rounded-2xl bg-wash p-5" role="status" aria-live="polite">
						<div class="grid place-items-center rounded-xl bg-surface {size === '1024x1536' ? 'aspect-[2/3] max-h-[28rem]' : 'aspect-square'}">
							<span class="size-10 animate-spin rounded-full border-4 border-accent border-r-transparent" aria-hidden="true"></span>
						</div>
						<p class="font-bold">{t('mkt.studio.making_long')}</p>
						<div class="h-2 overflow-hidden rounded-full bg-surface" aria-hidden="true">
							<div class="h-full rounded-full bg-accent transition-[width] duration-1000 ease-linear" style="width: {progress}%"></div>
						</div>
						<p class="text-sm text-slate tabular">{t('mkt.studio.elapsed', { n: formatNumber(elapsed) })}</p>
					</div>
				{:else if composer.image_url}
					<img src={composer.image_url} alt={composer.prompt || t('mkt.studio.image_alt')} class="mx-auto h-auto w-full rounded-2xl bg-wash ring-1 ring-rule {size === '1024x1536' ? 'max-w-sm' : ''}" />
				{:else}
					<div class="grid aspect-square place-items-center rounded-2xl border-2 border-dashed border-rule-2 p-6 text-center text-sm text-slate">
						{t('mkt.studio.no_picture')}
					</div>
				{/if}

				{#if note}<Notice kind="success">{note}</Notice>{/if}
				{#if problem}<Notice kind="danger">{problem}</Notice>{/if}

				<div class="flex flex-wrap gap-2">
					<Button loading={saving} disabled={making} onclick={() => save(composer?.status === 'posted' ? 'posted' : 'draft')}>{t('mkt.studio.save')}</Button>
					<Button variant="secondary" disabled={!fullText} onclick={copy}>{copied ? t('common.copied') : t('mkt.studio.copy')}</Button>
					{#if composer.image_url && !making}
						<a
							href={composer.image_url}
							download="post-{composer.id ?? 'new'}.png"
							class="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-paper px-4 py-2 text-sm font-bold whitespace-nowrap text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition hover:bg-accent-100"
							>{t('mkt.studio.download')}</a
						>
					{/if}
					{#if composer.status !== 'posted'}
						<Button variant="secondary" disabled={saving || making} onclick={() => save('posted')}>{t('mkt.studio.mark_posted')}</Button>
					{/if}
				</div>
				<p class="text-xs text-slate">{t('mkt.studio.how_to_post')}</p>
			</div>
		</div>
	</section>
{/if}

<section aria-labelledby="mkt-studio-past">
	<h2 id="mkt-studio-past" class="mb-3 text-lg font-extrabold">{t('mkt.studio.past')}</h2>
	{#if status === 'loading' && !posts.length}
		<div class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4" aria-hidden="true">
			{#each [0, 1, 2, 3] as i (i)}<div class="aspect-square animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
		</div>
	{:else if status === 'error' && !posts.length}
		<LoadFailed message={loadProblem} onretry={() => ((status = 'loading'), load())} />
	{:else if !posts.length}
		<p class="rounded-2xl bg-paper p-6 text-center text-sm text-slate ring-1 ring-rule">{t('mkt.studio.past_empty')}</p>
	{:else}
		<ul class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
			{#each posts as p (p.id)}
				<li class="min-w-0">
					<button
						type="button"
						class="flex w-full flex-col overflow-hidden rounded-2xl bg-paper text-left ring-1 transition hover:ring-rule-2 {composer?.id === p.id ? 'ring-2 ring-ink' : 'ring-rule'}"
						onclick={() => openPost(p)}
					>
						{#if p.image_url}
							<img src={p.image_url} alt="" loading="lazy" class="aspect-square w-full bg-wash object-cover" />
						{:else}
							<span class="grid aspect-square w-full place-items-center bg-wash p-3 text-xs text-slate">{t('mkt.studio.no_picture_short')}</span>
						{/if}
						<span class="flex flex-col gap-1 p-3">
							<span class="text-xs font-bold {p.status === 'posted' ? 'text-success' : 'text-warning'}">
								{p.status === 'posted' ? (p.posted_at ? t('mkt.studio.posted_on', { date: dateLabel(p.posted_at) }) : t('mkt.studio.status.posted')) : t('mkt.studio.status.draft')}
							</span>
							<span class="line-clamp-2 text-sm [overflow-wrap:anywhere]">{p.caption}</span>
						</span>
					</button>
				</li>
			{/each}
		</ul>
	{/if}
</section>
