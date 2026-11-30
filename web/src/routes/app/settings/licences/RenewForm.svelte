<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { call, problemText } from '../../todo/todo.ts';
	import { addDays, dateLabel, documentForm, leftLabel, licenceName, todayKey, validTill, type Licence } from './licences.ts';

	// "Renewed": the new expiry date (suggested from the usual validity), a new number if it changed, and the new
	// certificate. Saving closes the renewal on To-do.
	let { licence, months, onrenewed, oncancel }: { licence: Licence; months: number | null; onrenewed: (l: Licence) => void; oncancel: () => void } =
		$props();

	const first = untrack(() => licence);
	const today = todayKey();
	// The server takes a date after today and after the current expiry.
	const earliest = addDays(first.expires_on && first.expires_on > today ? first.expires_on : today, 1);
	// The new period runs from the old expiry date (or from today when it has already lapsed).
	const start = first.expires_on && first.expires_on >= today ? addDays(first.expires_on, 1) : today;
	let expires = $state(untrack(() => (months ? validTill(start, months) : '')));
	let issued = $state(today);
	let number = $state('');
	let file = $state<File | null>(null);
	let saving = $state(false);
	let error = $state('');

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		saving = true;
		error = '';
		const res = await call(
			api.POST('/api/licences/{id}/renew/', {
				params: { path: { id: first.id } },
				body: { expires_on: expires, issued_on: issued || null, number: number.trim() }
			})
		);
		if (!res.data) {
			saving = false;
			error = problemText(res);
			return;
		}
		let renewed = res.data;
		if (file) {
			const up = await call(
				api.POST('/api/licences/{id}/document/', {
					params: { path: { id: first.id } },
					body: { document: '' },
					bodySerializer: () => documentForm(file as File)
				})
			);
			if (up.data) renewed = up.data;
		}
		saving = false;
		onrenewed(renewed);
	}
</script>

<form class="flex flex-col gap-4" onsubmit={submit}>
	<div class="rounded-xl bg-wash px-4 py-3">
		<p class="font-bold">{licenceName(first)}</p>
		<p class="text-sm text-slate">
			{first.location_name || t('lic.whole_business')}{first.number ? ` · ${first.number}` : ''}
		</p>
		<p class="mt-1 text-sm text-ink-2">
			{t('lic.current_expiry')}: <span class="font-semibold">{dateLabel(first.expires_on)}</span> · {leftLabel(first.days_left)}
		</p>
	</div>
	<p class="text-sm text-slate">{t('lic.renew_intro')}</p>
	{#if error}<Notice kind="danger">{error}</Notice>{/if}

	<div class="grid grid-cols-2 gap-3">
		<Field id="renew-expires" label={t('lic.new_expiry')}>
			<input id="renew-expires" type="date" class="input" bind:value={expires} required min={earliest} />
		</Field>
		<Field id="renew-issued" label={t('lic.field.issued_on')}>
			<input id="renew-issued" type="date" class="input" bind:value={issued} max={today} />
		</Field>
	</div>
	<Field id="renew-number" label={t('lic.new_number')} hint={t('lic.new_number_hint')} optional={t('common.optional')}>
		<input id="renew-number" class="input" bind:value={number} maxlength="60" autocomplete="off" placeholder={first.number} />
	</Field>
	<div class="flex flex-col gap-1.5">
		<span class="text-sm font-semibold text-ink-2">{t('lic.field.document')} <span class="font-normal text-slate">({t('common.optional')})</span></span>
		<label class="inline-flex min-h-11 w-fit cursor-pointer items-center gap-2 rounded-lg bg-paper px-4 text-sm font-semibold shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition hover:bg-wash focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent">
			<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
				><path d="M13.5 6.5 8 12a1.75 1.75 0 0 0 2.5 2.5l6-6a3.25 3.25 0 0 0-4.6-4.6l-6 6a4.75 4.75 0 0 0 6.7 6.7l4.4-4.4" /></svg
			>
			<span>{t('lic.document_add')}</span>
			<input type="file" accept="image/jpeg,image/png,image/webp,application/pdf" class="sr-only" onchange={(e) => (file = (e.currentTarget as HTMLInputElement).files?.[0] ?? null)} />
		</label>
		<p class="text-sm text-slate">{file ? t('lic.document_chosen', { name: file.name }) : t('lic.document_hint')}</p>
	</div>

	<div class="flex justify-end gap-2 pt-1">
		<Button variant="ghost" onclick={oncancel}>{t('common.cancel')}</Button>
		<Button type="submit" loading={saving}>{t('lic.renew_save')}</Button>
	</div>
</form>
