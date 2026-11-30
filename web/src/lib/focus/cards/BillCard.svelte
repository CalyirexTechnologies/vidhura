<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { has, t } from '#lib/i18n/index.svelte.ts';
	import { openOutside, pendingAction } from '../session.svelte.ts';
	import { inrPaise, list, num, obj, str, type BillCard, type CardState } from '../types.ts';
	import Decide from './Decide.svelte';
	import Frame from './Frame.svelte';

	// A bill made by voice, as it moves along: "Waiting for your yes" → "Open on Table 4" → "How would you like to
	// receive it?" → its UPI QR → "Paid ₹280" → sent, with what really happened to the message.
	let {
		card,
		state: cardState,
		ondecide,
		onupi,
		onclose,
		onsay
	}: {
		card: BillCard;
		state: CardState;
		ondecide: (answer: 'yes' | 'no') => void;
		onupi?: (what: 'test_paid' | 'cancel') => void;
		onclose?: () => void;
		/** A payment method tapped: the same as saying it ("Cash"). */
		onsay?: (text: string) => void;
	} = $props();

	const hold = $derived(card.hold ? obj(card.hold.params) : {});
	const settle = $derived(card.settle ? obj(card.settle.params) : {});
	const send = $derived(card.send ? obj(card.send.params) : {});
	const upi = $derived(card.upi ?? null);
	/** The bill as it is now (a bill for an amount, or one read back by voice): lines with GST, buyer, payments. */
	const details = $derived(card.details ? obj(card.details) : null);
	const lines = $derived(
		details
			? list(details.lines).map((l) => ({ name: l.name, qty: l.qty, price_paise: num(l.unit_price_paise), gst: str(l.gst), total_paise: num(l.total_paise) }))
			: list(hold.lines).length
				? list(hold.lines)
				: list(upi?.lines)
	);
	const table = $derived(str(hold.table_name) || (upi?.table ?? '') || str(details?.resource_name));
	const buyer = $derived(str(details?.customer_name));
	const gstin = $derived(str(details?.buyer_gstin));
	const gstPaise = $derived(num(details?.gst_paise) ?? 0);
	const split = $derived(str(details?.gst_split));
	/** CGST and SGST are each half of the GST (the odd paisa goes to SGST); IGST is all of it. */
	const taxRows = $derived.by(() => {
		if (!details || gstPaise <= 0) return [];
		if (/cgst/i.test(split)) {
			const c = Math.floor(gstPaise / 2);
			return [
				{ key: 'cgst', paise: c },
				{ key: 'sgst', paise: gstPaise - c }
			];
		}
		if (/igst/i.test(split)) return [{ key: 'igst', paise: gstPaise }];
		return [{ key: 'gst', paise: gstPaise }];
	});
	const billStatus = $derived(str(details?.status));
	const confirmedTotal = $derived(num(details?.total_paise) ?? num(hold.total_paise) ?? num(settle.total_paise) ?? (upi ? upi.amount_paise : null));
	const total = $derived(confirmedTotal ?? num(hold.approx_total_paise) ?? 0);
	/** The QR is up and can still be paid. */
	const scanning = $derived(upi?.status === 'pending' && !!upi.qr);

	// The QR's countdown, ticking only while it is up; the bar shows how much of its time is left.
	let clock = $state(Date.now());
	$effect(() => {
		if (!scanning) return;
		clock = Date.now();
		const timer = setInterval(() => (clock = Date.now()), 1000);
		return () => clearInterval(timer);
	});
	const secondsLeft = $derived(upi?.expires_at ? Math.max(0, Math.ceil((Date.parse(upi.expires_at) - clock) / 1000)) : null);
	const countdown = $derived(secondsLeft === null ? '' : `${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, '0')}`);
	let firstSeen = $state<{ id: string; seconds: number } | null>(null);
	$effect(() => {
		if (upi && scanning && secondsLeft !== null && firstSeen?.id !== upi.id) firstSeen = { id: upi.id, seconds: Math.max(secondsLeft, 1) };
	});
	const timeShare = $derived(secondsLeft !== null && firstSeen && firstSeen.id === upi?.id ? Math.min(1, secondsLeft / firstSeen.seconds) : 1);

	const pending = $derived(pendingAction(card));
	const latest = $derived(card.send ?? card.settle ?? card.hold);
	const method = (m: unknown) => t(`focus.method.${['cash', 'upi', 'card', 'udhaar'].includes(str(m)) ? str(m) : 'cash'}`);
	const opened = $derived(card.hold?.status === 'done' || !!card.settle || billStatus === 'open' || billStatus === 'paid');
	const paid = $derived(card.settle?.status === 'done' || billStatus === 'paid');
	const voided = $derived(billStatus === 'void');
	const sent = $derived(card.send?.status === 'done');
	const wa = $derived(str(send.wa_url));
	const billNumber = $derived(str(settle.bill_number) || str(details?.bill_number));
	const paidBy = $derived(str(settle.method) || str(list(details?.payments)[0]?.method));
	const delivery = $derived(str(send.delivery));
	const billUrl = $derived(str(details?.bill_url));
	/** How it can be paid here, asked once the open bill is saved (no QR until UPI is chosen). */
	const payOptions = $derived(billStatus === 'open' ? list(details?.pay_options).map((o) => str(o.method)) : []);

	// What happened to the bill once sent: WhatsApp's own status when there is one, else what the send said.
	const isEmail = $derived(delivery.startsWith('email') || str(send.to).includes('@'));
	const msgStatus = $derived.by(() => {
		const s = str(send.status);
		if (['queued', 'sent', 'delivered', 'read', 'held', 'failed'].includes(s)) return s;
		if (delivery === 'sent' || delivery === 'email') return 'sent';
		if (delivery === 'held' || delivery === 'email_not_configured') return 'held';
		if (delivery === 'failed' || delivery === 'email_failed') return 'failed';
		if (delivery === 'link') return 'link';
		return 'sent';
	});
	const msgOk = $derived(['queued', 'sent', 'delivered', 'read'].includes(msgStatus));
	const msgWord = $derived.by(() => {
		if (msgStatus === 'link') return t('focus.bill.sent_wa');
		if (isEmail && msgStatus === 'sent') return has('msg.status.email_sent') ? t('msg.status.email_sent') : t('focus.bill.sent_email');
		return has(`msg.status.${msgStatus}`) ? t(`msg.status.${msgStatus}`) : msgStatus;
	});
	/** Why it was held back or failed, in words (never only a colour). */
	const msgReason = $derived.by(() => {
		if (msgOk) return '';
		const note = str(send.status_note);
		if (note) return note;
		return delivery && has(`focus.bill.delivery_${delivery}`) ? t(`focus.bill.delivery_${delivery}`) : '';
	});
	const pretty = (v: string) => (/^\+91\d{10}$/.test(v) ? `+91 ${v.slice(3, 8)} ${v.slice(8)}` : v);

	const status = $derived.by(() => {
		if (pending) {
			if (pending.kind === 'settle_bill') return t('focus.bill.waiting_pay', { amount: inrPaise(num(settle.total_paise) ?? total), method: method(settle.method) });
			if (pending.kind === 'send_bill') return t('focus.bill.waiting_send', { to: pretty(str(send.to)) });
			return t('focus.bill.waiting_open');
		}
		if (voided) return t('focus.bill.voided');
		if (latest?.status === 'cancelled') return t('focus.bill.cancelled');
		if (latest?.status === 'failed') return t('focus.bill.failed');
		if (paid) return t('focus.bill.paid_by', { method: method(paidBy) });
		if (card.hold?.status === 'done' || billStatus === 'open') return table ? t('focus.bill.open_on', { table }) : t('focus.bill.kept_open');
		return '';
	});
	const steps = $derived([
		{ key: 'open', done: opened },
		{ key: 'paid', done: paid },
		{ key: 'sent', done: sent && msgOk }
	]);
	const stepNow = $derived(steps.findIndex((s) => !s.done));
	const title = $derived(
		buyer || table || card.place || (card.hold ? t('focus.bill.counter') : billNumber ? t('focus.bill.number', { number: billNumber }) : t('focus.bill.counter'))
	);
	const meta = $derived(
		[billNumber && title !== t('focus.bill.number', { number: billNumber }) ? t('focus.bill.number', { number: billNumber }) : '', gstin ? t('focus.bill.gstin', { gstin }) : '']
			.filter(Boolean)
			.join(' · ')
	);
	const paidAt = $derived.by(() => {
		const at = str(details?.paid_at);
		if (!at) return '';
		const d = new Date(at);
		return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
	});
	const quietStatus = $derived(latest?.status === 'cancelled' || latest?.status === 'failed' || voided);
