<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { call, problemText } from '../../todo/todo.ts';
	import { documentForm, kindHint, kindLabel, pickable, validityLabel, validTill, type Kind, type KindKey, type Licence } from './licences.ts';

	// Adding or changing one licence: pick it from the catalogue (prefills who issues it and when to remind), the
	// number, outlet and dates, and a photo or PDF of it.
	let {
		licence,
		kinds,
		preset = '',
		onsaved,
		onremoved,
		oncancel
	}: {
		licence: Licence | null;
		kinds: Kind[];
		preset?: KindKey | '';
		onsaved: (l: Licence, added: boolean) => void;
		onremoved: (l: Licence) => void;
		oncancel: () => void;
	} = $props();

	const first = untrack(() => licence);
	const outlets = $derived(app.session?.locations ?? []);
	const byKey = $derived(new Map(kinds.map((k) => [k.key, k])));
	const lists = $derived(pickable(kinds));

	function startKind(): KindKey {
		if (first) return first.kind as KindKey;
		return untrack(() => preset) || (untrack(() => pickable(kinds).suggested[0]?.key) as KindKey) || 'custom';
	}
	const startingKind = startKind();
	const startingInfo = untrack(() => kinds.find((k) => k.key === startingKind));

	let draft = $state({
		kind: startingKind,
		name: first?.name ?? '',
		number: first?.number ?? '',
		issued_by: first ? first.issued_by : (startingInfo?.issuer ?? ''),
		location: first ? (first.location ?? '') : untrack(() => app.location || ''),
		issued_on: first?.issued_on ?? '',
		expires_on: first?.expires_on ?? '',
		remind_days_before: first?.remind_days_before ?? startingInfo?.remind_days ?? 30,
		note: first?.note ?? ''
	});
	let file = $state<File | null>(null);
	let saving = $state(false);
	let error = $state('');
	let confirmRemove = $state(false);
	let removing = $state(false);

	const info = $derived(byKey.get(draft.kind));
	const expires = $derived(info ? info.expires : true);

	/** A new pick from the catalogue fills in what it usually is (never over what was typed for the old one). */
	function pickKind(next: KindKey) {
		const before = byKey.get(draft.kind);
		const after = byKey.get(next);
		draft.kind = next;
		if (!after) return;
		if (!draft.issued_by || draft.issued_by === before?.issuer) draft.issued_by = after.issuer;
		if (!first || draft.remind_days_before === before?.remind_days) draft.remind_days_before = after.remind_days || 30;
		suggestExpiry();
	}

	/** With an issue date and no expiry yet, the usual validity gives the expiry. */
	function suggestExpiry() {
		if (draft.issued_on && !draft.expires_on && info?.months) draft.expires_on = validTill(draft.issued_on, info.months);
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		saving = true;
		error = '';
		const body = {
			kind: draft.kind,
			name: draft.kind === 'custom' ? draft.name.trim() : '',
			number: draft.number.trim(),
			issued_by: draft.issued_by.trim(),
			location: draft.location || null,
			issued_on: draft.issued_on || null,
			expires_on: expires ? draft.expires_on || null : null,
			remind_days_before: Number(draft.remind_days_before) || 0,
			note: draft.note
		};
		const res = first
			? await call(api.PATCH('/api/licences/{id}/', { params: { path: { id: first.id } }, body }))
			: await call(api.POST('/api/licences/', { body }));
		if (!res.data) {
			saving = false;
			error = problemText(res);
			return;
		}
		let saved = res.data;
		if (file) {
			const up = await call(
				api.POST('/api/licences/{id}/document/', {
					params: { path: { id: saved.id } },
					body: { document: '' },
					bodySerializer: () => documentForm(file as File)
				})
			);
			if (up.data) saved = up.data;
			else {
				saving = false;
				error = t('lic.document_failed', { why: problemText(up) });
				return;
			}
		}
		saving = false;
		onsaved(saved, !first);
	}

	async function remove() {
		if (!first) return;
		if (!confirmRemove) {
			confirmRemove = true;
			return;
		}
		removing = true;
		const res = await call(api.DELETE('/api/licences/{id}/', { params: { path: { id: first.id } } }));
		removing = false;
		if (res.status === 204) onremoved(first);
		else error = problemText(res);
	}
</script>

