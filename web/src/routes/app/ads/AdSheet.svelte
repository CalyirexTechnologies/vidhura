<script lang="ts">
	// Add or change an ad: our own promotion or a partner brand's. The preview at the top follows every keystroke.
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import {
		briefOf,
		CATEGORIES,
		categoryLabel,
		fileForm,
		IMAGE_MAX,
		IMAGE_TYPES,
		LIMITS,
		PAYS,
		rupeeText,
		run,
		SLOTS,
		slotsOf,
		toPaise,
		type Ad,
		type AdBody,
		type Category,
		type Kind,
		type Pay,
		type Slot
	} from './ads.ts';
	import Previews from './Previews.svelte';

	let {
		open = $bindable(false),
		ad = null,
		kind = 'own',
		business,
		canAccept,
		onsaved,
		ondeleted
	}: {
		open?: boolean;
		ad?: Ad | null;
		kind?: Kind;
		business: string;
		canAccept: boolean;
		onsaved: (ad: Ad) => void;
		ondeleted: (id: string) => void;
	} = $props();

	const KINDS: Kind[] = ['own', 'partner'];

	type Draft = {
		kind: Kind;
		advertiser: string;
		advertiser_contact: string;
		title: string;
		body: string;
		cta: string;
		code: string;
		url: string;
		slots: Slot[];
		category: Category;
		starts_on: string;
		ends_on: string;
		pay: Pay;
		rate: string;
		showing: boolean;
	};

	function draftOf(a: Ad | null, k: Kind): Draft {
		return {
			kind: a?.kind ?? k,
			advertiser: a?.advertiser ?? '',
			advertiser_contact: a?.advertiser_contact ?? '',
			title: a?.title ?? '',
			body: a?.body ?? '',
			cta: a?.cta ?? '',
			code: a?.code ?? '',
			url: a?.url ?? '',
			slots: a ? slotsOf(a) : k === 'own' ? ['customer_screen', 'receipt', 'ebill'] : ['customer_screen', 'receipt'],
			category: (CATEGORIES as string[]).includes(a?.category ?? '') ? (a!.category as Category) : 'other',
			starts_on: a?.starts_on ?? '',
			ends_on: a?.ends_on ?? '',
			pay: a?.pay ?? (k === 'partner' ? 'per_month' : 'free'),
			rate: rupeeText(a?.rate_paise),
			showing: a?.status !== 'paused'
		};
	}

	/** The ad being edited (null while adding; set once a new ad is saved, so a failed picture can be tried again). */
	let current = $state<Ad | null>(null);
	let draft = $state<Draft>(draftOf(null, 'own'));
	let fields = $state<FieldErrors>({});
	let problem = $state('');
	let saving = $state(false);
	let confirmDelete = $state(false);
	let deleting = $state(false);
	let file = $state<File | null>(null);
	let fileUrl = $state('');
	let fileProblem = $state('');

	$effect(() => {
		if (!open) return;
		const a = ad;
		const k = kind;
		untrack(() => {
			current = a;
			draft = draftOf(a, k);
			fields = {};
			problem = '';
			confirmDelete = false;
			setFile(null);
		});
	});

	// Let go of the picture preview when the sheet closes.
	$effect(() => {
		if (!open) untrack(() => setFile(null));
	});

	function setFile(f: File | null) {
		if (fileUrl) URL.revokeObjectURL(fileUrl);
		file = f;
		fileUrl = f ? URL.createObjectURL(f) : '';
		fileProblem = '';
	}

	function pick(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const f = input.files?.[0] ?? null;
		input.value = '';
		if (!f) return;
		if (!IMAGE_TYPES.includes(f.type) || f.size > IMAGE_MAX) {
			fileProblem = t('ads.f.image_bad');
			return;
		}
		setFile(f);
	}

	const partner = $derived(draft.kind === 'partner');
	const editing = $derived(!!current);
	const preview = $derived(briefOf({ ...draft, id: current?.id, image_url: fileUrl || current?.image_url || '' }));
	const canPause = $derived(current?.status === 'live' || current?.status === 'paused');

	function toggleSlot(slot: Slot, on: boolean) {
		draft.slots = SLOTS.filter((s) => (s === slot ? on : draft.slots.includes(s)));
	}

	function normalUrl(text: string): string | null {
		const v = text.trim();
		if (!v) return '';
		const full = /^[a-z][a-z0-9+.-]*:\/\//i.test(v) ? v : `https://${v}`;
		try {
			const u = new URL(full);
			return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null;
		} catch {
			return null;
		}
	}

	function build(): { body: AdBody | null; errors: FieldErrors } {
		const errors: FieldErrors = {};
		const d = draft;
		if (!d.title.trim()) errors.title = t('ads.f.title_needed');
		if (d.kind === 'partner' && !d.advertiser.trim()) errors.advertiser = t('ads.f.advertiser_needed');
		if (!d.slots.length) errors.slots = t('ads.f.slots_needed');
		const url = normalUrl(d.url);
		if (url === null) errors.url = t('ads.f.url_bad');
		if (d.starts_on && d.ends_on && d.ends_on < d.starts_on) errors.ends_on = t('ads.f.dates_bad');
		const pay: Pay = d.kind === 'partner' ? d.pay : 'free';
		const rate = pay === 'free' ? 0 : toPaise(d.rate);
		if (rate === null || (pay !== 'free' && !rate)) errors.rate_paise = t('ads.f.rate_needed');
		if (Object.keys(errors).length) return { body: null, errors };
		const body: AdBody = {
			kind: d.kind,
			advertiser: d.kind === 'partner' ? d.advertiser.trim() : '',
			advertiser_contact: d.kind === 'partner' ? d.advertiser_contact.trim() : '',
			title: d.title.trim(),
			body: d.body.trim(),
			cta: d.cta.trim(),
			code: d.code.trim().replace(/\s+/g, ''),
			url: url ?? '',
			slots: d.slots,
			category: d.category,
			starts_on: d.starts_on || null,
			ends_on: d.ends_on || null,
			pay,
			rate_paise: rate ?? 0
		};
		if (!current) body.status = d.kind === 'partner' && !canAccept ? 'pending' : 'live';
		else if (canPause) body.status = d.showing ? 'live' : 'paused';
		return { body, errors };
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const { body, errors } = build();
		fields = errors;
		problem = '';
		if (!body) {
			problem = t('ads.f.check');
			return;
		}
		saving = true;
		const id = current?.id;
		const res = id
			? await run(api.PATCH('/api/ads/items/{id}/', { params: { path: { id } }, body }))
			: await run(api.POST('/api/ads/items/', { body }));
		if (!res.data) {
			saving = false;
			fields = res.problem.fields;
			problem = res.problem.message || t('ads.f.check');
			return;
		}
		let saved = res.data;
		current = saved;
		if (file) {
			const pic = file;
			const up = await run(
				api.POST('/api/ads/items/{id}/image/', { params: { path: { id: saved.id } }, body: { image: '' }, bodySerializer: () => fileForm('image', pic) })
			);
			if (!up.data) {
				saving = false;
				onsaved(saved);
				problem = t('ads.f.image_failed', { reason: up.problem.message || Object.values(up.problem.fields).join(' ') || t('common.error') });
				return;
			}
			saved = up.data;
			setFile(null);
		}
		saving = false;
		onsaved(saved);
		open = false;
	}

	async function remove() {
		if (!current) return;
		deleting = true;
		const id = current.id;
		const res = await run(api.DELETE('/api/ads/items/{id}/', { params: { path: { id } } }));
		deleting = false;
		if (res.problem) {
			problem = res.problem.message || t('common.error');
			confirmDelete = false;
			return;
		}
		ondeleted(id);
		open = false;
	}

	const sheetTitle = $derived(editing ? t('ads.sheet.edit') : partner ? t('ads.sheet.new_partner') : t('ads.sheet.new_own'));
	const counter = (text: string, max: number) => t('ads.f.count', { n: text.length, max });
	const tab = (on: boolean) =>
		`flex min-h-11 flex-1 items-center justify-center rounded-lg px-3 text-sm font-bold transition ${on ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}`;
