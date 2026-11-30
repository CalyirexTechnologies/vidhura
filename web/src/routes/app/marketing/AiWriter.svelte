<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { aiProblem, hashtagText, langOption, run, WRITE_LANGS, type AiProblem, type Channel, type Draft } from './marketing.ts';

	// "Write with AI": a goal and a language in, three drafts out (POST /marketing/write/). Nothing is saved or sent;
	// choosing a draft hands it to the caller to edit.
	let {
		channel,
		audience = '',
		offer = null,
		goal = $bindable(''),
		chosen = -1,
		onpick
	}: {
		channel: Channel;
		audience?: string;
		offer?: string | null;
		goal?: string;
		/** Index of the draft in use, to mark it. */
		chosen?: number;
		onpick: (draft: Draft, index: number) => void;
	} = $props();

	const canCredits = $derived(app.can('business.credits.view'));
	const ids = $props.id();

	let language = $state(WRITE_LANGS.some((l) => l.code === i18n.lang) ? i18n.lang : 'en');
	let drafts = $state<Draft[]>([]);
	let writing = $state(false);
	let problem = $state<AiProblem | null>(null);

	async function write() {
		writing = true;
		problem = null;
		const res = await run(api.POST('/api/marketing/write/', { body: { goal: goal.trim(), channel, audience, offer: offer || null, language } }));
		writing = false;
		const list = (res.data as unknown as { drafts?: Draft[] } | null)?.drafts;
		if (list?.length) {
			drafts = list.map((d) => ({ text: d.text ?? '', hashtags: d.hashtags ?? [], image_idea: d.image_idea ?? '' }));
			return;
		}
		problem = res.data ? { kind: 'other', message: t('mkt.write.none') } : aiProblem(res);
	}
</script>

<div class="flex flex-col gap-4">
	<div class="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_14rem]">
		<Field id="{ids}-goal" label={t('mkt.write.goal')} hint={channel === 'instagram' ? t('mkt.write.goal_hint_post') : t('mkt.write.goal_hint')}>
			<textarea id="{ids}-goal" class="input min-h-20 resize-y" maxlength="300" rows="2" bind:value={goal}></textarea>
		</Field>
		<Field id="{ids}-lang" label={t('mkt.write.language')}>
			<select id="{ids}-lang" class="input" bind:value={language}>
				{#each WRITE_LANGS as l (l.code)}<option value={l.code}>{langOption(l.code)}</option>{/each}
			</select>
		</Field>
	</div>

	<div class="flex flex-wrap items-center gap-3">
		<button
			type="button"
			class="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-accent px-4 text-sm font-bold text-paper transition hover:bg-accent-500 disabled:opacity-60"
			disabled={writing}
			onclick={write}
		>
			{#if writing}
				<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
			{:else}
				<svg viewBox="0 0 24 24" class="size-5" fill="currentColor" aria-hidden="true"
					><path d="M10 2.5l1.6 4.4 4.4 1.6-4.4 1.6L10 14.5l-1.6-4.4L4 8.5l4.4-1.6L10 2.5Zm8 9l.95 2.55 2.55.95-2.55.95L18 19.5l-.95-2.55-2.55-.95 2.55-.95L18 11.5Z" /></svg
				>
			{/if}
			{writing ? t('mkt.write.writing') : drafts.length ? t('mkt.write.again') : t('mkt.write.go')}
		</button>
		<span class="text-sm text-slate">{t('mkt.write.credits')}</span>
	</div>

	{#if problem}
		<div class="flex flex-col gap-2">
			<Notice kind={problem.kind === 'other' ? 'danger' : 'warning'}>{problem.message}</Notice>
			{#if problem.kind === 'credits' && canCredits}<div><Button variant="secondary" href="/app/settings/credits">{t('mkt.top_up')}</Button></div>{/if}
		</div>
	{/if}

	{#if drafts.length}
		<ul class="grid grid-cols-1 gap-3 lg:grid-cols-3" aria-label={t('mkt.write.drafts')} aria-busy={writing}>
			{#each drafts as d, i (i)}
				<li class="flex min-w-0 flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 transition {chosen === i ? 'ring-2 ring-ink' : 'ring-rule'} {writing ? 'opacity-60' : ''}">
					<p class="eyebrow">{t('mkt.write.draft_n', { n: i + 1 })}</p>
					<p class="text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">{d.text}</p>
					{#if d.hashtags.length}<p class="text-sm font-semibold text-info [overflow-wrap:anywhere]">{hashtagText(d.hashtags)}</p>{/if}
					{#if d.image_idea}
						<p class="rounded-xl bg-wash p-3 text-xs text-ink-2"><span class="font-bold">{t('mkt.write.picture_idea')}</span> {d.image_idea}</p>
					{/if}
					<div class="mt-auto">
						<Button variant={chosen === i ? 'primary' : 'secondary'} onclick={() => onpick(d, i)}>{chosen === i ? t('mkt.write.in_use') : t('mkt.write.use')}</Button>
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</div>