<form class="flex flex-col gap-4" onsubmit={submit}>
	{#if error}<Notice kind="danger">{error}</Notice>{/if}

	<Field id="lic-kind" label={t('lic.field.kind')} hint={info ? kindHint(info.key, info.hint) : ''}>
		<select id="lic-kind" class="input" value={draft.kind} onchange={(e) => pickKind((e.currentTarget as HTMLSelectElement).value as KindKey)}>
			{#if lists.suggested.length}
				<optgroup label={t('lic.suggested')}>
					{#each lists.suggested as k (k.key)}<option value={k.key}>{kindLabel(k.key, k.label)}</option>{/each}
				</optgroup>
			{/if}
			<optgroup label={t('lic.others')}>
				{#each lists.others as k (k.key)}<option value={k.key}>{kindLabel(k.key, k.label)}</option>{/each}
			</optgroup>
		</select>
	</Field>

	{#if draft.kind === 'custom'}
		<Field id="lic-name" label={t('lic.field.name')}>
			<input id="lic-name" class="input" bind:value={draft.name} required maxlength="120" placeholder={t('lic.field.name_eg')} />
		</Field>
	{/if}

	<div class="grid gap-4 sm:grid-cols-2">
		<Field id="lic-number" label={t('lic.field.number')} optional={t('common.optional')}>
			<input id="lic-number" class="input" bind:value={draft.number} maxlength="60" autocomplete="off" />
		</Field>
		<Field id="lic-by" label={t('lic.field.issued_by')} optional={t('common.optional')}>
			<input id="lic-by" class="input" bind:value={draft.issued_by} maxlength="120" placeholder={info?.issuer ?? ''} />
		</Field>
	</div>

	{#if outlets.length > 1}
		<Field id="lic-outlet" label={t('lic.field.outlet')}>
			<select id="lic-outlet" class="input" bind:value={draft.location}>
				<option value="">{t('lic.whole_business')}</option>
				{#each outlets as o (o.id)}<option value={o.id}>{o.name}</option>{/each}
			</select>
		</Field>
	{/if}

	{#if expires}
		<div class="grid grid-cols-2 gap-3">
			<Field id="lic-issued" label={t('lic.field.issued_on')} optional={t('common.optional')}>
				<input id="lic-issued" type="date" class="input" bind:value={draft.issued_on} onchange={suggestExpiry} />
			</Field>
			<Field id="lic-expires" label={t('lic.field.expires_on')}>
				<input id="lic-expires" type="date" class="input" bind:value={draft.expires_on} required min={draft.issued_on || undefined} />
			</Field>
		</div>
		{#if info?.months}<p class="-mt-2 text-sm text-slate">{validityLabel(info.months)}</p>{/if}
		<div class="flex flex-col gap-1.5">
			<label for="lic-remind" class="text-sm font-semibold text-ink-2">{t('lic.field.remind')}</label>
			<div class="flex items-center gap-2.5">
				<input id="lic-remind" type="number" inputmode="numeric" min="0" max="365" class="input w-24! tabular" bind:value={draft.remind_days_before} required />
				<span class="text-sm text-ink-2">{t('lic.field.remind_days')}</span>
			</div>
		</div>
	{:else}
		<Notice kind="info">{t('lic.no_expiry_note')}</Notice>
	{/if}

	<div class="flex flex-col gap-1.5">
		<span class="text-sm font-semibold text-ink-2">{t('lic.field.document')} <span class="font-normal text-slate">({t('common.optional')})</span></span>
		<div class="flex flex-wrap items-center gap-2">
			{#if first?.document_url && !file}
				<a href={first.document_url} target="_blank" rel="noopener" class="inline-flex min-h-11 items-center rounded-lg px-1 text-sm font-semibold text-accent-txt underline underline-offset-2">{t('lic.document_open')}</a>
			{/if}
			<label class="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg bg-paper px-4 text-sm font-semibold shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition hover:bg-wash focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent">
				<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
					><path d="M13.5 6.5 8 12a1.75 1.75 0 0 0 2.5 2.5l6-6a3.25 3.25 0 0 0-4.6-4.6l-6 6a4.75 4.75 0 0 0 6.7 6.7l4.4-4.4" /></svg
				>
				<span>{t('lic.document_add')}</span>
				<input
					type="file"
					accept="image/jpeg,image/png,image/webp,application/pdf"
					class="sr-only"
					onchange={(e) => (file = (e.currentTarget as HTMLInputElement).files?.[0] ?? null)}
				/>
			</label>
		</div>
		<p class="text-sm text-slate">{file ? t('lic.document_chosen', { name: file.name }) : t('lic.document_hint')}</p>
	</div>

	<Field id="lic-note" label={t('lic.field.note')} optional={t('common.optional')}>
		<textarea id="lic-note" class="input" rows="2" bind:value={draft.note}></textarea>
	</Field>

	<div class="flex flex-wrap items-center justify-between gap-2 pt-1">
		{#if first}
			<Button variant="danger" loading={removing} onclick={remove}>{confirmRemove ? t('lic.remove_confirm') : t('lic.remove')}</Button>
		{:else}<span></span>{/if}
		<div class="flex gap-2">
			<Button variant="ghost" onclick={oncancel}>{t('common.cancel')}</Button>
			<Button type="submit" loading={saving}>{t('common.save')}</Button>
		</div>
	</div>
</form>
