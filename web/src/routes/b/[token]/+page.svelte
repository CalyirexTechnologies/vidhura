<script lang="ts">
	// The customer's bill: the page the WhatsApp link opens. Public: no sign-in, no app shell. The signed token in the
	// link is the key (backend sales/views.py PublicBillView). Plain fetch, so nothing of a signed-in session is sent.
	import { page } from '$app/state';
	import QRCode from 'qrcode';
	import { onMount, tick } from 'svelte';
	import { adOf } from '#lib/display/ad.ts';
	import AdCard from '#lib/display/AdCard.svelte';
	import { rupees } from '#lib/format.ts';
	import { i18n, LANGS, t } from '#lib/i18n/index.svelte.ts';
	import { asReceipt, type Receipt as ReceiptData } from '#lib/receipt/types.ts';
	import Receipt from '#lib/ui/Receipt.svelte';

	type Bill = { business: string; location: string; receipt: ReceiptData; points: number | null; rate_path: string; public_base?: string };

	const token = $derived(page.params.token ?? '');
	// ?card=1: the bill as one phone-sized card, the picture sent on WhatsApp and in the email (messaging/billcard.py).
	const card = $derived(page.url.searchParams.get('card') === '1');
	// The picture's height in CSS pixels (&h=…): the card fills exactly that, whatever the headless window reports.
	const cardH = $derived(Math.min(4000, Math.max(0, Number(page.url.searchParams.get('h')) || 0)));
	let cardEl = $state<HTMLElement | null>(null);
	let rateQr = $state('');

	let bill = $state<Bill | null>(null);
	let view = $state<'loading' | 'ok' | 'bad' | 'offline'>('loading');
	let problem = $state('');

	onMount(() => {
		// First visit on this phone: follow the phone's language when we have it.
		let stored: string | null = null;
		try {
			stored = localStorage.getItem('eq.lang');
		} catch {
			// storage blocked
		}
		if (!stored && !card) {
			const wanted = (navigator.languages ?? [navigator.language]).map((l) => l.slice(0, 2)).find((l) => LANGS.some((x) => x.code === l));
			if (wanted) i18n.set(wanted);
		}
		load();
	});

	async function load() {
		view = 'loading';
		try {
			const r = await fetch(`/api/public/bills/${encodeURIComponent(token)}/${card ? '?card=1' : ''}`, { credentials: 'omit', headers: { Accept: 'application/json' } });
			if (r.status === 429) {
				problem = t('ebill.busy');
				view = 'offline';
				return;
			}
			if (!r.ok) {
				view = 'bad';
				return;
			}
			const data = (await r.json()) as Bill;
			bill = { ...data, receipt: asReceipt(data.receipt) };
			if (card && data.public_base && data.rate_path) {
				rateQr = await QRCode.toString(`${data.public_base}${data.rate_path}`, { type: 'svg', margin: 0, width: 96, errorCorrectionLevel: 'M', color: { dark: '#1d1a16', light: '#ffffff' } });
			}
			view = 'ok';
			if (card) fitCard();
		} catch {
			problem = t('ebill.offline_public');
			view = 'offline';
		}
	}

	const receipt = $derived(bill?.receipt ?? null);
	// The bill's own "scan to rate" QR is for paper; on a phone the big button does that job. The bill's ad shows as a
	// card below the bill here (with a copy button and its link), not as the printed box inside it.
	const onScreen = $derived(receipt ? { ...receipt, feedback_path: '', ad: null } : null);
	const ad = $derived(adOf((bill?.receipt as { ad?: unknown } | undefined)?.ad));
	const firstName = $derived((receipt?.customer.name ?? '').trim().split(/\s+/)[0] ?? '');
	const when = $derived.by(() => {
		if (!receipt?.date) return '';
		const d = new Date(receipt.date);
		return Number.isNaN(d.getTime()) ? '' : new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }).format(d);
	});
	// The picture has a fixed size: a taller bill shrinks to fit it, a shorter one lets the card stretch.
	async function fitCard() {
		await tick();
		const el = cardEl;
		if (!el) return;
		el.style.minHeight = '0';
		const natural = el.scrollHeight;
		el.style.minHeight = '';
		const room = cardH || window.innerHeight;
		if (natural > room) (el.style as CSSStyleDeclaration & { zoom: string }).zoom = String(Math.max(0.6, room / natural));
		document.documentElement.dataset.cardReady = '1';
	}

	const tax = $derived(receipt ? receipt.totals.cgst_paise + receipt.totals.sgst_paise + receipt.totals.igst_paise : 0);
	// Prices with GST inside (most counters): say "includes GST" so the lines add up.
	const taxIncluded = $derived(
		receipt
			? Math.abs(receipt.totals.gross_paise - receipt.totals.discount_paise + receipt.totals.round_off_paise - receipt.totals.total_paise) <
					Math.abs(receipt.totals.gross_paise - receipt.totals.discount_paise + tax + receipt.totals.round_off_paise - receipt.totals.total_paise)
			: false
	);
	const taxRate = $derived(receipt && receipt.tax_breakup.length === 1 ? receipt.tax_breakup[0].rate_pct : null);
	const methods = $derived.by(() => {
		const seen: string[] = [];
		for (const p of receipt?.payments ?? []) {
			const word = t(`ebill.method_${p.method}`);
			if (!seen.includes(word)) seen.push(word);
		}
		return seen.join(' + ');
	});
	const initial = $derived((bill?.business ?? '').trim().charAt(0).toUpperCase() || '₹');
	const STAR = 'M12 2.6l2.9 6 6.5.8-4.8 4.5 1.2 6.5L12 17.3l-5.8 3.1 1.2-6.5L2.6 9.4l6.5-.8L12 2.6Z';
