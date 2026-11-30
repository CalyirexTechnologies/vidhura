<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { ActionCard, CardState } from '../types.ts';
	import Decide from './Decide.svelte';
	import Frame from './Frame.svelte';

	// Something Vidhura offered to do (mark sold out, a table's status, an idea, a task, a stock order).
	let { card, state, ondecide, onclose }: { card: ActionCard; state: CardState; ondecide: (answer: 'yes' | 'no') => void; onclose?: () => void } = $props();

	const action = $derived(card.action);
	const KIND_KEYS = ['sold_out', 'table_status', 'apply_proposal', 'add_task', 'draft_po', 'open_screen'];
	const kindLabel = $derived(KIND_KEYS.includes(action.kind) ? t(`focus.action.kind.${action.kind}`) : t('focus.v.action'));
</script>

<Frame title={kindLabel} {onclose} urgent={action.status === 'pending'}>
	<p class="text-lg leading-snug font-medium text-white">{action.status === 'done' && action.result ? action.result : action.summary}</p>
	{#if action.status === 'pending'}
		<Decide {state} {ondecide} />
	{:else}
		<p class="mt-3 flex items-center gap-2 text-sm font-medium {action.status === 'done' ? 'text-[var(--focus-amber)]' : 'text-[var(--focus-mute)]'}">
			<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
				>{#if action.status === 'done'}<path d="m5 10.5 3.2 3L15 6.5" />{:else}<path d="M6 6l8 8M14 6l-8 8" />{/if}</svg
			>
			{t(`focus.action.${action.status === 'done' ? 'done' : action.status === 'cancelled' ? 'cancelled' : 'failed'}`)}
		</p>
		{#if state.error}<p class="mt-2 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{state.error}</p>{/if}
	{/if}
</Frame>
