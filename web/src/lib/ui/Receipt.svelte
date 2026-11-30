<script lang="ts">
	// The bill. One layout for the screen, the 80 mm thermal print (window.print) and the customer's copy.
	import QRCode from 'qrcode';
	import { adOf } from '#lib/display/ad.ts';
	import ReceiptAd from '#lib/display/ReceiptAd.svelte';
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { modeLabel } from '#lib/receipt/modes.ts';
	import { stateLabel } from '#lib/receipt/states.ts';
	import type { Receipt } from '#lib/receipt/types.ts';

	// A paid bill may carry an ad (own promotion or partner brand) printed above the footer; null when there is none.
	let { receipt }: { receipt: Receipt & { ad?: unknown } } = $props();
	const ad = $derived(adOf(receipt.ad));

	let qr = $state('');
	$effect(() => {
		const uri = receipt.upi?.uri;
		// "Scan to pay" only makes sense while the bill is still unpaid.
		if (!uri || receipt.status !== 'open') {
			qr = '';
			return;
		}
		QRCode.toString(uri, { type: 'svg', margin: 0, width: 96 }).then((svg) => (qr = svg));
	});

	// "Rate your visit": a paid bill carries a signed link to the customer's feedback page (empty otherwise).
	let rateQr = $state('');
	$effect(() => {
		const path = receipt.feedback_path;
		if (!path || receipt.status !== 'paid' || typeof location === 'undefined') {
			rateQr = '';
			return;
		}
		QRCode.toString(`${location.origin}${path}`, { type: 'svg', margin: 0, width: 112, errorCorrectionLevel: 'M', color: { dark: '#000000', light: '#ffffff' } }).then((svg) => (rateQr = svg));
	});

	const when = $derived(
		receipt.date
			? new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(receipt.date))
			: ''
	);
	const methodLabel = (m: string) => t(`pay.${m}`);
	// A plain counter sale needs no "order type" line; takeaway, delivery, dine-in and the rest do.
	const orderType = $derived(receipt.mode && receipt.mode !== 'counter' ? modeLabel(receipt.mode, receipt.mode_label) : '');
</script>

