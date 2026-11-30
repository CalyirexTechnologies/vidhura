<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { str, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// The job under way ("Bill to payment"): its steps in order, the done ones ticked and the current one lit, and the
	// one reminder Vidhura has for when it ends. `compact` is the slim strip above the card in front.
	let { data, onclose, compact = false }: { data: Data; onclose?: () => void; compact?: boolean } = $props();

	const steps = $derived((Array.isArray(data.steps) ? data.steps : []).map(String));
	const done = $derived(new Set((Array.isArray(data.done_steps) ? data.done_steps : []).map(String)));
	const status = $derived(str(data.status));
	const current = $derived(status === 'active' || status === 'paused' ? str(data.step) : '');
	const kind = $derived(str(data.kind));
	const title = $derived(kind ? t(`focus.wf.kind.${kind}`) : t('focus.v.workflow'));
	const note = $derived(status === 'paused' ? t('focus.wf.paused') : status === 'done' ? t('focus.wf.done') : status === 'cancelled' ? t('focus.wf.cancelled') : '');
	const reminder = $derived(str(data.reminder));
</script>

{#snippet chips()}
	{#if steps.length}
		<ol class="flex flex-wrap gap-1.5" aria-label={title}>
			{#each steps as step (step)}
				{@const isDone = done.has(step) || status === 'done'}
				{@const isNow = step === current}
				<li
					class="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium {isNow
						? 'bg-[var(--focus-hot)] text-white'
						: isDone
							? 'bg-white/[0.08] text-[var(--focus-ink-2)]'
							: 'bg-white/[0.03] text-[var(--focus-mute)] ring-1 ring-white/10 ring-inset'}"
					aria-current={isNow ? 'step' : undefined}
				>
					{#if isDone && !isNow}
						<svg viewBox="0 0 24 24" class="size-3" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
							><path d="M5 12.5l4.5 4.5L19 7.5" /></svg
						>
					{/if}
					{t(`focus.wf.step.${step}`)}
				</li>
			{/each}
		</ol>
	{/if}
	{#if reminder}
		<p class="{steps.length ? 'mt-2.5' : ''} inline-flex max-w-full items-start gap-2 rounded-2xl bg-[var(--focus-amber)]/10 px-3 py-2 text-[0.8125rem] leading-snug text-[var(--focus-ink-2)]">
			<span class="shrink-0 font-semibold text-[var(--focus-amber)]">{t('focus.wf.by_the_way')}</span>
			<span class="min-w-0">{reminder}</span>
		</p>
	{/if}
{/snippet}

{#if compact}
	<div class="mb-3" aria-label={title}>
		{#if steps.length}
			<p class="mb-1.5 text-[0.75rem] font-medium tracking-wide text-[var(--focus-mute)]">{title}{note ? ` · ${note}` : ''}</p>
		{/if}
		{@render chips()}
	</div>
{:else}
	<Frame {title} {note} {onclose}>
		{@render chips()}
	</Frame>
{/if}
