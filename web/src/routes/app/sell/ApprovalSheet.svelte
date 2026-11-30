<script lang="ts">
	// A manager approves a discount above the cashier's limit by typing their PIN on this device.
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, problem } from './helpers.ts';

	type Approver = components['schemas']['ApproverOut'];
	type Approval = components['schemas']['ApprovalInRequest'];

	let {
		open = $bindable(false),
		verify
	}: {
		open?: boolean;
		/** Checks the PIN with the server; returns an error message, or '' when approved. */
		verify: (approval: Approval) => Promise<string>;
	} = $props();

	let approvers = $state<Approver[]>([]);
	let loading = $state(false);
	let loadError = $state('');
	let member = $state('');
	let pin = $state('');
	let error = $state('');
	let busy = $state(false);

	async function load() {
		loading = true;
		loadError = '';
		pin = '';
		error = '';
		const res = await call(api.GET('/api/sales/approvers/'));
		loading = false;
		if (!res.data) {
			loadError = problem(res);
			return;
		}
		approvers = res.data;
		if (!approvers.some((a) => a.id === member)) member = approvers.length === 1 ? approvers[0].id : '';
	}

	$effect(() => {
		if (open) untrack(load);
	});

	function press(digit: string) {
		if (pin.length < 6) pin += digit;
		error = '';
	}

	async function submit(event?: SubmitEvent) {
		event?.preventDefault();
		if (!member || pin.length < 4 || busy) return;
		busy = true;
		error = await verify({ member_id: member, pin });
		busy = false;
		if (error) pin = '';
	}

	const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9'];
	const key = 'grid min-h-14 place-items-center rounded-xl bg-paper text-xl font-extrabold tabular ring-1 ring-rule-2 transition hover:bg-wash active:bg-surface';
</script>

<Sheet bind:open title={t('sell.approval.title')}>
	<form class="flex flex-col gap-4" onsubmit={submit}>
		<p class="text-slate">{t('sell.approval.intro')}</p>

		{#if loading}
			<p class="text-slate">{t('common.loading')}</p>
		{:else if loadError}
			<Notice kind="danger">{loadError}</Notice>
			<Button variant="secondary" class="self-start" onclick={load}>{t('common.retry')}</Button>
		{:else if !approvers.length}
			<Notice kind="warning">{t('sell.approval.none')}</Notice>
		{:else}
			<fieldset class="flex flex-col gap-2">
				<legend class="mb-2 text-sm font-semibold text-ink-2">{t('sell.approval.who')}</legend>
				{#each approvers as a (a.id)}
					<label
						class="flex min-h-12 cursor-pointer items-center justify-between gap-3 rounded-xl px-4 py-2 ring-1 transition {member === a.id ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-wash'}"
					>
						<span class="flex items-center gap-3">
							<input type="radio" name="approver" value={a.id} class="sr-only" bind:group={member} onchange={() => (error = '')} />
							<span class="font-bold">{a.name}</span>
						</span>
						<span class="text-sm {member === a.id ? 'text-on-dark-2' : 'text-slate'}">{a.role}</span>
					</label>
				{/each}
			</fieldset>

			<label class="flex flex-col gap-1.5">
				<span class="text-sm font-semibold text-ink-2">{t('sell.approval.pin')}</span>
				<input
					type="password"
					inputmode="numeric"
					autocomplete="off"
					maxlength="6"
					class="input text-center text-2xl tracking-[0.5em] tabular"
					value={pin}
					oninput={(e) => {
						pin = e.currentTarget.value.replace(/\D/g, '').slice(0, 6);
						e.currentTarget.value = pin;
						error = '';
					}}
				/>
			</label>

			<div class="grid grid-cols-3 gap-2" aria-label={t('sell.approval.pad')} role="group">
				{#each KEYS as d (d)}
					<button type="button" class={key} onclick={() => press(d)}>{d}</button>
				{/each}
				<button type="button" class="{key} !text-sm" onclick={() => ((pin = ''), (error = ''))}>{t('sell.approval.clear')}</button>
				<button type="button" class={key} onclick={() => press('0')}>0</button>
				<button type="button" class={key} aria-label={t('sell.approval.backspace')} onclick={() => (pin = pin.slice(0, -1))}>
					<svg viewBox="0 0 20 20" class="size-6" fill="currentColor" aria-hidden="true"
						><path
							d="M7.3 4.3A1 1 0 0 1 8 4h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H8a1 1 0 0 1-.7-.3l-5-5a1 1 0 0 1 0-1.4l5-5Zm3.4 3a.75.75 0 0 0-1.06 1.06L11.28 10l-1.64 1.64a.75.75 0 1 0 1.06 1.06l1.64-1.64 1.64 1.64a.75.75 0 1 0 1.06-1.06L13.4 10l1.64-1.64a.75.75 0 0 0-1.06-1.06l-1.64 1.64-1.64-1.64Z"
						/></svg
					>
				</button>
			</div>

			{#if error}<Notice kind="danger">{error}</Notice>{/if}

			<div class="flex justify-end gap-2">
				<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
				<Button type="submit" class="min-h-12 flex-1 text-base sm:flex-none" disabled={!member || pin.length < 4} loading={busy}>{t('sell.approval.approve')}</Button>
			</div>
		{/if}
	</form>
</Sheet>