</script>

<svelte:head>
	<title>{bill?.business ? `${t('ebill.page_title')} · ${bill.business}` : t('ebill.page_title')}</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<!-- ?card=1 is this same page as one picture (sent on WhatsApp and in the email): no buttons, just the bill and its ad. -->
<div bind:this={cardEl} style:min-height={card && cardH ? `${cardH}px` : undefined} class="min-h-dvh bg-[radial-gradient(120%_50%_at_50%_0%,var(--color-accent-100),var(--color-wash)_70%)] px-4 pt-5 print:bg-white print:p-0 {card ? 'pb-6' : 'pb-12'}">
	<div class="mx-auto flex w-full max-w-md flex-col gap-5">
		{#if !card}
		<nav class="flex justify-end print:hidden" aria-label={t('common.language')}>
			<ul class="flex gap-1 rounded-full bg-paper/80 p-1 ring-1 ring-rule backdrop-blur">
				{#each LANGS as l (l.code)}
					<li>
						<button
							type="button"
							lang={l.code}
							aria-pressed={i18n.lang === l.code}
							onclick={() => i18n.set(l.code)}
							class="min-h-9 rounded-full px-3 text-sm font-bold transition {i18n.lang === l.code ? 'bg-ink text-paper' : 'text-ink-2 hover:bg-surface'}"
						>{l.label}</button>
					</li>
				{/each}
			</ul>
		</nav>
		{/if}

		{#if view === 'loading'}
			<div class="flex flex-col items-center gap-3 rounded-3xl bg-paper p-10 text-slate ring-1 ring-rule" role="status">
				<span class="size-6 animate-spin rounded-full border-2 border-slate border-r-transparent" aria-hidden="true"></span>
				{t('common.loading')}
			</div>
		{:else if view === 'bad'}
			<section class="flex flex-col items-center gap-3 rounded-3xl bg-paper px-6 py-10 text-center ring-1 ring-rule">
				<span class="grid size-14 place-items-center rounded-full bg-surface text-slate" aria-hidden="true">
					<svg viewBox="0 0 24 24" class="size-7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
						><path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z" /><path d="M9 8h6M9 12h6M9 16h3" /></svg
					>
				</span>
				<h1 class="text-3xl">{t('ebill.bad_title')}</h1>
				<p class="text-ink-2">{t('ebill.bad_body')}</p>
			</section>
		{:else if view === 'offline'}
			<section class="flex flex-col items-center gap-4 rounded-3xl bg-paper px-6 py-10 text-center ring-1 ring-rule">
				<p class="text-ink-2">{problem}</p>
				<button type="button" class="min-h-11 rounded-lg bg-ink px-5 font-bold text-paper" onclick={load}>{t('common.retry')}</button>
			</section>
		{:else if bill && receipt && onScreen}
			<header class="flex items-center gap-3 px-1 print:hidden">
				<span class="grid size-12 shrink-0 place-items-center rounded-2xl bg-accent text-xl font-extrabold text-paper shadow-md" aria-hidden="true">{initial}</span>
				<div class="min-w-0">
					<p class="truncate font-extrabold">{bill.business}</p>
					<p class="truncate text-sm text-slate">{bill.location}</p>
				</div>
			</header>

			<section class="flex flex-col gap-5 rounded-3xl bg-paper p-6 shadow-lg ring-1 ring-rule print:hidden">
				<div>
					<p class="mb-1 font-semibold text-accent-txt">{firstName ? t('ebill.thanks_name', { name: firstName }) : t('ebill.thanks')}</p>
					<h1 class="text-[2.75rem] leading-none tabular">{rupees(receipt.totals.total_paise)}</h1>
					<p class="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate">
						<span class="inline-flex items-center gap-1 rounded-full bg-success-100 px-2 py-0.5 text-xs font-bold text-success">
							<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true"><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg>
							{t('ebill.paid_on', { when })}
						</span>
						{#if receipt.bill_number}<span class="tabular">{t('ebill.bill_no', { number: receipt.bill_number })}</span>{/if}
					</p>
				</div>

				{#if card}
					<div class="flex items-center gap-4 rounded-2xl bg-surface px-4 py-3.5">
						{#if rateQr}
							<div class="size-20 shrink-0 rounded-lg bg-white p-1.5 [&_svg]:size-full">{@html rateQr}</div>
							<div class="min-w-0"><p class="font-bold">{t('ebill.rate')}</p><p class="text-sm text-ink-2">{t('ebill.card_scan')}</p></div>
						{:else}
							<svg viewBox="0 0 24 24" class="size-7 shrink-0 text-accent" aria-hidden="true"><path d={STAR} fill="currentColor" /></svg>
							<div class="min-w-0"><p class="font-bold">{t('ebill.rate')}</p><p class="text-sm text-ink-2">{t('ebill.card_reply')}</p></div>
						{/if}
					</div>
				{:else if bill.rate_path}
					<div class="flex flex-col gap-2 border-t border-rule pt-5">
						<a
							href={bill.rate_path}
							class="inline-flex min-h-14 w-full items-center justify-center gap-2.5 rounded-xl bg-accent px-6 text-lg font-bold text-paper shadow-md transition hover:bg-accent-600 active:scale-[0.99]"
						>
							<svg viewBox="0 0 24 24" class="size-6" aria-hidden="true"><path d={STAR} fill="currentColor" /></svg>
							{t('ebill.rate')}
						</a>
						<p class="text-center text-sm text-slate">{t('ebill.rate_note')}</p>
					</div>
				{/if}
			</section>

			{#if bill.points !== null}
				<section class="flex items-center gap-4 rounded-3xl bg-paper p-5 ring-1 ring-rule print:hidden">
					<span class="grid size-12 shrink-0 place-items-center rounded-2xl bg-warning-100 text-warning" aria-hidden="true">
						<svg viewBox="0 0 24 24" class="size-6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
							><path d="M20 12v9H4v-9" /><path d="M2 7h20v5H2z" /><path d="M12 21V7" /><path d="M12 7H7.5a2.5 2.5 0 1 1 0-5C11 2 12 7 12 7Z" /><path d="M12 7h4.5a2.5 2.5 0 1 0 0-5C13 2 12 7 12 7Z" /></svg
						>
					</span>
					<div class="min-w-0">
						{#if bill.points > 0}
							<p class="text-sm font-semibold text-slate">{t('ebill.points_title')}</p>
							<p class="text-2xl font-extrabold tabular">{t('ebill.points', { n: new Intl.NumberFormat(i18n.locale).format(bill.points) })}</p>
							<p class="text-sm text-ink-2">{t('ebill.points_body', { business: bill.business })}</p>
						{:else}
							<p class="text-sm text-ink-2">{t('ebill.points_zero', { business: bill.business })}</p>
						{/if}
					</div>
				</section>
			{/if}

			<section class="flex flex-col gap-3" aria-labelledby="bill-heading">
				<div class="flex items-baseline justify-between gap-3 px-1 print:hidden">
					<h2 id="bill-heading" class="eyebrow">{t('ebill.the_bill')}</h2>
					{#if !card}<button type="button" class="min-h-11 text-sm font-semibold text-ink-2 underline underline-offset-4 hover:text-ink" onclick={() => window.print()}>{t('ebill.save')}</button>{/if}
				</div>
				<div class="overflow-hidden rounded-2xl bg-white shadow-lg ring-1 ring-rule print:rounded-none print:shadow-none print:ring-0">
					<Receipt receipt={onScreen} />
				</div>
			</section>

			{#if ad}
				<section class="print:hidden" aria-label={t('ads.ebill_aria')}>
					<AdCard {ad} business={bill.business} still={card} />
				</section>
			{/if}

			<p class="px-4 text-center text-xs text-slate print:hidden">{t('ebill.footer', { business: bill.business })}</p>
		{/if}
	</div>
</div>
