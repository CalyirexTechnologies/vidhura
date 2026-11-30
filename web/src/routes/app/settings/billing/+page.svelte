<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';

	type Draft = {
		round_to_rupee: boolean;
		token_numbers: boolean;
		self_void: number | null;
		cap: number | null;
		payment_methods: string[];
		upi_vpa: string;
		upi_name: string;
		receipt_footer: string;
		whatsapp_bills: boolean;
		email_bills: boolean;
	};

	const METHODS = ['cash', 'upi', 'card', 'udhaar', 'other'];
	const FOOTER_MAX = 200;

	let saved = $state<Draft | null>(null);
	let draft = $state<Draft | null>(null);
	let loadError = $state('');
	let fields = $state<FieldErrors>({});
	let error = $state('');
	let success = $state('');
	let busy = $state(false);
	// WhatsApp from the business's own number is live (read-only, from the server).
	let whatsappReady = $state(false);
	// Email (Gmail) is connected, so emailed bills really go out (read-only, from the server).
	let emailReady = $state(false);

	const canManage = $derived(app.can('business.settings.manage'));
	const dirty = $derived(!!draft && JSON.stringify(draft) !== JSON.stringify(saved));
	const upiOn = $derived(draft?.payment_methods.includes('upi') ?? false);

	function toDraft(s: Record<string, unknown>): Draft {
		return {
			round_to_rupee: !!s.round_to_rupee,
			token_numbers: !!s.token_numbers,
			self_void: s.self_void_minutes === undefined || s.self_void_minutes === null ? 5 : Number(s.self_void_minutes),
			cap: s.cashier_discount_cap_pct === undefined || s.cashier_discount_cap_pct === null ? null : Number(s.cashier_discount_cap_pct),
			payment_methods: METHODS.filter((m) => ((s.payment_methods as string[] | undefined) ?? []).includes(m)),
			upi_vpa: String(s.upi_vpa ?? ''),
			upi_name: String(s.upi_name ?? ''),
			receipt_footer: String(s.receipt_footer ?? ''),
			whatsapp_bills: !!s.whatsapp_bills,
			email_bills: !!s.email_bills
		};
	}

	async function load() {
		loadError = '';
		try {
			const { data, error: err } = await api.GET('/api/sales/settings/');
			if (err || !data) {
				loadError = readError(err).message || t('common.error');
				return;
			}
			saved = toDraft(data);
			draft = toDraft(data);
			whatsappReady = !!data.whatsapp_ready;
			emailReady = !!data.email_ready;
		} catch {
			loadError = t('common.error');
		}
	}

	function toggleMethod(m: string) {
		if (!draft) return;
		const on = draft.payment_methods.includes(m);
		draft.payment_methods = METHODS.filter((x) => (x === m ? !on : draft!.payment_methods.includes(x)));
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (!draft) return;
		success = '';
		error = '';
		const local: FieldErrors = {};
		if (!draft.payment_methods.length) local.payment_methods = t('billing.methods_required');
		if (draft.cap === null || Number.isNaN(draft.cap) || draft.cap < 0 || draft.cap > 100) local.cashier_discount_cap_pct = t('billing.cap_range');
		if (draft.self_void === null || Number.isNaN(draft.self_void) || draft.self_void < 0 || draft.self_void > 1440) local.self_void_minutes = t('billing.self_void_range');
		if (Object.keys(local).length) {
			fields = local;
			error = t('billing.fix_errors');
			return;
		}
		busy = true;
		const { data, error: err } = await api.PATCH('/api/sales/settings/', {
			body: {
				round_to_rupee: draft.round_to_rupee,
				token_numbers: draft.token_numbers,
				self_void_minutes: Math.round(draft.self_void ?? 0),
				cashier_discount_cap_pct: String(draft.cap),
				payment_methods: draft.payment_methods,
				upi_vpa: draft.upi_vpa.trim(),
				upi_name: draft.upi_name.trim(),
				receipt_footer: draft.receipt_footer.trim(),
				whatsapp_bills: draft.whatsapp_bills,
				email_bills: draft.email_bills
			}
		});
		busy = false;
		if (err || !data) {
			const parsed = readError(err);
			fields = parsed.fields;
			error = parsed.message || (Object.keys(parsed.fields).length ? t('billing.fix_errors') : t('common.error'));
			return;
		}
		fields = {};
		saved = toDraft(data);
		draft = toDraft(data);
		whatsappReady = !!data.whatsapp_ready;
		emailReady = !!data.email_ready;
		success = t('billing.saved');
		setTimeout(() => (success = ''), 4000);
	}

	onMount(() => {
		if (app.can('business.settings.manage')) load();
	});
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('billing.title')} intro={t('billing.intro')} />

