<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	// Asks why before cancelling or not approving an expense. `onconfirm` returns an error to show, or ''.
	let {
		open = $bindable(false),
		title,
		summary = '',
		label,
		hint = '',
		required = false,
		confirm,
		onconfirm
	}: {
		open?: boolean;
		title: string;
		summary?: string;
		label: string;
		hint?: string;
		required?: boolean;
		confirm: string;
		onconfirm: (reason: string) => Promise<string>;
	} = $props();

	let reason = $state('');
	let error = $state('');
	let busy = $state(false);

	$effect(() => {
		if (open) {
			reason = '';
			error = '';
		}
	});

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (required && !reason.trim()) {
			error = t('money.reason_needed');
			return;
		}
		busy = true;
		error = await onconfirm(reason.trim());
		busy = false;
		if (!error) open = false;
	}
</script>

<Sheet bind:open {title}>
	<form class="flex flex-col gap-4" onsubmit={submit} novalidate>
		{#if summary}<p class="rounded-xl bg-wash px-3 py-2 text-sm font-semibold">{summary}</p>{/if}
		{#if error}<Notice kind="danger">{error}</Notice>{/if}
		<Field id="money-reason" {label} {hint} optional={required ? '' : t('common.optional')}>
			<textarea id="money-reason" class="input" rows="2" maxlength="200" bind:value={reason} required={required}></textarea>
		</Field>
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('money.keep')}</Button>
			<Button type="submit" variant="danger" loading={busy}>{confirm}</Button>
		</div>
	</form>
</Sheet>
