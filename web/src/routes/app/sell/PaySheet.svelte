<script lang="ts">
	// Take payment for the bill: one method, or several that add up to the total (split).
	// A bill to a business (GST invoice) carries their name and GSTIN; the parent re-prices it (IGST for another state).
	// UPI can also be a QR from the payment gateway for the exact amount: it is checked every 3 seconds and, once paid,
	// the bill completes by itself with that payment attached.
	import QRCode from 'qrcode';
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { rupees } from '#lib/format.ts';
	import { speakServer } from '#lib/ai/voice.svelte.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { cleanGstin, DEFAULT_METHODS, isMethod, rupeeInput, toPaise, upiUri, type Method } from './helpers.ts';

	type Payment = components['schemas']['PaymentInRequest'];
	type Row = { id: number; method: Method; amount: string };
	type UpiQr = components['schemas']['UpiOut'];

	let {
		open = $bindable(false),
		total,
		methods,
		upiVpa = '',
		upiName = '',
		hasPhone = false,
		busy = false,
		pricing = false,
		error = '',
		b2b = $bindable(false),
		buyerName = $bindable(''),
		buyerGstin = $bindable(''),
		gstinError = '',
		taxes = null,
		points = null,
		redeem = $bindable(0),
		pointsError = '',
		pointsOff = 0,
		location = '',
		phone = '',
		upiOnline = null,
		onconfirm
	}: {
		open?: boolean;
		total: number;
		methods: string[];
		upiVpa?: string;
		upiName?: string;
		hasPhone?: boolean;
		busy?: boolean;
		/** The bill is being re-priced (for example after the GSTIN changed). */
		pricing?: boolean;
		error?: string;
		/** Bill to a business: their name and GSTIN go on a GST invoice. */
		b2b?: boolean;
		buyerName?: string;
		buyerGstin?: string;
		/** The server's word on the GSTIN (wrong check digit, unknown state…). */
		gstinError?: string;
		taxes?: { cgst: number; sgst: number; igst: number } | null;
		/** The customer's loyalty points, when they can use some on this bill. `max` is what this bill can take. */
		points?: { name: string; balance: number; valuePaise: number; min: number; max: number } | null;
		redeem?: number;
		pointsError?: string;
		/** What the points take off, as priced by the server. */
		pointsOff?: number;
		/** Where the bill is made (the gateway QR belongs to a location). */
		location?: string;
		/** The customer's phone, when it is on the bill (passed to the gateway). */
		phone?: string;
		/** The payment gateway's UPI QR: whether it can be used here, and whether it is the sandbox. */
		upiOnline?: { available: boolean; sandbox: boolean } | null;
		onconfirm: (payments: Payment[]) => void;
	} = $props();

	const available = $derived.by(() => {
		const list = methods.filter(isMethod);
		return list.length ? list : DEFAULT_METHODS;
	});

	let split = $state(false);
	let method = $state<Method>('cash');
	let given = $state('');
	let reference = $state('');
	let rows = $state<Row[]>([]);
	let nextRow = 0;
	let nameMissing = $state(false);
	let gstinShort = $state(false);

	const gstin = $derived(cleanGstin(buyerGstin));

	function typePoints(value: string) {
		const n = Math.floor(Number(value.replace(/\D/g, '')) || 0);
		redeem = points ? Math.min(n, points.balance) : 0;
	}
	const b2bReady = $derived(!b2b || (!!buyerName.trim() && gstin.length === 15 && !gstinError));

	// Start fresh every time the sheet opens.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			split = false;
			method = available[0];
			given = '';
			reference = '';
			rows = [];
			nameMissing = false;
			gstinShort = false;
			upiQr = null;
			qrError = '';
			completedFor = '';
		});
	});

	// Cash: what was handed over and the change to give back.
	const tendered = $derived(given.trim() ? toPaise(given) : total);
	const change = $derived(tendered - total);
	const quick = $derived.by(() => {
		const out = new Set<number>([total]);
		for (const step of [5000, 10000, 50000, 200000]) out.add(Math.ceil(total / step) * step);
		return [...out].filter((x) => x > 0).sort((a, b) => a - b);
	});

	// Split: rows must add up to the total exactly.
	const splitSum = $derived(rows.reduce((sum, r) => sum + toPaise(r.amount), 0));
	const remaining = $derived(total - splitSum);

	function startSplit() {
		const other = available.find((m) => m !== method) ?? method;
		rows = [
			{ id: nextRow++, method, amount: '' },
			{ id: nextRow++, method: other, amount: '' }
		];
		split = true;
	}

	function addRow() {
		const used = new Set(rows.map((r) => r.method));
		const m = available.find((x) => !used.has(x)) ?? available[0];
		rows.push({ id: nextRow++, method: m, amount: remaining > 0 ? rupeeInput(remaining) : '' });
	}

	const needsPhone = $derived(split ? rows.some((r) => r.method === 'udhaar') : method === 'udhaar');
	const showUpi = $derived(split ? rows.some((r) => r.method === 'upi') : method === 'upi');
	const upiAmount = $derived(split ? toPaise(rows.find((r) => r.method === 'upi')?.amount ?? '') : total);

	// ---- the gateway's UPI QR -------------------------------------------------------------------------------------------
	let upiQr = $state<UpiQr | null>(null);
	let qrBusy = $state(false);
	let qrError = $state('');
	let simulating = $state(false);
	let clock = $state(Date.now());
	let completedFor = ''; // the QR whose payment already finished the bill (once only)

	const online = $derived(!!upiOnline?.available);
	const secondsLeft = $derived(upiQr?.expires_at ? Math.max(0, Math.ceil((Date.parse(upiQr.expires_at) - clock) / 1000)) : null);
	/** Waiting for the customer, and not yet past its time. */
	const qrWaiting = $derived(upiQr?.status === 'pending' && secondsLeft !== 0);
	/** The paid QR's id when it covers exactly this amount. */
	const paidQr = (amount: number) => (upiQr?.status === 'paid' && upiQr.amount_paise === amount ? upiQr.id : null);
	const mmss = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
	const qrEnded = $derived(upiQr && !qrWaiting && upiQr.status !== 'paid' ? (upiQr.status === 'pending' ? 'expired' : upiQr.status) : '');

	async function makeQr() {
		const amount = upiAmount;
		if (!location || amount <= 0) return;
		await dropQr();
		qrBusy = true;
		qrError = '';
		// The generated schema asks for a path id on this create call (a drf-spectacular quirk); the URL has none.
		const res = await api
			.POST('/api/payments/upi/', { params: { path: { id: '' } }, body: { location, amount_paise: amount, customer_phone: phone, note: '' } })
			.catch(() => null);
		qrBusy = false;
		if (!res?.data) {
			qrError = res ? readError(res.error).message || t('common.error') : t('sell.offline');
			return;
		}
		clock = Date.now();
		upiQr = res.data;
	}

	/** A QR nobody will pay any more (sheet closed, amount or method changed): cancel it at the gateway. */
	async function dropQr() {
		const q = upiQr;
		upiQr = null;
		if (q?.status === 'pending') await api.POST('/api/payments/upi/{id}/cancel/', { params: { path: { id: q.id } } }).catch(() => null);
	}

	async function checkQr() {
		const q = upiQr;
		if (!q || q.status !== 'pending' || document.hidden) return;
		const res = await api.GET('/api/payments/upi/{id}/', { params: { path: { id: q.id } } }).catch(() => null);
		if (res?.data && upiQr?.id === q.id) upiQr = res.data;
	}

	/** Sandbox only: the gateway pretends the customer paid, so the bill can be seen confirming itself. */
	async function simulate() {
		const q = upiQr;
		if (!q) return;
		simulating = true;
		qrError = '';
		const res = await api.POST('/api/payments/upi/{id}/simulate/', { params: { path: { id: q.id } } }).catch(() => null);
		simulating = false;
		if (res?.data && upiQr?.id === q.id) upiQr = res.data;
		else if (!res?.data) qrError = res ? readError(res.error).message || t('common.error') : t('sell.offline');
	}

	// While the QR waits: ask every 3 seconds (not while the screen is hidden) and count down.
	$effect(() => {
		if (!open || upiQr?.status !== 'pending') return;
		const poll = setInterval(checkQr, 3000);
		const tick = setInterval(() => (clock = Date.now()), 1000);
		return () => {
			clearInterval(poll);
			clearInterval(tick);
		};
	});

	// Paid: show the green moment for a beat, then finish the bill by itself, once.
	$effect(() => {
		const q = upiQr;
		if (!open || q?.status !== 'paid' || completedFor === q.id) return;
		completedFor = q.id;
		// Like a payment soundbox: the till says the amount out loud (Sarvam voice), in the screen's language.
		speakServer(t('sell.upi.spoken', { amount: String(Math.round(q.amount_paise / 100)) }), i18n.lang, () => {}).catch(() => {});
		// Not cancelled when the QR object is refreshed meanwhile (a late poll); it checks again when it fires.
		setTimeout(() => {
			if (open && upiQr?.id === q.id && upiQr.status === 'paid') confirm();
		}, 1200);
	});

	// The sheet closed, or the amount or method no longer matches the QR: cancel it.
	$effect(() => {
		const q = upiQr;
		if (!q || q.status === 'paid') return;
		if (!open || !showUpi || q.amount_paise !== upiAmount) untrack(() => dropQr());
	});

	const canConfirm = $derived.by(() => {
		if (busy || pricing || pointsError) return false;
		// A gateway QR is being paid: the bill completes when it arrives (or cancel the QR to take UPI another way).
		if (showUpi && qrWaiting) return false;
		if (total <= 0) return true;
		if (needsPhone && !hasPhone) return false;
		if (split) return rows.length > 0 && rows.every((r) => toPaise(r.amount) > 0) && splitSum === total;
		return method !== 'cash' || tendered >= total;
	});

	let qr = $state('');
	$effect(() => {
		const uri = open && showUpi && upiVpa && upiAmount > 0 ? upiUri(upiVpa, upiName, upiAmount) : '';
		if (!uri) {
			qr = '';
			return;
		}
		let live = true;
		QRCode.toString(uri, { type: 'svg', margin: 1, width: 208 }).then((svg) => {
			if (live) qr = svg;
		});
		return () => {
			live = false;
		};
	});

	function confirm(event?: SubmitEvent) {
		event?.preventDefault();
		if (b2b) {
			nameMissing = !buyerName.trim();
			gstinShort = gstin.length !== 15;
		}
		if (!canConfirm || !b2bReady) return;
		if (total <= 0) return onconfirm([]);
		// A paid gateway QR goes with its UPI payment, so the server can check it was paid, for this amount, once.
		const viaQr = (m: Method, amount: number) => (m === 'upi' && paidQr(amount) ? { online_payment: paidQr(amount) } : {});
		const payments: Payment[] = split
			? rows.map((r) => ({ method: r.method, amount_paise: toPaise(r.amount), tendered_paise: null, reference: '', ...viaQr(r.method, toPaise(r.amount)) }))
			: [
					{
						method,
						amount_paise: total,
						tendered_paise: method === 'cash' ? tendered : null,
						reference: method === 'card' || method === 'other' ? reference.trim() : '',
						...viaQr(method, total)
					}
				];
		onconfirm(payments);
	}

	const confirmLabel = $derived(
		total <= 0 ? t('sell.pay.complete') : !split && method === 'upi' ? t('sell.pay.paid') : t('sell.pay.confirm')
	);
	const methodLabel = (m: string) => t(`pay.${m}`);
	const pill = (on: boolean) =>
		`min-h-12 rounded-xl px-3 text-sm font-bold ring-1 transition ${on ? 'bg-ink text-paper ring-ink' : 'bg-paper text-ink ring-rule-2 hover:bg-wash'}`;
