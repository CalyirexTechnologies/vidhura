<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { choiceLabel, refChoices, type Options, type Spec } from './drafts.svelte.ts';
	import RefPicker from './RefPicker.svelte';

	// The input for one field, by its type. Text-like inputs store on blur; pick-lists and dates when they change.
	let {
		id,
		spec,
		value = $bindable(''),
		options,
		invalid = false,
		disabled = false,
		compact = false,
		onedit,
		oncommit
	}: {
		id: string;
		spec: Spec;
		value?: string;
		options: Options;
		invalid?: boolean;
		disabled?: boolean;
		/** Inside a line: tighter padding. */
		compact?: boolean;
		onedit: () => void;
		oncommit: () => void;
	} = $props();

	const ref = $derived(spec.type.startsWith('ref:') ? spec.type.slice(4) : '');
	const choices = $derived(ref ? refChoices(ref, options) : []);
	const aria = $derived(invalid ? 'true' : undefined);
	const pad = $derived(compact ? 'px-2.5' : '');

	function changed() {
		onedit();
		oncommit();
	}
</script>

{#if ref}
	<RefPicker {id} bind:value {choices} required={spec.required} {invalid} {disabled} onchange={changed} />
{:else if spec.type === 'money'}
	<div class="relative">
		<span class="pointer-events-none absolute inset-y-0 left-0 grid w-7 place-items-center pl-1 text-slate" aria-hidden="true">₹</span>
		<input {id} class="input pl-7 tabular" inputmode="decimal" autocomplete="off" aria-invalid={aria} {disabled} bind:value oninput={onedit} onblur={oncommit} />
	</div>
{:else if spec.type === 'number'}
	<input {id} class="input tabular {pad}" inputmode="decimal" autocomplete="off" aria-invalid={aria} {disabled} bind:value oninput={onedit} onblur={oncommit} />
{:else if spec.type === 'date'}
	<input {id} type="date" class="input tabular" aria-invalid={aria} {disabled} bind:value onchange={changed} />
{:else if spec.type === 'datetime'}
	<input {id} type="datetime-local" class="input tabular" aria-invalid={aria} {disabled} bind:value onchange={changed} />
{:else if spec.type === 'select'}
	<select {id} class="input" aria-invalid={aria} {disabled} bind:value onchange={changed}>
		<option value="" disabled={spec.required}>{spec.required ? t('add.choose') : t('add.none_choice')}</option>
		{#each spec.choices as c (c)}<option value={c}>{choiceLabel(spec, c)}</option>{/each}
	</select>
{:else if spec.type === 'phone'}
	<input {id} type="tel" class="input tabular" inputmode="tel" autocomplete="off" maxlength="20" aria-invalid={aria} {disabled} bind:value oninput={onedit} onblur={oncommit} />
{:else}
	<input {id} class="input {pad}" autocomplete="off" maxlength="300" aria-invalid={aria} {disabled} bind:value oninput={onedit} onblur={oncommit} />
{/if}