{#if !canManage}
	<Notice kind="warning">{t('billing.no_access')}</Notice>
{:else if loadError}
	<div class="flex flex-col items-start gap-3">
		<Notice kind="danger">{loadError}</Notice>
		<Button variant="secondary" onclick={load}>{t('common.retry')}</Button>
	</div>
{:else if !draft}
	<p class="text-slate">{t('common.loading')}</p>
{:else}
	<!-- Full width: settings sit two to a row on wide screens (cards in a row match heights); the receipt spans both. -->
	<form class="grid grid-cols-1 gap-5 lg:grid-cols-2 [&>*]:min-w-0" onsubmit={save} novalidate>
		<!-- Payments -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<h2 class="text-xl font-extrabold">{t('billing.payments')}</h2>
			<p class="mb-4 text-sm text-slate">{t('billing.payments_intro')}</p>
			<fieldset>
				<legend class="sr-only">{t('billing.payments')}</legend>
				<div class="flex flex-wrap gap-2">
					{#each METHODS as m (m)}
						{@const on = draft.payment_methods.includes(m)}
						<button
							type="button"
							role="switch"
							aria-checked={on}
							onclick={() => toggleMethod(m)}
							class="inline-flex items-center gap-2 rounded-full px-4 py-2 text-sm font-bold ring-1 transition {on ? 'bg-ink text-paper ring-ink' : 'bg-paper text-ink-2 ring-rule-2 hover:bg-surface'}"
						>
							<span class="grid size-4 place-items-center rounded-full {on ? 'bg-paper text-ink' : 'ring-1 ring-rule-2'}" aria-hidden="true">
								{#if on}<svg viewBox="0 0 20 20" class="size-3" fill="currentColor"><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg>{/if}
							</span>
							{tFirst([`pay.${m}`], m)}
						</button>
					{/each}
				</div>
				{#if fields.payment_methods}<p class="mt-2 text-sm text-danger" role="alert">{fields.payment_methods}</p>{/if}
			</fieldset>

			<div class="mt-6 border-t border-rule pt-5">
				<h3 class="font-extrabold">{t('billing.upi')}</h3>
				<p class="mb-4 text-sm text-slate">{t('billing.upi_intro')}</p>
				{#if upiOn && !draft.upi_vpa.trim()}
					<div class="mb-4"><Notice kind="info">{t('billing.upi_missing')}</Notice></div>
				{/if}
				<div class="grid gap-4 sm:grid-cols-2">
					<Field id="upi-vpa" label={t('billing.upi_vpa')} hint={t('billing.upi_vpa_hint')} error={fields.upi_vpa}>
						<input id="upi-vpa" class="input" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="yourshop@okbank" bind:value={draft.upi_vpa} aria-invalid={!!fields.upi_vpa} />
					</Field>
					<Field id="upi-name" label={t('billing.upi_name')} hint={t('billing.upi_name_hint')} error={fields.upi_name}>
						<input id="upi-name" class="input" autocomplete="off" bind:value={draft.upi_name} aria-invalid={!!fields.upi_name} />
					</Field>
				</div>
			</div>
		</section>

		<!-- Discounts -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<h2 class="text-xl font-extrabold">{t('billing.discounts')}</h2>
			<p class="mb-4 text-sm text-slate">{t('billing.discounts_intro')}</p>
			<div class="max-w-xs">
				<Field id="cap" label={t('billing.cap')} hint={t('billing.cap_hint')} error={fields.cashier_discount_cap_pct}>
					<div class="relative">
						<input id="cap" type="number" min="0" max="100" step="0.5" inputmode="decimal" class="input pr-9 tabular" bind:value={draft.cap} aria-invalid={!!fields.cashier_discount_cap_pct} />
						<span class="pointer-events-none absolute inset-y-0 right-3 grid place-items-center text-slate">%</span>
					</div>
				</Field>
			</div>
		</section>

		<!-- Rounding -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<h2 class="text-xl font-extrabold">{t('billing.rounding')}</h2>
			<label class="mt-3 flex cursor-pointer items-start gap-3">
				<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.round_to_rupee} />
				<span>
					<span class="block font-semibold">{t('billing.round')}</span>
					<span class="block text-sm text-slate">{t('billing.round_hint')}</span>
				</span>
			</label>
			{#if fields.round_to_rupee}<p class="mt-2 text-sm text-danger" role="alert">{fields.round_to_rupee}</p>{/if}
		</section>

		<!-- Counter: order tokens and cancelling your own bill -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<h2 class="text-xl font-extrabold">{t('billing.counter')}</h2>
			<label class="mt-3 flex cursor-pointer items-start gap-3">
				<input type="checkbox" role="switch" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.token_numbers} />
				<span>
					<span class="block font-semibold">{t('billing.token_numbers')}</span>
					<span class="block text-sm text-slate">{t('billing.token_numbers_hint')}</span>
				</span>
			</label>
			{#if fields.token_numbers}<p class="mt-2 text-sm text-danger" role="alert">{fields.token_numbers}</p>{/if}
			<div class="mt-5 max-w-xs">
				<Field id="self-void" label={t('billing.self_void')} hint={t('billing.self_void_hint')} error={fields.self_void_minutes}>
					<div class="relative">
						<input id="self-void" type="number" min="0" max="1440" step="1" inputmode="numeric" class="input pr-14 tabular" bind:value={draft.self_void} aria-invalid={!!fields.self_void_minutes} />
						<span class="pointer-events-none absolute inset-y-0 right-3 grid place-items-center text-slate">{t('billing.minutes')}</span>
					</div>
				</Field>
			</div>
		</section>

		<!-- The bill on the customer's WhatsApp -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<h2 class="text-xl font-extrabold">{t('billing.whatsapp')}</h2>
			<p class="text-sm text-slate">{t('billing.whatsapp_intro')}</p>
			<label class="mt-3 flex min-h-11 cursor-pointer items-start gap-3">
				<input type="checkbox" role="switch" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.whatsapp_bills} />
				<span>
					<span class="block font-semibold">{t('billing.whatsapp_bills')}</span>
					<span class="block text-sm text-slate">{whatsappReady ? t('billing.whatsapp_hint_ready') : t('billing.whatsapp_hint_link')}</span>
				</span>
			</label>
			{#if fields.whatsapp_bills}<p class="mt-2 text-sm text-danger" role="alert">{fields.whatsapp_bills}</p>{/if}
		</section>

		<!-- The bill in the customer's email -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<h2 class="text-xl font-extrabold">{t('ebill.email_section')}</h2>
			<p class="text-sm text-slate">{t('ebill.email_section_intro')}</p>
			<label class="mt-3 flex min-h-11 cursor-pointer items-start gap-3">
				<input type="checkbox" role="switch" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.email_bills} />
				<span>
					<span class="block font-semibold">{t('ebill.email_bills')}</span>
					<span class="block text-sm text-slate">{emailReady ? t('ebill.email_ready') : t('ebill.email_not_ready')}</span>
				</span>
			</label>
			{#if fields.email_bills}<p class="mt-2 text-sm text-danger" role="alert">{fields.email_bills}</p>{/if}
		</section>

		<!-- Receipt -->
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6 lg:col-span-2">
			<h2 class="text-xl font-extrabold">{t('billing.receipt')}</h2>
			<p class="mb-4 text-sm text-slate">{t('billing.receipt_intro')}</p>

			<Field id="footer" label={t('billing.footer')} hint={t('billing.footer_hint', { left: FOOTER_MAX - draft.receipt_footer.length })} error={fields.receipt_footer}>
				<input id="footer" class="input" maxlength={FOOTER_MAX} bind:value={draft.receipt_footer} aria-invalid={!!fields.receipt_footer} />
			</Field>

			<div class="mt-6">
				<p class="eyebrow mb-2">{t('billing.preview')}</p>
				<div class="mx-auto max-w-xs rounded-lg bg-paper px-4 py-3 text-center font-mono text-xs text-ink shadow-sm ring-1 ring-rule">
					<p class="border-t border-dashed border-rule-2 pt-2">{draft.receipt_footer || '—'}</p>
				</div>
			</div>
		</section>

		<div class="sticky bottom-0 z-10 -mx-4 flex flex-wrap items-center justify-end gap-3 border-t border-rule bg-wash/95 px-4 py-3 backdrop-blur sm:bottom-3 sm:mx-0 lg:col-span-2 sm:rounded-2xl sm:border-0 sm:bg-paper/95 sm:px-5 sm:shadow-lg sm:ring-1 sm:ring-rule">
			<div class="mr-auto min-w-0" aria-live="polite">
				{#if error}<Notice kind="danger">{error}</Notice>{:else if success}<Notice kind="success">{success}</Notice>{:else if dirty}<span class="text-sm text-slate">{t('billing.unsaved')}</span>{/if}
			</div>
			{#if dirty}<Button variant="ghost" onclick={() => (draft = saved ? { ...saved, payment_methods: [...saved.payment_methods] } : draft)}>{t('billing.undo')}</Button>{/if}
			<Button type="submit" loading={busy} disabled={!dirty}>{t('common.save')}</Button>
		</div>
	</form>
{/if}
