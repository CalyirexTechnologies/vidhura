<script lang="ts">
	import { onMount } from 'svelte';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import DraftCard from './DraftCard.svelte';
	import { desk, type Card } from './drafts.svelte.ts';

	// The drafts one reply brought, right in the conversation: each one editable, with Approve and Discard, and
	// "Approve all" when there are several. Drafts made by the chat arrive as ids, so their cards are fetched here.
	let { ids, review }: { ids: string[]; review: string } = $props();

	const batch = $derived.by(() => {
		try {
			return new URL(review, 'http://app').searchParams.get('batch') ?? '';
		} catch {
			return '';
		}
	});
	const cards = $derived(ids.map((id) => desk.card(id)).filter((c): c is Card => !!c));
	const missing = $derived(cards.length < ids.length);
	const approvable = $derived(cards.filter((c) => c.pending && c.allowed));
	let fetching = $state(false);

	onMount(async () => {
		if (!missing || !batch) return;
		fetching = true;
		await desk.batch(batch);
		fetching = false;
	});
</script>

<div class="flex w-full flex-col gap-3">
	{#if missing && fetching}
		<div class="h-28 animate-pulse rounded-2xl bg-paper ring-1 ring-rule" aria-hidden="true"></div>
	{/if}
	{#if cards.length}
		<ul class="flex flex-col gap-3">
			{#each cards as card (card.id)}
				<DraftCard {card} options={desk.options} />
			{/each}
		</ul>
	{/if}
	{#if approvable.length > 1}
		<div class="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-ink px-3 py-2.5 text-paper">
			<p class="text-sm font-semibold">{t('add.n_waiting', { n: formatNumber(approvable.length) })}</p>
			<button
				type="button"
				class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 text-sm font-bold text-ink hover:bg-accent-100 disabled:opacity-60"
				disabled={desk.approvingAll}
				onclick={() => desk.approveAll(approvable)}
			>
				{#if desk.approvingAll}<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
				{t('add.approve_all_n', { n: formatNumber(approvable.length) })}
			</button>
		</div>
	{/if}
	{#if missing && !fetching && !cards.length}
		<p class="text-sm text-slate">{t('add.err.load')} <Button variant="ghost" class="min-h-11" onclick={() => desk.batch(batch)}>{t('common.retry')}</Button></p>
	{/if}
</div>
