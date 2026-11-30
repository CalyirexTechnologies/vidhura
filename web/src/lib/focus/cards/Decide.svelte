<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { CardState } from '../types.ts';

	// Big Yes and No, for when Vidhura has asked. Saying it works too; these are for a tap.
	let {
		state,
		ondecide,
		yes = t('focus.yes'),
		no = t('focus.no')
	}: { state: CardState; ondecide: (answer: 'yes' | 'no') => void; yes?: string; no?: string } = $props();
</script>

<div class="mt-4">
	<p class="mb-2.5 flex items-center gap-2 text-[0.8125rem] font-medium text-[var(--focus-gold)]">
		<span class="relative flex size-2" aria-hidden="true">
			<span class="absolute inline-flex size-full animate-ping rounded-full bg-[var(--focus-gold)] opacity-60"></span>
			<span class="relative inline-flex size-2 rounded-full bg-[var(--focus-gold)]"></span>
		</span>
		{t('focus.say_yes_no')}
	</p>
	<div class="grid grid-cols-2 gap-2.5">
		<button class="focus-yes" disabled={!!state.busy} onclick={() => ondecide('yes')}>
			{#if state.busy === 'yes'}<span class="focus-spin" aria-hidden="true"></span>{/if}
			{yes}
		</button>
		<button class="focus-no" disabled={!!state.busy} onclick={() => ondecide('no')}>
			{#if state.busy === 'no'}<span class="focus-spin" aria-hidden="true"></span>{/if}
			{no}
		</button>
	</div>
	{#if state.error}<p class="mt-2.5 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{state.error}</p>{/if}
</div>
