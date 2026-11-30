<script lang="ts">
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	// The state for GST: the states most of our shops are in as chips, and every other state one tap away.
	type State = components['schemas']['StateOut'];
	let { states, value = $bindable(''), error = '' }: { states: State[]; value?: string; error?: string } = $props();

	/** Karnataka, Tamil Nadu, Telangana, Andhra Pradesh, Kerala, Maharashtra, Delhi (GST state codes). */
	const COMMON = ['29', '33', '36', '37', '32', '27', '07'];
	const common = $derived(COMMON.map((code) => states.find((s) => s.code === code)).filter((s): s is State => !!s));
	let other = $state(false);
	const showList = $derived(other || (!!value && states.length > 0 && !COMMON.includes(value)));
</script>

<fieldset class="flex flex-col gap-2">
	<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('onboarding.state')}</legend>
	<div class="flex flex-wrap gap-2">
		{#each common as s (s.code)}
			{@const on = value === s.code}
			<button
				type="button"
				class="min-h-11 rounded-full px-4 text-sm font-medium transition {on
					? 'bg-ink text-paper shadow-sm'
					: 'bg-paper text-ink-2 ring-1 ring-rule-2 hover:bg-wash hover:text-ink'}"
				aria-pressed={on}
				onclick={() => ((value = s.code), (other = false))}>{s.name}</button
			>
		{/each}
		<button
			type="button"
			class="min-h-11 rounded-full px-4 text-sm font-medium transition {showList
				? 'bg-ink text-paper shadow-sm'
				: 'bg-paper text-ink-2 ring-1 ring-rule-2 hover:bg-wash hover:text-ink'}"
			aria-pressed={showList}
			onclick={() => (other = true)}>{t('onb.state.other')}</button
		>
	</div>
	{#if showList}
		<label class="sr-only" for="state">{t('onboarding.choose_state')}</label>
		<select id="state" class="input mt-1 h-12 text-base" bind:value aria-invalid={error ? 'true' : undefined}>
			<option value="" disabled>{t('onboarding.choose_state')}</option>
			{#each states as s (s.code)}<option value={s.code}>{s.name}</option>{/each}
		</select>
	{/if}
	{#if error}<p class="text-sm text-danger" role="alert">{error}</p>{/if}
</fieldset>
