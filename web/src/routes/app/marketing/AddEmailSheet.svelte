<script lang="ts">
	import { tick } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { run, type Contact } from './marketing.ts';

	// Add one email by hand (POST /marketing/contacts/), for someone who gave it at the counter or by phone. Adding an
	// email that is already on the list fills in what was missing and keeps the rest.
	let { open = $bindable(false), onadded }: { open?: boolean; onadded: (contact: Contact) => void } = $props();

	let email = $state('');
	let name = $state('');
	let optedIn = $state(true);
	let fields = $state<FieldErrors>({});
	let problem = $state('');
	let saving = $state(false);

	$effect(() => {
		if (!open) return;
		email = '';
		name = '';
		optedIn = true;
		fields = {};
		problem = '';
		tick().then(() => document.getElementById('mkt-add-email')?.focus());
	});

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const clean = email.trim().toLowerCase();
		fields = {};
		if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean)) {
			fields = { email: t('mkt.email.add.bad') };
			return;
		}
		saving = true;
		problem = '';
		const res = await run(api.POST('/api/marketing/contacts/', { body: { email: clean, name: name.trim(), opted_in: optedIn } }));
		saving = false;
		if (!res.data) {
			fields = res.problem.fields;
			problem = res.problem.message || (Object.keys(fields).length ? '' : t('common.error'));
			return;
		}
		onadded(res.data);
		open = false;
	}
</script>

<Sheet bind:open title={t('mkt.email.add.title')}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
		<Field id="mkt-add-email" label={t('mkt.email.add.email')} error={fields.email}>
			<input
				id="mkt-add-email"
				type="email"
				inputmode="email"
				autocomplete="off"
				autocapitalize="off"
				spellcheck="false"
				class="input"
				maxlength="254"
				bind:value={email}
				aria-invalid={fields.email ? 'true' : undefined}
			/>
		</Field>
		<Field id="mkt-add-name" label={t('mkt.email.add.name')} optional={t('common.optional')} hint={t('mkt.email.add.name_hint')} error={fields.name}>
			<input id="mkt-add-name" class="input" maxlength="120" autocomplete="off" bind:value={name} />
		</Field>
		<label class="flex min-h-11 items-start gap-3 rounded-xl bg-wash p-3">
			<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={optedIn} />
			<span>
				<span class="block font-semibold">{t('mkt.email.add.yes')}</span>
				<span class="block text-sm text-slate">{t('mkt.email.add.yes_hint')}</span>
			</span>
		</label>
		<div class="flex flex-wrap justify-end gap-2">
			<Button variant="ghost" class="min-h-11" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" class="min-h-11" loading={saving}>{t('mkt.email.add')}</Button>
		</div>
	</form>
</Sheet>