</script>

{#snippet payIcon(m: string)}
	<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
		{#if m === 'upi'}
			<path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4z" /><path d="M14 14h2v2h-2zM18 14h2M14 18h2M18 18h2v2" />
		{:else if m === 'card'}
			<rect x="3" y="5.5" width="18" height="13" rx="2.5" /><path d="M3 10h18M7 15h3" />
		{:else if m === 'udhaar'}
			<path d="M6 3.5h10.5A1.5 1.5 0 0 1 18 5v14.5a1 1 0 0 1-1 1H6.5A1.5 1.5 0 0 1 5 19V4.5a1 1 0 0 1 1-1z" /><path d="M9 8h6M9 11.5h6M9 15h3.5" />
		{:else}
			<rect x="2.5" y="6" width="19" height="12" rx="2" /><circle cx="12" cy="12" r="2.6" /><path d="M6 9.5v5M18 9.5v5" />
		{/if}
	</svg>
{/snippet}

{#snippet lineItems()}
	{#if lines.length}
		<ul class="space-y-2.5">
			{#each lines as line, i (i)}
				{@const qty = num(line.qty) ?? 1}
				{@const each = num(line.price_paise)}
				<li class="flex items-baseline gap-3">
					<span class="w-7 shrink-0 text-[0.8125rem] text-[var(--focus-mute)] tabular-nums">{formatNumber(qty)}×</span>
					<span class="min-w-0 flex-1">
						<span class="block truncate text-[0.9375rem] text-white">{str(line.name)}</span>
						{#if str(line.gst) || (qty > 1 && each)}
							<span class="block text-xs text-[var(--focus-mute)]"
								>{[qty > 1 && each ? `${inrPaise(each)} × ${formatNumber(qty)}` : '', str(line.gst) ? `GST ${str(line.gst)}` : ''].filter(Boolean).join(' · ')}</span
							>
						{/if}
					</span>
					<span class="shrink-0 text-[0.9375rem] text-[var(--focus-ink-2)] tabular-nums">{inrPaise(num(line.total_paise) ?? (each ?? 0) * qty)}</span>
				</li>
			{/each}
		</ul>
	{/if}
	{#if taxRows.length && details}
		<dl class="mt-4 space-y-1.5 border-t border-dashed border-white/15 pt-3 text-[0.8125rem] text-[var(--focus-mute)]">
			<div class="flex items-baseline justify-between gap-3">
				<dt>{t('focus.bill.taxable')}</dt>
				<dd class="tabular-nums">{inrPaise(num(details.taxable_paise))}</dd>
			</div>
			{#each taxRows as r (r.key)}
				<div class="flex items-baseline justify-between gap-3">
					<dt>{t(`focus.bill.${r.key}`)}</dt>
					<dd class="tabular-nums">{inrPaise(r.paise)}</dd>
				</div>
			{/each}
		</dl>
	{/if}
	<div class="mt-3 flex items-end justify-between gap-3 border-t border-dashed border-white/15 pt-3">
		<span class="pb-1 text-sm text-[var(--focus-mute)]">{confirmedTotal !== null ? t('focus.bill.total') : t('focus.bill.about')}</span>
		<span class="text-[2rem] leading-none font-semibold tracking-[-0.03em] text-white tabular-nums">{inrPaise(total)}</span>
	</div>
{/snippet}

<Frame title={t('focus.v.bill')} {onclose} urgent={!!pending}>
	<!-- Who it's for, and Open → Paid → Sent -->
	<div class="min-w-0">
		<p class="truncate text-[1.375rem] leading-tight font-semibold tracking-tight text-white">{title}</p>
		{#if meta}<p class="mt-0.5 truncate text-xs text-[var(--focus-mute)] tabular-nums">{meta}</p>{/if}
	</div>
	<ol class="mt-3.5 grid grid-cols-3 gap-1.5" aria-label={status || t('focus.v.bill')}>
		{#each steps as s, i (s.key)}
			<li class="min-w-0" aria-current={i === stepNow ? 'step' : undefined}>
				<span
					class="block h-[3px] rounded-full transition-colors duration-500 {s.done
						? 'bg-[var(--focus-amber)]'
						: i === stepNow && !quietStatus
							? 'bg-[var(--focus-amber)]/35'
							: 'bg-white/[0.12]'}"
					aria-hidden="true"
				></span>
				<span class="mt-1.5 flex items-center gap-1 text-[0.6875rem] font-medium {s.done ? 'text-white' : 'text-[var(--focus-mute)]'}">
					{#if s.done}
						<svg viewBox="0 0 24 24" class="size-3 shrink-0 text-[var(--focus-amber)]" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
							><path d="M5 12.5l4.5 4.5L19 7.5" /></svg
						>
					{/if}
					<span class="truncate">{t(`focus.bill.step_${s.key}`)}</span>
				</span>
			</li>
		{/each}
	</ol>

	{#if paid && !voided}
		<!-- The moment it is paid: a soft check, the amount, and how. -->
		<div class="bill-paid mt-4 flex items-center gap-4 rounded-2xl bg-[var(--focus-amber)]/[0.09] px-4 py-3.5 ring-1 ring-[var(--focus-amber)]/25 ring-inset" role="status">
			<svg viewBox="0 0 52 52" class="bill-paid-mark size-12 shrink-0 text-[var(--focus-amber)]" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
				<circle class="bill-paid-ring" cx="26" cy="26" r="23" stroke-width="2.5" />
				<path class="bill-paid-tick" d="M15.5 27l7 7 14-15" stroke-width="3.5" />
			</svg>
			<div class="min-w-0">
				<p class="text-[1.5rem] leading-tight font-semibold tracking-tight text-white tabular-nums">{t('focus.bill.paid_amount', { amount: inrPaise(total) })}</p>
				<p class="mt-0.5 truncate text-[0.8125rem] text-[var(--focus-ink-2)]">
					{[t('focus.bill.by_method', { method: method(paidBy) }), paidAt].filter(Boolean).join(' · ')}
				</p>
			</div>
		</div>
	{/if}

	{#if scanning && upi && !paid}
		<!-- The customer scans this; the screen closes the bill by itself once it is paid. -->
		<div class="mt-4 rounded-[1.25rem] bg-white/[0.045] ring-1 ring-white/10 ring-inset">
			<div class="flex items-center justify-between gap-3 px-4 pt-3.5">
				<p class="min-w-0 text-[0.8125rem] text-[var(--focus-ink-2)]">{t('focus.upi.scan')}</p>
				{#if upi.sandbox}
					<span class="shrink-0 rounded-full px-2.5 py-1 text-[0.6875rem] font-semibold tracking-wide text-[var(--focus-gold)] uppercase ring-1 ring-[var(--focus-gold)]/45 ring-inset"
						>{t('focus.upi.test_badge')}</span
					>
				{/if}
			</div>
			<div class="flex flex-col items-center px-4 pt-3 pb-4">
				<div class="rounded-[1.1rem] bg-white p-3 shadow-[0_24px_60px_-24px_rgb(0_0_0_/_0.9)]">
					<img src={upi.qr} alt={t('focus.upi.alt', { amount: inrPaise(upi.amount_paise) })} class="block size-[min(14rem,58vw)] [image-rendering:pixelated] sm:size-60" />
				</div>
				<p class="mt-4 text-[2.25rem] leading-none font-semibold tracking-[-0.03em] text-white tabular-nums">{inrPaise(upi.amount_paise)}</p>
				{#if table}<p class="mt-1.5 text-sm text-[var(--focus-mute)]">{table}</p>{/if}
				<div class="mt-4 w-full max-w-[18.5rem]">
					<div class="h-1 overflow-hidden rounded-full bg-white/10" aria-hidden="true">
						<div class="h-full rounded-full bg-[var(--focus-amber)] transition-[width] duration-1000 ease-linear motion-reduce:transition-none" style:width="{timeShare * 100}%"></div>
					</div>
					<p class="mt-2 flex items-center justify-between gap-3 text-xs text-[var(--focus-mute)]">
						<span class="flex items-center gap-1.5 whitespace-nowrap"><span class="focus-spin" style="width: 0.75rem; height: 0.75rem; border-width: 1.5px" aria-hidden="true"></span>{t('focus.upi.waiting')}</span>
						{#if countdown}<span class="whitespace-nowrap tabular-nums" aria-live="off">{t('focus.upi.expires', { time: countdown })}</span>{/if}
					</p>
				</div>
			</div>
			<div class="border-t border-white/[0.08] px-4 pt-3 pb-2">
				{#if upi.sandbox}
					<p class="text-center text-xs text-[var(--focus-mute)]">{t('focus.upi.test')}</p>
					<button class="focus-yes mt-2.5 w-full" disabled={!!cardState.busy} onclick={() => onupi?.('test_paid')}>
						{#if cardState.busy === 'yes'}<span class="focus-spin" aria-hidden="true"></span>{/if}
						{t('focus.upi.test_paid')}
					</button>
				{/if}
				<div class="flex justify-center">
					<button class="focus-link" disabled={!!cardState.busy} onclick={() => onupi?.('cancel')}>{t('focus.upi.cancel')}</button>
				</div>
			</div>
		</div>
		{#if cardState.error}<p class="mt-2 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{cardState.error}</p>{/if}
	{:else if upi && !paid && upi.status !== 'pending'}
		<p class="mt-4 text-sm font-medium {upi.status === 'paid' ? 'text-[var(--focus-amber)]' : 'text-[var(--focus-mute)]'}">
			{upi.status === 'paid' ? t('focus.upi.settling') : t(`focus.upi.${['expired', 'cancelled', 'failed'].includes(upi.status) ? upi.status : 'failed'}`)}
		</p>
	{/if}

	<div class="mt-5">{@render lineItems()}</div>

	{#if sent}
		<!-- What really happened to the message: sent ✓, delivered ✓✓, read, or held back and why. -->
		<div class="mt-4 rounded-2xl bg-white/[0.05] px-4 py-3 ring-1 ring-white/10 ring-inset">
			<div class="flex items-center gap-3">
				<svg viewBox="0 0 24 24" class="size-5 shrink-0 text-[var(--focus-ink-2)]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
					{#if isEmail}<rect x="3" y="5.5" width="18" height="13" rx="2" /><path d="m4 7 8 6 8-6" />{:else}<path
							d="M4.5 19.5l1.2-3.6A7.5 7.5 0 1 1 8.6 18.6z"
						/>{/if}
				</svg>
				<div class="min-w-0 flex-1">
					<p class="truncate text-sm font-medium text-white">{isEmail ? t('focus.bill.msg_email') : t('focus.bill.msg_wa')}</p>
					{#if str(send.to)}<p class="truncate text-xs text-[var(--focus-mute)] tabular-nums">{t('focus.bill.msg_to', { to: pretty(str(send.to)) })}</p>{/if}
				</div>
				<span
					class="flex shrink-0 items-center gap-1 text-[0.8125rem] font-semibold {msgOk
						? msgStatus === 'read'
							? 'text-[var(--focus-amber)]'
							: 'text-[var(--focus-ink-2)]'
						: msgStatus === 'failed'
							? 'text-[var(--focus-hot)]'
							: 'text-[var(--focus-gold)]'}"
				>
					{#if msgOk && msgStatus !== 'queued'}
						<svg viewBox="0 0 24 16" class="h-3.5 w-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
							<path d="M1.5 8.5l3.8 3.8L13.5 4" />{#if msgStatus === 'delivered' || msgStatus === 'read'}<path d="M10.8 10.8l1.5 1.5L20.5 4" />{/if}
						</svg>
					{/if}
					{msgWord}
				</span>
			</div>
			{#if msgReason}<p class="mt-2 text-[0.8125rem] leading-snug text-[var(--focus-ink-2)]">{msgReason}</p>{/if}
		</div>
		{#if wa}
			<button class="focus-yes mt-3 w-full" onclick={() => openOutside(wa)}>{t('focus.bill.open_wa')}</button>
		{/if}
	{/if}

	{#if !pending && status && !paid && !(scanning && !paid)}
		<p class="mt-4 flex items-center gap-2 text-sm font-medium {quietStatus ? 'text-[var(--focus-mute)]' : 'text-[var(--focus-amber)]'}">
			<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
				>{#if !quietStatus}<path d="m5 10.5 3.2 3L15 6.5" />{:else}<path d="M6 6l8 8M14 6l-8 8" />{/if}</svg
			>
			{status}
		</p>
	{/if}

	{#if payOptions.length && !pending && !scanning}
		<!-- "How would you like to receive it?": said, or tapped (the same as saying it). -->
		<div class="mt-4 rounded-2xl bg-white/[0.04] p-4 ring-1 ring-white/10 ring-inset">
			<p class="text-[1.0625rem] leading-snug font-medium text-white">{t('focus.pay.ask')}</p>
			<div class="mt-3 grid grid-cols-2 gap-2 {payOptions.length >= 4 ? 'sm:grid-cols-4' : payOptions.length === 3 ? 'sm:grid-cols-3' : ''}">
				{#each payOptions as m (m)}
					<button
						class="flex min-h-[4.25rem] flex-col items-start justify-between gap-2 rounded-xl bg-white/[0.06] px-3.5 py-3 text-left ring-1 ring-white/10 transition-colors ring-inset hover:bg-white/[0.11]"
						onclick={() => onsay?.(t(`focus.pay.say_${m}`))}
					>
						<span class="text-[var(--focus-amber)]">{@render payIcon(m)}</span>
						<span class="text-[0.9375rem] font-semibold text-white">{t(`focus.pay.${m}`)}</span>
					</button>
				{/each}
			</div>
			{#if payOptions.includes('card')}<p class="mt-2.5 text-xs text-[var(--focus-mute)]">{t('focus.pay.card_note')}</p>{/if}
		</div>
	{/if}
	{#if paid && billUrl}
		<a class="focus-link mt-2 inline-flex" href={billUrl} target="_blank" rel="noopener">{t('focus.bill.view')}</a>
	{/if}
	{#if pending}
		<!-- "Take ₹280 by cash?" / "Send it to …?" (a new bill's question is the Yes/No prompt itself) -->
		{#if pending.kind !== 'hold_bill'}<p class="mt-4 text-[1.0625rem] leading-snug font-medium text-white">{status}</p>{/if}
		<Decide state={cardState} {ondecide} />
	{:else if cardState.error && !(scanning && !paid)}
		<p class="mt-2 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{cardState.error}</p>
	{/if}
</Frame>

<style>
	/* "Paid": the ring draws, then the tick, and the panel settles in. Nothing moves for reduced motion. */
	.bill-paid {
		animation: bill-paid-in 0.55s cubic-bezier(0.22, 0.8, 0.2, 1) both;
	}
	.bill-paid-ring {
		stroke-dasharray: 145;
		stroke-dashoffset: 145;
		animation: bill-draw 0.6s 0.1s cubic-bezier(0.65, 0, 0.35, 1) forwards;
	}
	.bill-paid-tick {
		stroke-dasharray: 34;
		stroke-dashoffset: 34;
		animation: bill-draw 0.35s 0.6s cubic-bezier(0.65, 0, 0.35, 1) forwards;
	}
	@keyframes bill-draw {
		to {
			stroke-dashoffset: 0;
		}
	}
	@keyframes bill-paid-in {
		from {
			opacity: 0;
			transform: translateY(6px) scale(0.98);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.bill-paid,
		.bill-paid-ring,
		.bill-paid-tick {
			animation: none;
			stroke-dashoffset: 0;
		}
	}
</style>