</script>

{#snippet gatewayQr(amount: number)}
	{#if upiQr?.status === 'paid'}
		<div class="flex flex-col items-center gap-2 rounded-2xl bg-success-100 p-5 text-center text-success ring-1 ring-success/30" role="status">
			<svg viewBox="0 0 20 20" class="size-12" fill="currentColor" aria-hidden="true"
				><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
			>
			<p class="text-xl font-extrabold">{upiQr.bank_reference ? t('sell.upi.paid_ref', { ref: upiQr.bank_reference }) : t('sell.upi.paid')}</p>
			<p class="text-sm font-semibold tabular">{rupees(upiQr.amount_paise)}{busy ? ` · ${t('sell.upi.completing')}` : ''}</p>
		</div>
	{:else if upiQr && qrWaiting}
		<div class="flex flex-col items-center gap-2 rounded-2xl bg-paper p-4 text-center ring-1 ring-rule">
			{#if upiQr.qr}
				<img src={upiQr.qr} alt={t('sell.upi.qr_alt', { amount: rupees(upiQr.amount_paise) })} class="aspect-square w-full max-w-64 rounded-xl bg-white p-2 ring-1 ring-rule" />
			{/if}
			<p class="text-3xl font-extrabold tabular">{rupees(upiQr.amount_paise)}</p>
			<p class="font-semibold">{t('sell.upi.scan')}</p>
			{#if secondsLeft !== null}<p class="text-sm text-slate tabular">{t('sell.upi.expires', { time: mmss(secondsLeft) })}</p>{/if}
			<p class="flex items-center gap-2 text-sm text-slate" aria-live="polite">
				<span class="size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
				{t('sell.upi.waiting')}
			</p>
			{#if upiQr.sandbox}
				<div class="mt-1 flex w-full flex-col items-center gap-2 rounded-xl border border-dashed border-warning/50 bg-warning-100 p-3">
					<span class="rounded-full bg-paper px-2 py-0.5 text-xs font-bold tracking-wide text-warning uppercase ring-1 ring-warning/30">{t('sell.upi.sandbox')}</span>
					<Button variant="secondary" loading={simulating} onclick={simulate}>{t('sell.upi.simulate')}</Button>
				</div>
			{/if}
			<Button variant="ghost" onclick={dropQr}>{t('sell.upi.cancel_qr')}</Button>
		</div>
	{:else if upiQr}
		<Notice kind="warning">{t(`sell.upi.ended.${qrEnded}`)}</Notice>
		<Button variant="secondary" class="min-h-12" loading={qrBusy} onclick={makeQr}>{t('sell.upi.retry')}</Button>
	{:else}
		<Button class="min-h-12 w-full text-base" loading={qrBusy} disabled={amount <= 0 || !location} onclick={makeQr}>
			{t('sell.upi.show', { amount: rupees(amount) })}
		</Button>
	{/if}
	{#if qrError}<Notice kind="danger">{qrError}</Notice>{/if}
{/snippet}

<Sheet bind:open title={t('sell.pay.title')}>
	<form class="flex flex-col gap-5" onsubmit={confirm}>
		<div class="rounded-2xl bg-wash p-4 text-center">
			<p class="eyebrow">{t('sell.pay.due')}</p>
			<p class="mt-1 text-4xl font-extrabold tabular transition-opacity {pricing ? 'opacity-50' : ''}" aria-live="polite">{rupees(total)}</p>
		</div>

		{#if error}<Notice kind="danger">{error}</Notice>{/if}

		{#if points}
			<section class="flex flex-col gap-2 rounded-xl bg-accent-100 p-3 ring-1 ring-accent-200" aria-labelledby="pay-points-title">
				<p id="pay-points-title" class="font-bold">
					{t('sell.points.has', { name: points.name || t('sell.points.customer'), points: points.balance, value: rupees(points.balance * points.valuePaise) })}
				</p>
				<div class="flex flex-wrap items-center gap-2">
					<label for="pay-points" class="text-sm font-semibold text-ink-2">{t('sell.points.use')}</label>
					<input
						id="pay-points"
						class="input w-24 text-right tabular"
						inputmode="numeric"
						autocomplete="off"
						placeholder="0"
						value={redeem || ''}
						oninput={(e) => typePoints(e.currentTarget.value)}
						aria-invalid={!!pointsError}
						aria-describedby="pay-points-note"
					/>
					{#if points.max > 0 && redeem !== points.max}
						<Button variant="secondary" class="min-h-11" onclick={() => (redeem = points!.max)}>{t('sell.points.use_max', { points: points.max })}</Button>
					{/if}
					{#if redeem}
						<Button variant="ghost" class="min-h-11" onclick={() => (redeem = 0)}>{t('sell.points.none')}</Button>
					{/if}
				</div>
				<p id="pay-points-note" class="text-sm {pointsError ? 'font-semibold text-danger' : 'text-ink-2'}" role={pointsError ? 'alert' : undefined} aria-live="polite">
					{#if pointsError}
						{pointsError}
					{:else if redeem && pricing}
						{t('sell.pricing')}
					{:else if redeem && pointsOff}
						{t('sell.points.off', { amount: rupees(pointsOff) })}
					{:else if points.min > 1}
						{t('sell.points.min', { points: points.min })}
					{/if}
				</p>
			</section>
		{/if}

		{#if total > 0 && !split}
			<div class="grid grid-cols-2 gap-2 sm:grid-cols-3" role="radiogroup" aria-label={t('sell.pay.method')}>
				{#each available as m (m)}
					<button type="button" role="radio" aria-checked={method === m} class={pill(method === m)} onclick={() => (method = m)}>{methodLabel(m)}</button>
				{/each}
			</div>

			{#if method === 'cash'}
				<Field id="pay-given" label={t('sell.pay.given')} hint={t('sell.pay.given_hint')}>
					<input id="pay-given" class="input text-lg tabular" inputmode="decimal" autocomplete="off" placeholder={rupeeInput(total)} bind:value={given} />
				</Field>
				<div class="flex flex-wrap gap-2">
					{#each quick as amount (amount)}
						<button
							type="button"
							class="min-h-10 rounded-lg px-3 text-sm font-bold tabular ring-1 transition {tendered === amount && given ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-wash'}"
							onclick={() => (given = rupeeInput(amount))}
						>
							{amount === total ? t('sell.pay.exact') : rupees(amount)}
						</button>
					{/each}
				</div>
				<div class="flex items-center justify-between gap-3 rounded-xl p-4 {change >= 0 ? 'bg-success-100 text-success' : 'bg-danger-100 text-danger'}" aria-live="polite">
					<span class="font-bold">{change >= 0 ? t('sell.pay.change') : t('sell.pay.short')}</span>
					<span class="text-2xl font-extrabold tabular">{rupees(Math.abs(change))}</span>
				</div>
			{:else if method === 'upi'}
				{#if online}{@render gatewayQr(total)}{/if}
				{#if !online || (qrError && !upiQr)}
					{#if upiVpa}
						<div class="flex flex-col items-center gap-2 text-center">
							{#if online}<p class="text-sm font-semibold text-ink-2">{t('sell.upi.shop_qr')}</p>{/if}
							{#if qr}<div class="w-52 rounded-xl bg-white p-2 ring-1 ring-rule [&_svg]:h-auto [&_svg]:w-full">{@html qr}</div>{/if}
							<p class="text-sm text-slate">{t('sell.pay.upi_scan', { amount: rupees(total) })}</p>
							<p class="text-sm font-bold break-all">{upiVpa}</p>
						</div>
					{:else}
						<Notice kind="warning">{t('sell.pay.no_upi')}</Notice>
					{/if}
				{/if}
			{:else if method === 'card' || method === 'other'}
				<Field id="pay-ref" label={t('sell.pay.reference')} optional={t('common.optional')} hint={t('sell.pay.reference_hint')}>
					<input id="pay-ref" class="input" autocomplete="off" bind:value={reference} />
				</Field>
			{:else if method === 'udhaar'}
				{#if hasPhone}
					<Notice kind="info">{t('sell.pay.udhaar_note')}</Notice>
				{:else}
					<Notice kind="warning">{t('sell.pay.udhaar_phone')}</Notice>
				{/if}
			{/if}

			{#if available.length > 1}
				<button type="button" class="self-start rounded-lg py-1 text-sm font-bold text-ink-2 underline underline-offset-2" onclick={startSplit}>{t('sell.pay.split')}</button>
			{/if}
		{:else if total > 0}
			<p class="text-sm text-slate">{t('sell.pay.split_intro')}</p>
			<ul class="flex flex-col gap-2">
				{#each rows as row, i (row.id)}
					<li class="flex flex-wrap items-center gap-2 rounded-xl bg-wash p-2.5">
						<select class="input min-w-0 flex-1 basis-28" bind:value={row.method} aria-label={`${t('sell.pay.method')} ${i + 1}`}>
							{#each available as m (m)}<option value={m}>{methodLabel(m)}</option>{/each}
						</select>
						<input
							class="input w-28 text-right tabular"
							inputmode="decimal"
							autocomplete="off"
							placeholder="0"
							aria-label={`${t('sell.pay.amount')} ${i + 1}`}
							bind:value={row.amount}
						/>
						{#if remaining > 0}
							<button type="button" class="min-h-10 rounded-lg px-2 text-sm font-bold text-ink-2 hover:bg-surface" onclick={() => (row.amount = rupeeInput(toPaise(row.amount) + remaining))}>
								{t('sell.pay.rest')}
							</button>
						{/if}
						{#if rows.length > 1}
							<button
								type="button"
								class="grid size-10 place-items-center rounded-lg text-slate hover:bg-surface"
								aria-label={t('sell.pay.remove_row')}
								onclick={() => (rows = rows.filter((r) => r.id !== row.id))}>✕</button
							>
						{/if}
					</li>
				{/each}
			</ul>
			<Button variant="ghost" class="self-start" onclick={addRow}>+ {t('sell.pay.add_row')}</Button>

			<div
				class="flex items-center justify-between gap-3 rounded-xl p-3 font-bold {remaining === 0 ? 'bg-success-100 text-success' : 'bg-warning-100 text-warning'}"
				aria-live="polite"
			>
				<span>{remaining === 0 ? t('sell.pay.adds_up') : remaining > 0 ? t('sell.pay.left') : t('sell.pay.over')}</span>
				<span class="tabular">{rupees(Math.abs(remaining))}</span>
			</div>

			{#if needsPhone && !hasPhone}<Notice kind="warning">{t('sell.pay.udhaar_phone')}</Notice>{/if}
			{#if showUpi}
				{#if online && upiAmount > 0}{@render gatewayQr(upiAmount)}{/if}
				{#if !online || (qrError && !upiQr)}
					{#if !upiVpa}
						<Notice kind="warning">{t('sell.pay.no_upi')}</Notice>
					{:else if qr}
						<div class="flex flex-col items-center gap-2 text-center">
							<div class="w-44 rounded-xl bg-white p-2 ring-1 ring-rule [&_svg]:h-auto [&_svg]:w-full">{@html qr}</div>
							<p class="text-sm text-slate">{t('sell.pay.upi_scan', { amount: rupees(upiAmount) })}</p>
						</div>
					{/if}
				{/if}
			{/if}

			<button type="button" class="self-start rounded-lg py-1 text-sm font-bold text-ink-2 underline underline-offset-2" onclick={() => ((split = false), (rows = []))}>
				{t('sell.pay.single')}
			</button>
		{/if}

		<div class="flex flex-col gap-3 border-t border-rule pt-4">
			<label class="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl px-3 ring-1 transition {b2b ? 'bg-info-100 ring-info/30' : 'bg-paper ring-rule-2 hover:bg-wash'}">
				<input type="checkbox" role="switch" class="size-5 shrink-0 accent-ink" bind:checked={b2b} />
				<span class="font-semibold">{t('sell.b2b.toggle')}</span>
			</label>
			{#if b2b}
				<div class="grid gap-3 sm:grid-cols-2">
					<Field id="b2b-name" label={t('sell.b2b.name')} error={nameMissing && !buyerName.trim() ? t('sell.b2b.name_needed') : ''}>
						<input id="b2b-name" class="input" autocomplete="organization" maxlength="120" bind:value={buyerName} aria-invalid={nameMissing && !buyerName.trim()} />
					</Field>
					<Field
						id="b2b-gstin"
						label={t('sell.b2b.gstin')}
						hint={t('sell.b2b.gstin_hint')}
						error={gstinError || (gstinShort && gstin.length !== 15 ? t('sell.b2b.gstin_short') : '')}
					>
						<input
							id="b2b-gstin"
							class="input font-mono tracking-wider uppercase"
							autocomplete="off"
							autocapitalize="characters"
							spellcheck="false"
							maxlength="20"
							placeholder="29ABCDE1234F1Z5"
							bind:value={buyerGstin}
							aria-invalid={!!gstinError || (gstinShort && gstin.length !== 15)}
						/>
					</Field>
				</div>
				{#if taxes && gstin.length === 15 && !gstinError}
					<p class="text-sm text-slate tabular" aria-live="polite">
						{#if pricing}
							{t('sell.pricing')}
						{:else if taxes.igst}
							{t('sell.b2b.igst', { amount: rupees(taxes.igst) })}
						{:else if taxes.cgst || taxes.sgst}
							{t('sell.b2b.cgst_sgst', { cgst: rupees(taxes.cgst), sgst: rupees(taxes.sgst) })}
						{/if}
					</p>
				{/if}
			{/if}
		</div>

		<!-- Pinned to the bottom of the sheet: on a phone the cashier never has to scroll to confirm. -->
		<div
			class="sticky bottom-0 z-10 -mx-5 -mb-5 flex justify-end gap-2 border-t border-rule bg-paper px-5 pt-3 pb-[max(1.25rem,env(safe-area-inset-bottom))] sm:-mx-6 sm:-mb-6 sm:px-6 sm:pb-6"
		>
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" class="min-h-12 flex-1 text-base sm:flex-none" disabled={!canConfirm} loading={busy}>{confirmLabel}</Button>
		</div>
	</form>
</Sheet>
