<script lang="ts">
	import { has, t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { list, obj, str, type ActionCard, type CardState } from '../types.ts';
	import Decide from './Decide.svelte';
	import Frame from './Frame.svelte';

	// Anything else Vidhura can do in the app (leave, suppliers, prices, offers...), through the screens' own API:
	// what will change, as label and value, and whether it sends someone a message. It happens only on a yes.
	let { card, state, ondecide, onclose }: { card: ActionCard; state: CardState; ondecide: (answer: 'yes' | 'no') => void; onclose?: () => void } = $props();

	const action = $derived(card.action);
	const p = $derived(obj(action.params));
	const rows = $derived(
		list(p.rows)
			.map((r) => ({ key: str(r.key), label: str(r.label), value: str(r.value) }))
			.filter((r) => r.value)
	);
	const sends = $derived(str(p.sends_messages));
	const to = $derived(str(p.recipients));
	const sendsLine = $derived(
		!sends ? '' : !to ? t('focus.op.sends_any') : t(has(`focus.op.sends.${sends}`) ? `focus.op.sends.${sends}` : 'focus.op.sends.message', { to })
	);

	const label = (key: string, fallback: string) => tFirst([`focus.op.field.${key}`], fallback);
	const shown = (value: string) => (value === 'Yes' ? t('focus.yes') : value === 'No' ? t('focus.no') : value);
</script>

<Frame title={str(p.title) || t('focus.v.action')} {onclose} urgent={action.status === 'pending'}>
	<p class="text-lg leading-snug font-medium text-white">{action.summary}</p>
	{#if rows.length}
		<dl class="mt-3 divide-y divide-white/[0.06]">
			{#each rows as r (r.key)}
				<div class="flex items-baseline justify-between gap-4 py-2">
					<dt class="shrink-0 text-[0.8125rem] text-[var(--focus-mute)]">{label(r.key, r.label)}</dt>
					<dd class="min-w-0 text-right text-[0.9375rem] break-words text-white">{shown(r.value)}</dd>
				</div>
			{/each}
		</dl>
	{/if}
	{#if sendsLine}
		<p class="mt-3 flex items-start gap-2 text-sm font-medium text-[var(--focus-gold)]">
			<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
				><path d="M3.5 5.5h13v8h-7l-3.5 3v-3h-2.5z" /></svg
			>
			<span>{sendsLine}</span>
		</p>
	{/if}
	{#if p.money === true && action.status === 'pending'}
		<p class="mt-2 text-sm text-[var(--focus-amber)]">{t('focus.op.money')}</p>
	{/if}
	{#if action.status === 'pending'}
		<Decide {state} {ondecide} />
	{:else}
		<p class="mt-3 flex items-center gap-2 text-sm font-medium {action.status === 'done' ? 'text-[var(--focus-amber)]' : 'text-[var(--focus-mute)]'}">
			<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
				>{#if action.status === 'done'}<path d="m5 10.5 3.2 3L15 6.5" />{:else}<path d="M6 6l8 8M14 6l-8 8" />{/if}</svg
			>
			{t(`focus.action.${action.status === 'done' ? 'done' : action.status === 'cancelled' ? 'cancelled' : 'failed'}`)}
		</p>
		{#if action.status === 'failed' && action.result}
			<p class="mt-2 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{action.result}</p>
		{:else if state.error}
			<p class="mt-2 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{state.error}</p>
		{/if}
	{/if}
</Frame>
