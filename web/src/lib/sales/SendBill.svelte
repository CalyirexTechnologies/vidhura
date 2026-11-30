<script lang="ts" module>
	import type { components } from '#lib/api/schema.ts';

	export type SendBillResult = components['schemas']['SendBillOut'];
	export type EmailBillResult = components['schemas']['EmailBillOut'];
	export type BillRef = {
		id: string;
		/** When given and not 'paid', nothing shows: only a paid bill can be sent. */
		status?: string | null;
		/** The customer's number when this screen may see it (for example the receipt's customer.phone). */
		customer_phone?: string | null;
		/** The customer record on the bill: a number is on file even when this screen can't see it. */
		customer?: string | null;
		customer_name?: string | null;
		bill_number?: string | null;
		total_paise?: number | null;
		/** The email given for this bill. Left out, the customer's email on file is used when this screen may read it. */
		customer_email?: string | null;
		/** The till already emailed it at payment ("Email bills" is on): how it went. */
		emailed?: 'email' | 'preview' | null;
	};
</script>

<script lang="ts">
	// "Send on WhatsApp" and "Email bill": the paid bill to the customer, side by side.
	// WhatsApp (POST /api/orders/{id}/send-bill/): until the business's own number is live the server can't send it,
	// so it hands back a wa.me link with the message ready and this opens it: the worker only taps Send.
	// Email (POST /api/orders/{id}/email-bill/): the bill with its items and a link to rate the visit. Until Gmail is
	// connected the server keeps it as a preview, and this says so plainly.
	// One field shows at a time: the number for WhatsApp or the address for email, only when none is on file.
	// Drop-in for the till and Orders: give it the bill; `onsent` lets the page refresh the bill afterwards.
	import { tick, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';

	let {
		order,
		compact = false,
		onsent,
		onemailed
	}: {
		order: BillRef;
		compact?: boolean;
		onsent?: (result: SendBillResult) => void;
		onemailed?: (result: EmailBillResult) => void;
	} = $props();

	const allowed = $derived(app.can('sales.checkout.use') || app.can('sales.orders.view'));
	const paid = $derived(!order.status || order.status === 'paid');

	// ---- WhatsApp ----
	let phone = $state('');
	let askPhone = $state(false); // the server or the worker wants a (different) number
	let phoneError = $state('');
	let result = $state<SendBillResult | null>(null);
	let lastNumber = ''; // the number typed for the last try, so Try again sends to the same one
	let copied = $state<'' | 'yes' | 'no'>('');
	let typed = $state(false); // the number came from this screen, so it can be shown in full

	// ---- email ----
	let email = $state('');
	let askEmail = $state(false);
	let emailError = $state('');
	let emailResult = $state<EmailBillResult | null>(null);
	let onFileEmail = $state(''); // the customer's email on file, looked up when the page didn't pass one

	let channel = $state<'wa' | 'email'>('wa'); // whose field shows when an address is missing
	let busy = $state<'' | 'wa' | 'email'>('');
	let problem = $state('');

	const phoneOnFile = $derived(!!(order.customer_phone || order.customer));
	const needPhone = $derived(askPhone || !phoneOnFile);
	const knownEmail = $derived((order.customer_email ?? '').trim() || onFileEmail);
	const needEmail = $derived(askEmail || !knownEmail);
	const field = $derived<'' | 'phone' | 'email'>(
		channel === 'wa' && !result && needPhone ? 'phone' : channel === 'email' && !emailResult && needEmail ? 'email' : ''
	);
	const fieldId = $derived(`send-bill-${field || 'none'}-${order.id}`);
	const both = $derived(!result && !emailResult);

	// A different bill starts fresh.
	let lastId = '';
	let lookupSeq = 0;
	$effect(() => {
		if (order.id === lastId) return;
		lastId = order.id;
		untrack(reset);
	});

	function reset() {
		phone = '';
		askPhone = false;
		phoneError = '';
		problem = '';
		result = null;
		copied = '';
		typed = false;
		email = '';
		askEmail = false;
		emailError = '';
		onFileEmail = '';
		busy = '';
		channel = 'wa';
		const given = (order.customer_email ?? '').trim();
		emailResult = order.emailed && given ? { sent: order.emailed === 'email', channel: order.emailed, email: given } : null;
		if (order.customer_email === undefined && order.customer && app.can('customers.records.view')) lookupEmail(order.id, order.customer);
	}

	/** The email on the customer's record, so "Email bill" is one tap for people we already know. */
	async function lookupEmail(orderId: string, customerId: string) {
		const seq = ++lookupSeq;
		const res = await api.GET('/api/customers/{id}/', { params: { path: { id: customerId } } }).catch(() => null);
		if (seq !== lookupSeq || orderId !== order.id) return;
		onFileEmail = (res?.data?.email ?? '').trim();
	}

	/** The 10-digit mobile number, or '' when it isn't one. Takes +91, 0 and spaces. */
	function tenDigits(text: string): string {
		let d = text.replace(/\D/g, '');
		if (d.length === 12 && d.startsWith('91')) d = d.slice(2);
		else if (d.length === 11 && d.startsWith('0')) d = d.slice(1);
		return /^[6-9]\d{9}$/.test(d) ? d : '';
	}

	/** A light check: something@something.something, no spaces. The server has the last word. */
	const looksLikeEmail = (text: string) => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(text);

	/** "+91 98450 12345", or with the middle hidden when this screen wasn't shown the number. */
	function pretty(raw: string, full: boolean): string {
		const d = raw.replace(/\D/g, '').slice(-10);
		if (d.length !== 10) return raw;
		return full ? `+91 ${d.slice(0, 5)} ${d.slice(5)}` : `+91 ••••• •${d.slice(6)}`;
	}

	async function focusField() {
		await tick();
		document.getElementById(fieldId)?.focus();
	}

	/** Enter in the one field that shows (implicit submission: the buttons are plain buttons, so a tap that swaps the
	 * field never submits by accident). */
	function submit(event: SubmitEvent) {
		event.preventDefault();
		if (channel === 'email') sendEmail();
		else sendWhatsApp();
	}

	// Held back only by the WhatsApp allow-list: the owner may send it anyway, after a one-line yes.
	let confirmAnyway = $state(false);

	async function sendWhatsApp(anyway = false) {
		if (busy) return;
		problem = '';
		confirmAnyway = false;
		if (needPhone && field !== 'phone') {
			// The email field was showing: swap to the number first.
			channel = 'wa';
			phoneError = '';
			return focusField();
		}
		channel = 'wa';
		phoneError = '';
		let number = '';
		if (needPhone) {
			number = tenDigits(phone);
			if (!number) {
				phoneError = t('ebill.phone_bad');
				return focusField();
			}
		}
		busy = 'wa';
		const res = await api
			.POST('/api/orders/{id}/send-bill/', { params: { path: { id: order.id } }, body: { phone: number, ...(anyway ? { allow_unlisted: true } : {}) } })
			.catch(() => null);
		busy = '';
		if (!res) {
			problem = t('ebill.offline');
			return;
		}
		if (!res.data) {
			const parsed = readError(res.error);
			const phoneProblem = parsed.fields.phone || parsed.fields.customer_phone;
			if (phoneProblem) {
				askPhone = true;
				phoneError = phoneProblem;
				return focusField();
			}
			problem = parsed.message || Object.values(parsed.fields)[0] || t('common.error');
			return;
		}
		typed = !!number;
		lastNumber = number;
		result = res.data;
		copied = '';
		askPhone = false;
		phone = '';
		if (res.data.sent && !emailResult) channel = 'email';
		// Not sent from the business's own number (WhatsApp reconnecting, or not linked): say so and offer Try again.
		// Opening WhatsApp on this device is a choice the worker makes, never a silent fallback.
		onsent?.(res.data);
	}

	/** The owner said yes: the same number again, outside the allow-list. */
	function sendAnyway() {
		result = null;
		problem = '';
		phone = lastNumber;
		channel = 'wa';
		sendWhatsApp(true);
	}

	/** The same number again, straight from the business's WhatsApp. */
	function retry() {
		result = null;
		problem = '';
		phone = lastNumber;
		channel = 'wa';
		sendWhatsApp();
	}

	async function sendEmail() {
		if (busy) return;
		problem = '';
		if (needEmail && field !== 'email') {
			channel = 'email';
			emailError = '';
			return focusField();
		}
		channel = 'email';
		emailError = '';
		const address = needEmail ? email.trim() : knownEmail;
		if (!looksLikeEmail(address)) {
			askEmail = true;
			emailError = t('ebill.email_bad');
			return focusField();
		}
		busy = 'email';
		const res = await api
			.POST('/api/orders/{id}/email-bill/', { params: { path: { id: order.id } }, body: { email: address } })
			.catch(() => null);
		busy = '';
		if (!res) {
			problem = t('ebill.offline');
			return;
		}
		if (!res.data) {
			const parsed = readError(res.error);
			if (parsed.fields.email) {
				askEmail = true;
				email = address;
				emailError = parsed.fields.email;
				return focusField();
			}
			problem = parsed.message || Object.values(parsed.fields)[0] || t('common.error');
			return;
		}
		emailResult = res.data;
		askEmail = false;
		email = '';
		if (!result) channel = 'wa';
		onemailed?.(res.data);
	}

	async function copy() {
		if (!result) return;
		try {
			await navigator.clipboard.writeText(result.bill_url);
			copied = 'yes';
			setTimeout(() => (copied = copied === 'yes' ? '' : copied), 2500);
		} catch {
			copied = 'no';
		}
	}

	function again() {
		result = null;
		problem = '';
		copied = '';
		askPhone = true;
		channel = 'wa';
		focusField();
	}

	function againEmail() {
		emailResult = null;
		problem = '';
		askEmail = true;
		email = '';
		channel = 'email';
		focusField();
	}

	const shownTo = $derived(result ? pretty(result.phone, typed || !!order.customer_phone) : '');
	const onFileLabel = $derived(order.customer_phone ? t('ebill.to', { phone: pretty(order.customer_phone, true) }) : t('ebill.to_bill'));
	const waCaption = $derived(!needPhone && field !== 'phone' ? onFileLabel : '');
	const emailCaption = $derived(!needEmail ? t('ebill.email_to', { email: knownEmail }) : '');
	// Long words ("WhatsApp") never break; the label wraps between words on a narrow phone instead.
	const action =
		'inline-flex min-h-11 w-full min-w-0 items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-center text-sm leading-tight font-bold text-balance transition active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-60';
	const quiet = 'bg-paper text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2)] hover:bg-surface';
</script>

{#snippet chatIcon()}
	<svg viewBox="0 0 24 24" class="size-[1.125rem] shrink-0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
		><path d="M20 11.5a8 8 0 0 1-11.8 7L4 20l1.5-4.1A8 8 0 1 1 20 11.5Z" /><path d="M9.2 8.6c.2-.4.5-.4.8-.4h.4c.2 0 .4.1.5.4l.6 1.4c.1.2 0 .5-.1.6l-.5.6c.4.9 1.2 1.7 2.1 2.1l.6-.5c.2-.1.4-.2.6-.1l1.4.6c.3.1.4.3.4.5v.4c0 .3 0 .6-.4.8-.5.3-1.3.5-2.2.2a7.4 7.4 0 0 1-4-4c-.3-.9-.1-1.7.2-2.2Z" fill="currentColor" stroke="none" /></svg
	>
{/snippet}

{#snippet mailIcon()}
	<svg viewBox="0 0 24 24" class="size-[1.125rem] shrink-0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
		><rect x="3" y="5" width="18" height="14" rx="2.5" /><path d="m4 7 8 6 8-6" /></svg
	>
{/snippet}

{#snippet spinner()}
	<span class="size-4 shrink-0 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
{/snippet}

{#if allowed && paid}
	<section class={compact ? 'flex flex-col gap-3' : 'flex flex-col gap-3 rounded-xl bg-wash p-4 ring-1 ring-rule'} aria-label={t('ebill.title')}>
		{#if !compact}
			<div>
				<h3 class="font-extrabold">{t('ebill.title')}</h3>
				<p class="text-sm text-slate">{t('ebill.intro')}</p>
			</div>
		{/if}

		{#if result?.sent}
			<div class="flex flex-col gap-1">
				<p class="flex items-start gap-2 rounded-xl bg-success-100 px-3 py-2.5 text-sm font-semibold text-success" role="status">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg>
					<span class="tabular">{t('ebill.sent', { phone: shownTo })}</span>
				</p>
				<button type="button" class="min-h-11 self-start text-sm font-semibold text-ink-2 underline underline-offset-4 hover:text-ink" onclick={again}>{t('ebill.other_number')}</button>
			</div>
		{:else if result}
			<div class="flex flex-col gap-2" role="status">
				<p class="text-sm font-semibold text-ink">{result.status === 'held' ? t('ebill.held') : t('ebill.not_sent')} <span class="font-normal whitespace-nowrap text-slate tabular">{t('ebill.to', { phone: shownTo })}</span></p>
				{#if result.status_note && result.status !== 'held'}<p class="text-sm text-slate">{result.status_note}</p>{/if}
				{#if result.can_override}
					{#if confirmAnyway}
						<div class="flex flex-col gap-2 rounded-xl bg-accent-100 p-3" role="group">
							<p class="text-sm font-semibold text-ink tabular">{t('ebill.override_confirm', { phone: shownTo })}</p>
							<div class="flex flex-wrap gap-2">
								<button type="button" disabled={!!busy} onclick={sendAnyway} class="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-accent px-4 text-sm font-bold text-paper shadow-sm transition hover:bg-accent-600 disabled:opacity-60"
									>{#if busy === 'wa'}{@render spinner()}{/if}{t('ebill.override_yes')}</button
								>
								<button type="button" class="inline-flex min-h-11 items-center justify-center rounded-lg px-4 text-sm font-bold transition {quiet}" onclick={() => (confirmAnyway = false)}>{t('common.cancel')}</button>
							</div>
						</div>
					{:else}
						<button type="button" disabled={!!busy} onclick={() => (confirmAnyway = true)} class="inline-flex min-h-11 items-center justify-center self-start rounded-lg bg-accent px-4 text-sm font-bold text-paper shadow-sm transition hover:bg-accent-600 disabled:opacity-60"
							>{t('ebill.send_anyway')}</button
						>
					{/if}
				{/if}
				<div class="flex flex-wrap gap-2">
					<button
						type="button"
						disabled={!!busy}
						onclick={retry}
						class="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-success px-4 text-sm font-bold text-paper shadow-sm transition hover:brightness-110 disabled:opacity-60"
					>
						{#if busy === 'wa'}{@render spinner()}{:else}{@render chatIcon()}{/if}{t('ebill.retry')}
					</button>
					<a
						href={result.wa_url}
						target="_blank"
						rel="noopener noreferrer"
						class="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-bold transition {quiet}"
					>
						{t('ebill.open_instead')}
					</a>
					<button type="button" class="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-bold transition {quiet}" onclick={copy}>
						{#if copied === 'yes'}
							<svg viewBox="0 0 20 20" class="size-4 text-success" fill="currentColor" aria-hidden="true"><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg>
							{t('ebill.copied')}
						{:else}
							<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2" /><path d="M13 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2" /></svg>
							{t('ebill.copy')}
						{/if}
					</button>
				</div>
				{#if copied === 'no'}
					<p class="text-sm text-slate">{t('ebill.copy_failed')}</p>
					<input class="input text-sm" readonly aria-label={t('ebill.link_label')} value={result.bill_url} onfocus={(e) => e.currentTarget.select()} />
				{/if}
				<button type="button" class="min-h-11 self-start text-sm font-semibold text-ink-2 underline underline-offset-4 hover:text-ink" onclick={again}>{t('ebill.other_number')}</button>
			</div>
		{/if}

		{#if emailResult}
			<div class="flex flex-col gap-1">
				{#if emailResult.channel === 'email'}
					<p class="flex items-start gap-2 rounded-xl bg-success-100 px-3 py-2.5 text-sm font-semibold text-success" role="status">
						<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg>
						<span class="min-w-0 [overflow-wrap:anywhere]">{t('ebill.email_sent', { email: emailResult.email })}</span>
					</p>
				{:else}
					<div class="flex items-start gap-2 rounded-xl bg-info-100 px-3 py-2.5 text-sm text-info" role="status">
						<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm.75 11.5a.75.75 0 0 1-1.5 0v-4a.75.75 0 0 1 1.5 0v4ZM10 7.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg>
						<p class="min-w-0">
							<span class="block font-semibold">{t('ebill.email_preview')}</span>
							<span class="block [overflow-wrap:anywhere]">{t('ebill.email_to', { email: emailResult.email })}</span>
						</p>
					</div>
				{/if}
				<button type="button" class="min-h-11 self-start text-sm font-semibold text-ink-2 underline underline-offset-4 hover:text-ink" onclick={againEmail}>{t('ebill.email_other')}</button>
			</div>
		{/if}

		{#if !result || !emailResult}
			<form class="flex flex-col gap-2" onsubmit={submit} novalidate>
				{#if field === 'phone'}
					<label for={fieldId} class="text-sm font-semibold text-ink-2">{t('ebill.phone_label')}</label>
					<div class="relative">
						<span class="pointer-events-none absolute inset-y-0 left-3 grid place-items-center text-sm font-semibold text-slate" aria-hidden="true">+91</span>
						<input
							id={fieldId}
							class="input min-h-11 pl-11 text-base tabular"
							type="tel"
							inputmode="numeric"
							autocomplete="off"
							maxlength="16"
							placeholder="98765 43210"
							bind:value={phone}
							aria-invalid={phoneError ? 'true' : undefined}
							aria-describedby="{fieldId}-note"
						/>
					</div>
					<p id="{fieldId}-note" class="text-sm {phoneError ? 'text-danger' : 'text-slate'}" role={phoneError ? 'alert' : undefined}>{phoneError || t('ebill.phone_hint')}</p>
				{:else if field === 'email'}
					<label for={fieldId} class="text-sm font-semibold text-ink-2">{t('ebill.email_label')}</label>
					<input
						id={fieldId}
						class="input min-h-11 text-base"
						type="email"
						inputmode="email"
						autocomplete="off"
						autocapitalize="off"
						spellcheck="false"
						maxlength="254"
						placeholder={t('ebill.email_placeholder')}
						bind:value={email}
						aria-invalid={emailError ? 'true' : undefined}
						aria-describedby="{fieldId}-note"
					/>
					<p id="{fieldId}-note" class="text-sm {emailError ? 'text-danger' : 'text-slate'}" role={emailError ? 'alert' : undefined}>{emailError || t('ebill.email_hint')}</p>
				{/if}

				<!-- Buttons on the first row (equal height), what each one sends to underneath. -->
				<div class="grid gap-x-2 gap-y-1 {both ? 'grid-cols-2' : 'grid-cols-1 sm:max-w-64'}">
					{#if !result}
						<button
							type="button"
							disabled={!!busy}
							onclick={() => sendWhatsApp()}
							class="{action} bg-success text-paper shadow-sm hover:brightness-110"
						>
							{#if busy === 'wa'}{@render spinner()}{:else}{@render chatIcon()}{/if}
							<span>{t('ebill.send')}</span>
						</button>
					{/if}
					{#if !emailResult}
						<button
							type="button"
							disabled={!!busy}
							onclick={sendEmail}
							aria-expanded={needEmail ? field === 'email' : undefined}
							class="{action} {quiet}"
						>
							{#if busy === 'email'}{@render spinner()}{:else}{@render mailIcon()}{/if}
							<span>{t('ebill.email')}</span>
						</button>
					{/if}
					{#if waCaption || emailCaption}
						{#if !result}<p class="truncate text-center text-xs text-slate tabular">{waCaption}</p>{/if}
						{#if !emailResult}<p class="truncate text-center text-xs text-slate" title={knownEmail}>{emailCaption}</p>{/if}
					{/if}
				</div>
				{#if problem}<p class="rounded-xl bg-danger-100 px-3 py-2.5 text-sm font-semibold text-danger" role="alert">{problem}</p>{/if}
			</form>
		{/if}
	</section>
{/if}