<article class="receipt-print mx-auto w-full max-w-[22rem] bg-white px-5 py-6 font-mono text-[12.5px] leading-snug text-black">
	{#if receipt.token}
		<div class="mb-3 border-2 border-black py-1 text-center">
			<p class="text-[11px] font-bold tracking-widest uppercase">{t('receipt.token')}{orderType ? ` · ${orderType}` : ''}</p>
			<p class="text-5xl leading-none font-extrabold">{receipt.token}</p>
		</div>
	{/if}
	<header class="text-center">
		<p class="text-base font-extrabold tracking-wide uppercase">{receipt.business.name}</p>
		{#if receipt.business.legal_name && receipt.business.legal_name !== receipt.business.name}
			<p>{receipt.business.legal_name}</p>
		{/if}
		<p>{receipt.location.name}</p>
		{#if receipt.location.address}<p>{receipt.location.address}</p>{/if}
		<p>{receipt.location.city}{receipt.location.pincode ? ` ${receipt.location.pincode}` : ''}</p>
		{#if receipt.location.phone}<p>{receipt.location.phone}</p>{/if}
		{#if receipt.location.gstin}<p>GSTIN {receipt.location.gstin}</p>{/if}
		{#if receipt.location.fssai}<p>FSSAI {receipt.location.fssai}</p>{/if}
		<p class="mt-2 font-extrabold uppercase">{receipt.title}</p>
		{#if receipt.status === 'void'}
			<p class="mt-1 border border-black px-2 py-0.5 font-extrabold uppercase">{t('receipt.cancelled')}</p>
		{/if}
	</header>

	<hr class="my-2 border-dashed border-black" />
	<div class="flex justify-between gap-2"><span>{t('receipt.bill_no')}</span><span class="font-bold">{receipt.bill_number || '—'}</span></div>
	<div class="flex justify-between gap-2"><span>{t('receipt.date')}</span><span>{when}</span></div>
	{#if orderType && !receipt.token}<div class="flex justify-between gap-2"><span>{t('receipt.order_type')}</span><span class="font-bold">{orderType}</span></div>{/if}
	{#if receipt.resource}<div class="flex justify-between gap-2"><span>{t('receipt.for')}</span><span>{receipt.resource}</span></div>{/if}
	{#if receipt.cashier}<div class="flex justify-between gap-2"><span>{t('receipt.cashier')}</span><span>{receipt.cashier}</span></div>{/if}
	{#if receipt.customer.name || receipt.customer.phone}
		<div class="flex justify-between gap-2"><span>{t('receipt.customer')}</span><span>{receipt.customer.name} {receipt.customer.phone}</span></div>
	{/if}
	{#if receipt.buyer_gstin}
		<div class="flex justify-between gap-2"><span>{t('receipt.buyer_gstin')}</span><span>{receipt.buyer_gstin}</span></div>
		{#if receipt.place_of_supply}
			<div class="flex justify-between gap-2"><span class="shrink-0">{t('receipt.place_of_supply')}</span><span class="text-right">{stateLabel(receipt.place_of_supply)}</span></div>
		{/if}
	{/if}

	<hr class="my-2 border-dashed border-black" />
	<table class="w-full">
		<thead>
			<tr class="text-left">
				<th class="font-bold">{t('receipt.item')}</th>
				<th class="text-right font-bold">{t('receipt.qty')}</th>
				<th class="text-right font-bold">{t('receipt.amount')}</th>
			</tr>
		</thead>
		<tbody>
			{#each receipt.lines as line, i (i)}
				<tr class="align-top">
					<td class="pt-1">
						{line.name}
						<span class="block text-[11px]">@ {rupees(line.unit_price_paise)}{line.hsn ? ` · HSN ${line.hsn}` : ''}{line.tax_pct ? ` · ${line.tax_pct}%` : ''}</span>
					</td>
					<td class="pt-1 text-right">{line.qty}</td>
					<td class="pt-1 text-right">{rupees(line.total_paise, { decimals: true })}</td>
				</tr>
			{/each}
		</tbody>
	</table>

	<hr class="my-2 border-dashed border-black" />
	{#if receipt.totals.discount_paise}
		<div class="flex justify-between"><span>{t('receipt.subtotal')}</span><span>{rupees(receipt.totals.gross_paise, { decimals: true })}</span></div>
		<div class="flex justify-between">
			<span>{t('receipt.discount')}{receipt.offer_code ? ` (${receipt.offer_code})` : ''}</span><span>−{rupees(receipt.totals.discount_paise, { decimals: true })}</span>
		</div>
		{#if receipt.discount_reason && receipt.discount_reason !== `Offer ${receipt.offer_code}`}<p class="text-[11px]">{receipt.discount_reason}</p>{/if}
	{/if}
	{#if receipt.totals.cgst_paise || receipt.totals.sgst_paise || receipt.totals.igst_paise}
		<div class="flex justify-between"><span>{t('receipt.taxable')}</span><span>{rupees(receipt.totals.taxable_paise, { decimals: true })}</span></div>
		{#each receipt.tax_breakup.filter((r) => r.rate_pct > 0) as row (row.rate_pct)}
			{#if row.igst_paise}
				<div class="flex justify-between"><span>IGST {row.rate_pct}%</span><span>{rupees(row.igst_paise, { decimals: true })}</span></div>
			{:else}
				<div class="flex justify-between"><span>CGST {row.rate_pct / 2}%</span><span>{rupees(row.cgst_paise, { decimals: true })}</span></div>
				<div class="flex justify-between"><span>SGST {row.rate_pct / 2}%</span><span>{rupees(row.sgst_paise, { decimals: true })}</span></div>
			{/if}
		{/each}
	{/if}
	{#if receipt.totals.round_off_paise}
		<div class="flex justify-between"><span>{t('receipt.round_off')}</span><span>{rupees(receipt.totals.round_off_paise, { decimals: true })}</span></div>
	{/if}
	<div class="mt-1 flex justify-between text-base font-extrabold"><span>{t('receipt.total')}</span><span>{rupees(receipt.totals.total_paise, { decimals: true })}</span></div>
	<p class="mt-1 text-[11px]">{receipt.amount_in_words}</p>

	{#if receipt.payments.length}
		<hr class="my-2 border-dashed border-black" />
		{#each receipt.payments as p, i (i)}
			<div class="flex justify-between"><span>{methodLabel(p.method)}</span><span>{rupees(p.amount_paise, { decimals: true })}</span></div>
			{#if p.change_paise}
				<div class="flex justify-between text-[11px]"><span>{t('receipt.tendered')} {rupees(p.tendered_paise)}</span><span>{t('receipt.change')} {rupees(p.change_paise)}</span></div>
			{/if}
		{/each}
	{/if}
	{#if receipt.totals.refunded_paise}
		<div class="flex justify-between"><span>{t('receipt.refunded')}</span><span>−{rupees(receipt.totals.refunded_paise, { decimals: true })}</span></div>
	{/if}
	{#if receipt.void_reason}<p class="mt-1">{t('receipt.reason')}: {receipt.void_reason}</p>{/if}

	{#if qr}
		<div class="mt-3 flex items-center gap-3">
			<div class="size-24 shrink-0 [&_svg]:size-full">{@html qr}</div>
			<p class="text-[11px]">{t('receipt.scan_to_pay')}<br /><span class="font-bold">{receipt.upi?.vpa}</span></p>
		</div>
	{/if}

	{#if rateQr}
		<!-- Stacked and centred, so it prints the same on 58 mm and 80 mm rolls. -->
		<div class="mt-3 flex flex-col items-center gap-1.5 border-t border-dashed border-black pt-3 text-center break-inside-avoid">
			<p class="text-[12.5px] font-extrabold">{t('receipt.rate_visit')}</p>
			<div class="size-28 bg-white [&_svg]:size-full">{@html rateQr}</div>
			<p class="max-w-[16rem] text-[11px]">{t('receipt.rate_scan')}</p>
		</div>
	{/if}

	{#if ad}<ReceiptAd {ad} />{/if}

	<p class="mt-2 text-center font-bold">{receipt.footer}</p>
</article>