</script>

<Sheet bind:open title={sheetTitle}>
	<form class="flex flex-col gap-5" onsubmit={save} novalidate>
		{#if !editing}
			<div class="flex gap-1 rounded-xl bg-surface p-1" role="radiogroup" aria-label={t('ads.f.kind')}>
				{#each KINDS as k (k)}
					<button
						type="button"
						role="radio"
						aria-checked={draft.kind === k}
						class={tab(draft.kind === k)}
						onclick={() => {
							draft.kind = k;
							draft.pay = k === 'partner' ? 'per_month' : 'free';
						}}>{t(`ads.kind.${k}`)}</button
					>
				{/each}
			</div>
		{/if}

		<div class="-mx-5 sm:-mx-6">
			<p class="mb-1.5 px-5 text-sm font-semibold text-ink-2 sm:px-6">{t('ads.f.preview')}</p>
			<div class="overflow-hidden border-t border-rule"><Previews ad={preview} slots={draft.slots} {business} /></div>
		</div>

		{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
		{#if !editing && partner}
			<p class="rounded-xl bg-wash p-3 text-sm text-ink-2">{canAccept ? t('ads.f.partner_note_owner') : t('ads.f.partner_note_staff')}</p>
		{/if}

		{#if partner}
			<Field id="ad-advertiser" label={t('ads.f.advertiser')} error={fields.advertiser}>
				<input id="ad-advertiser" class="input" maxlength={LIMITS.advertiser} bind:value={draft.advertiser} placeholder={t('ads.f.advertiser_placeholder')} aria-invalid={!!fields.advertiser} />
			</Field>
			<Field id="ad-contact" label={t('ads.f.contact')} optional={t('common.optional')} hint={t('ads.f.contact_hint')} error={fields.advertiser_contact}>
				<input id="ad-contact" class="input" maxlength={LIMITS.contact} bind:value={draft.advertiser_contact} autocomplete="off" />
			</Field>
		{/if}

		<Field id="ad-title" label={t('ads.f.title')} hint={counter(draft.title, LIMITS.title)} error={fields.title}>
			<input id="ad-title" class="input" maxlength={LIMITS.title} bind:value={draft.title} placeholder={t('ads.f.title_placeholder')} aria-invalid={!!fields.title} />
		</Field>
		<Field id="ad-body" label={t('ads.f.body')} optional={t('common.optional')} hint={counter(draft.body, LIMITS.body)} error={fields.body}>
			<textarea id="ad-body" class="input min-h-20 resize-y" rows="3" maxlength={LIMITS.body} bind:value={draft.body} placeholder={t('ads.f.body_placeholder')}></textarea>
		</Field>
		<div class="grid gap-4 sm:grid-cols-2">
			<Field id="ad-code" label={t('ads.f.code')} optional={t('common.optional')} hint={t('ads.f.code_hint')} error={fields.code}>
				<input
					id="ad-code"
					class="input font-mono tracking-wider"
					maxlength={LIMITS.code}
					value={draft.code}
					oninput={(e) => (draft.code = e.currentTarget.value = e.currentTarget.value.toUpperCase().replace(/\s+/g, ''))}
					autocapitalize="characters"
					autocomplete="off"
					spellcheck="false"
				/>
			</Field>
			<Field id="ad-cta" label={t('ads.f.cta')} optional={t('common.optional')} hint={counter(draft.cta, LIMITS.cta)} error={fields.cta}>
				<input id="ad-cta" class="input" maxlength={LIMITS.cta} bind:value={draft.cta} placeholder={t('ads.f.cta_placeholder')} />
			</Field>
		</div>
		<Field id="ad-url" label={t('ads.f.url')} optional={t('common.optional')} hint={t('ads.f.url_hint')} error={fields.url}>
			<input id="ad-url" class="input" type="url" inputmode="url" autocomplete="off" bind:value={draft.url} placeholder="example.com/offer" aria-invalid={!!fields.url} />
		</Field>

		<!-- Picture: sent after the ad is saved (the server needs the ad first). -->
		<div class="flex flex-col gap-1.5">
			<p class="text-sm font-semibold text-ink-2">{t('ads.f.image')} <span class="font-normal text-slate">({t('common.optional')})</span></p>
			<div class="flex items-center gap-3">
				{#if fileUrl || current?.image_url}
					<img src={fileUrl || current?.image_url} alt="" class="size-16 shrink-0 rounded-xl object-cover ring-1 ring-rule" />
				{/if}
				<label class="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg bg-paper px-4 text-sm font-semibold text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition hover:bg-wash focus-within:outline-2 focus-within:outline-ink">
					<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
						><path d="M4.25 3A2.25 2.25 0 0 0 2 5.25v9.5A2.25 2.25 0 0 0 4.25 17h11.5A2.25 2.25 0 0 0 18 14.75v-9.5A2.25 2.25 0 0 0 15.75 3H4.25Zm9.5 3.5a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5ZM3.5 13.6l3.7-3.7a.75.75 0 0 1 1.06 0l3.24 3.24 1.24-1.24a.75.75 0 0 1 1.06 0l2.7 2.7v.15a.75.75 0 0 1-.75.75H4.25a.75.75 0 0 1-.75-.75v-1.15Z" /></svg
					>
					{fileUrl || current?.image_url ? t('ads.f.image_change') : t('ads.f.image_add')}
					<input type="file" accept={IMAGE_TYPES.join(',')} class="sr-only" onchange={pick} />
				</label>
				{#if fileUrl}<Button variant="ghost" class="min-h-11" onclick={() => setFile(null)}>{t('ads.f.image_undo')}</Button>{/if}
			</div>
			{#if fileProblem}<p class="text-sm text-danger" role="alert">{fileProblem}</p>{:else}<p class="text-sm text-slate">{t('ads.f.image_hint')}</p>{/if}
		</div>

		<fieldset class="flex flex-col gap-2">
			<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('ads.f.where')}</legend>
			{#each SLOTS as s (s)}
				<label class="flex min-h-11 cursor-pointer items-start gap-3 rounded-xl bg-wash p-3">
					<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" checked={draft.slots.includes(s)} onchange={(e) => toggleSlot(s, e.currentTarget.checked)} />
					<span class="min-w-0">
						<span class="block font-semibold">{t(`ads.slot.${s}`)}</span>
						<span class="block text-sm text-slate">{t(`ads.slot.${s}.hint`)}</span>
					</span>
				</label>
			{/each}
			{#if fields.slots}<p class="text-sm text-danger" role="alert">{fields.slots}</p>{/if}
		</fieldset>

		<Field id="ad-category" label={t('ads.f.category')} hint={t('ads.f.category_hint')} error={fields.category}>
			<select id="ad-category" class="input" bind:value={draft.category}>
				{#each CATEGORIES as c (c)}<option value={c}>{categoryLabel(c)}</option>{/each}
			</select>
		</Field>

		<div class="grid grid-cols-2 gap-3">
			<Field id="ad-start" label={t('ads.f.starts')} optional={t('common.optional')} error={fields.starts_on}>
				<input id="ad-start" class="input" type="date" bind:value={draft.starts_on} />
			</Field>
			<Field id="ad-end" label={t('ads.f.ends')} optional={t('common.optional')} error={fields.ends_on}>
				<input id="ad-end" class="input" type="date" min={draft.starts_on || undefined} bind:value={draft.ends_on} aria-invalid={!!fields.ends_on} />
			</Field>
		</div>

		{#if partner}
			<fieldset class="flex flex-col gap-2">
				<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('ads.f.pay')}</legend>
				<div class="grid grid-cols-3 gap-1 rounded-xl bg-surface p-1">
					{#each PAYS as p (p)}
						<label class="{tab(draft.pay === p)} cursor-pointer text-center leading-tight has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ink">
							<input type="radio" class="sr-only" name="ad-pay" value={p} bind:group={draft.pay} />
							{t(`ads.pay.${p}`)}
						</label>
					{/each}
				</div>
				{#if draft.pay !== 'free'}
					<Field id="ad-rate" label={draft.pay === 'per_month' ? t('ads.f.rate_month') : t('ads.f.rate_views')} error={fields.rate_paise}>
						<div class="relative">
							<span class="pointer-events-none absolute inset-y-0 left-3.5 grid place-items-center font-semibold text-slate" aria-hidden="true">₹</span>
							<input id="ad-rate" class="input pl-8 tabular" inputmode="decimal" autocomplete="off" bind:value={draft.rate} placeholder={draft.pay === 'per_month' ? '2000' : '250'} aria-invalid={!!fields.rate_paise} />
						</div>
					</Field>
				{:else}
					<p class="text-sm text-slate">{t('ads.f.free_hint')}</p>
				{/if}
			</fieldset>
		{/if}

		{#if editing && canPause}
			<label class="flex min-h-11 cursor-pointer items-start gap-3 rounded-xl bg-wash p-3">
				<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.showing} />
				<span>
					<span class="block font-semibold">{t('ads.f.showing')}</span>
					<span class="block text-sm text-slate">{t('ads.f.showing_hint')}</span>
				</span>
			</label>
		{/if}

		<div class="flex flex-wrap items-center justify-between gap-2 border-t border-rule pt-4">
			{#if editing}
				{#if confirmDelete}
					<div class="flex w-full flex-col gap-2 rounded-xl bg-danger-100 p-3 text-danger" role="alert">
						<p class="text-sm font-semibold">{t('ads.f.delete_confirm')}</p>
						<div class="flex flex-wrap gap-2">
							<Button variant="danger" class="min-h-11" loading={deleting} onclick={remove}>{t('ads.f.delete_yes')}</Button>
							<Button variant="ghost" class="min-h-11" onclick={() => (confirmDelete = false)}>{t('common.cancel')}</Button>
						</div>
					</div>
				{:else}
					<Button variant="ghost" class="min-h-11 !text-danger" onclick={() => (confirmDelete = true)}>{t('ads.f.delete')}</Button>
				{/if}
			{:else}
				<span></span>
			{/if}
			{#if !confirmDelete}
				<div class="ml-auto flex flex-wrap gap-2">
					<Button variant="ghost" class="min-h-11" onclick={() => (open = false)}>{t('common.cancel')}</Button>
					<Button type="submit" class="min-h-11" loading={saving}>{editing ? t('common.save') : t('ads.f.add')}</Button>
				</div>
			{/if}
		</div>
	</form>
</Sheet>
