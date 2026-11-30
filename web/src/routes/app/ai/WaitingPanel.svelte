<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import DraftCard from './DraftCard.svelte';
	import { desk, kindLabel, type Card } from './drafts.svelte.ts';

	// Everything Vidhura prepared that isn't approved yet (from this chat or earlier ones), in a short list. Tapping one
	// opens it to check and approve; "Approve all" saves every one this person may add.
	const SHOW = 8;
	const list = $derived(desk.waiting);
	const approvable = $derived(list.filter((c) => c.allowed));
	let sheetOpen = $state(false);
	let showAll = $state(false);
	let current = $state.raw<Card | null>(null);

	function openCard(c: Card) {
		current = c;
		sheetOpen = true;
	}
</script>

{#if list.length}
	<section id="waiting" class="scroll-mt-24 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="waiting-title">
		<div class="mb-2 flex flex-wrap items-center justify-between gap-2">
			<h2 id="waiting-title" class="flex items-center gap-2 font-extrabold">
				{t('add.waiting')}
				<span class="rounded-full bg-accent px-2 py-0.5 text-xs font-bold text-paper tabular">{formatNumber(list.length)}</span>
			</h2>
			{#if approvable.length > 1}
				<Button variant="secondary" class="min-h-11" loading={desk.approvingAll} onclick={() => desk.approveAll(approvable)}>
					{t('add.approve_all_n', { n: formatNumber(approvable.length) })}
				</Button>
			{/if}
		</div>
		<ul class="-mx-1 flex flex-col">
			{#each showAll ? list : list.slice(0, SHOW) as c (c.id)}
				<li>
					<button type="button" class="flex min-h-11 w-full items-center gap-2.5 rounded-lg px-1 py-2 text-left hover:bg-wash" onclick={() => openCard(c)}>
						<span class="shrink-0 rounded-md bg-surface px-1.5 py-0.5 text-[0.6875rem] font-bold text-ink-2">{kindLabel(c.draft.kind, c.draft.kind_label)}</span>
						<span class="min-w-0 flex-1 truncate text-sm font-semibold">{c.title}</span>
						{#if c.problem}<span class="shrink-0 text-xs font-bold text-danger">{t('add.needs_fix')}</span>{/if}
						<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
							><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.27 5.27a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
						>
					</button>
				</li>
			{/each}
		</ul>
		{#if list.length > SHOW && !showAll}
			<button type="button" class="mt-1 min-h-11 text-sm font-bold text-ink-2 underline underline-offset-4" onclick={() => (showAll = true)}>
				{t('add.more', { n: formatNumber(list.length - SHOW) })}
			</button>
		{/if}
		{#if desk.message}<p class="mt-2 text-sm font-semibold text-ink-2" role="status">{desk.message}</p>{/if}
	</section>
{/if}

<Sheet bind:open={sheetOpen} title={current ? kindLabel(current.draft.kind, current.draft.kind_label) : t('add.waiting')}>
	{#if current}
		<ul class="-mx-1 flex flex-col">
			<DraftCard card={current} options={desk.options} place="s" />
		</ul>
	{/if}
</Sheet>
