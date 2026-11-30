<script lang="ts">
	// The customer screen: a tablet turned to the customer, or a second monitor at the counter. While the till bills
	// (it calls pushDisplay() in #lib/display/push.ts), the customer sees each line and the total, and the UPI QR when
	// paying. Between bills it shows ads, one every 8 seconds, or a welcome. It polls the server every 2 seconds.
	// Works in a counter PIN session; it covers the app's menu so the customer sees only this.
	import { onMount } from 'svelte';
	import { fade } from 'svelte/transition';
	import QRCode from 'qrcode';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { adOf, billOf, type AdBrief, type DisplayBill } from '#lib/display/ad.ts';
	import AdCard from '#lib/display/AdCard.svelte';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import BusinessMark from '#lib/ui/BusinessMark.svelte';
	import Notice from '#lib/ui/Notice.svelte';

	const POLL_MS = 2000;
	const ROTATE_MS = 8000;
	const LOCATION_KEY = 'eq.display.location';

	const allowed = $derived(app.can('sales.checkout.use'));
	const business = $derived(app.session?.tenant.name ?? '');

	// ---- outlet ----------------------------------------------------------------------------------------------------
	const locations = $derived(app.session?.locations ?? []);
	let locationId = $state(initialLocation());
	const locationName = $derived(locations.find((l) => l.id === locationId)?.name ?? '');

	function initialLocation(): string {
		const list = app.session?.locations ?? [];
		let saved: string | null = null;
		try {
			saved = localStorage.getItem(LOCATION_KEY);
		} catch {
			// per-device convenience only
		}
		return list.find((l) => l.id === saved)?.id ?? list.find((l) => l.id === app.location)?.id ?? list[0]?.id ?? '';
	}

	function chooseLocation(id: string) {
		if (id === locationId) return;
		locationId = id;
		try {
			localStorage.setItem(LOCATION_KEY, id);
		} catch {
			// per-device convenience only
		}
		bill = null;
		message = '';
		ad = null;
		loaded = false;
		denied = '';
		poll(true);
	}

	// ---- what to show ----------------------------------------------------------------------------------------------
	let bill = $state<DisplayBill | null>(null);
	let message = $state('');
	let ad = $state<AdBrief | null>(null);
	let loaded = $state(false);
	let offline = $state(false);
	let denied = $state('');
	let deniedAt = 0;
	let inFlight = false;

	/** The same ad on every screen at the same moment; the server picks ad number tick among the live ones. */
	const tickNow = () => Math.floor(Date.now() / ROTATE_MS);

	async function poll(force = false) {
		const loc = locationId;
		if (!loc || inFlight || !allowed) return;
		// Not allowed for this outlet: ask again now and then, not every 2 seconds.
		if (denied && !force && Date.now() - deniedAt < 30_000) return;
		inFlight = true;
		try {
			const { data, error, response } = await api.GET('/api/display/', { params: { query: { location: loc, tick: tickNow() } } });
			if (loc !== locationId) return;
			if (!response.ok || !data) {
				if (response.status === 403 || response.status === 404) {
					denied = readError(error).message || t('display.no_permission');
					deniedAt = Date.now();
				} else offline = true;
				return;
			}
			const body = data as Record<string, unknown>;
			denied = '';
			offline = false;
			// Keep the same objects while nothing changed: the ad does not fade in again and the QR is not redrawn.
			const nextBill = billOf(body.bill);
			if (JSON.stringify(nextBill) !== JSON.stringify(bill)) bill = nextBill;
			message = typeof body.message === 'string' ? body.message : '';
			const next = adOf(body.ad);
			if (JSON.stringify(next) !== JSON.stringify(ad)) ad = next;
			loaded = true;
		} catch {
			if (loc === locationId) offline = true;
		} finally {
			inFlight = false;
		}
	}

	// ---- the bill: newest line in view, QR code for UPI ------------------------------------------------------------
	let listEl = $state<HTMLElement | null>(null);
	$effect(() => {
		const count = bill?.lines.length ?? 0;
		if (count && listEl) listEl.scrollTo({ top: listEl.scrollHeight, behavior: 'smooth' });
	});

	let qr = $state('');
	$effect(() => {
		const value = bill?.upi_qr ?? '';
		if (!value || /^(data:image|https?:)/i.test(value)) {
			qr = '';
			return;
		}
		let live = true;
		QRCode.toString(value, { type: 'svg', margin: 0, errorCorrectionLevel: 'M', color: { dark: '#1c1a17', light: '#ffffff' } })
			.then((svg) => live && (qr = svg))
			.catch(() => live && (qr = ''));
		return () => (live = false);
	});
	const qrImage = $derived(bill?.upi_qr && /^(data:image|https?:)/i.test(bill.upi_qr) ? bill.upi_qr : '');

	const qtyText = (qty: number | string) => (Number.isFinite(Number(qty)) ? formatNumber(Number(qty), 3) : String(qty));
	const itemCount = $derived(bill ? bill.lines.reduce((n, l) => n + (Number(l.qty) > 0 ? Number(l.qty) : 0), 0) : 0);

	// ---- clock -----------------------------------------------------------------------------------------------------
	let now = $state(Date.now());
	const time = $derived(new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit' }).format(now));

	// ---- full screen, screen awake, counter session kept open ------------------------------------------------------
	let screenEl = $state<HTMLElement | null>(null);
	let full = $state(false);
	const canFull = typeof document !== 'undefined' && !!document.fullscreenEnabled;

	async function toggleFull() {
		try {
			if (document.fullscreenElement) await document.exitFullscreen();
			else await screenEl?.requestFullscreen();
		} catch {
			// the browser said no (an iframe, or an older tablet): the screen still works in the window
		}
	}

	let wake: WakeLockSentinel | null = null;
	async function keepAwake() {
		try {
			if (!document.hidden && 'wakeLock' in navigator && !wake) {
				wake = await navigator.wakeLock.request('screen');
				wake.addEventListener('release', () => (wake = null));
			}
		} catch {
			wake = null;
		}
	}

	onMount(() => {
		poll();
		keepAwake();
		const pollTimer = setInterval(() => {
			if (!document.hidden) poll();
		}, POLL_MS);
		const clock = setInterval(() => (now = Date.now()), 15_000);
		// A counter (PIN) session locks itself after 2 minutes without a touch, and nobody touches a screen that faces
		// the customer. While this screen is open, tell the app it is in use (the app listens for scroll, keys and taps).
		const awake = setInterval(() => {
			if (app.session?.scope === 'pin') window.dispatchEvent(new Event('scroll'));
		}, 45_000);
		const onVisible = () => {
			if (document.hidden) return;
			poll();
			keepAwake();
		};
		const onFull = () => (full = !!document.fullscreenElement);
		document.addEventListener('visibilitychange', onVisible);
		document.addEventListener('fullscreenchange', onFull);
		return () => {
			clearInterval(pollTimer);
			clearInterval(clock);
			clearInterval(awake);
			document.removeEventListener('visibilitychange', onVisible);
			document.removeEventListener('fullscreenchange', onFull);
			if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
			wake?.release().catch(() => {});
			wake = null;
		};
	});

	const control =
		'inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-paper/90 px-4 text-sm font-bold whitespace-nowrap text-ink shadow-sm ring-1 ring-rule-2 backdrop-blur transition hover:bg-paper';
</script>

{#if !allowed}
	<Notice kind="warning">{t('display.no_permission')}</Notice>
{:else if !locationId}
	<Notice kind="warning">{t('display.no_location')}</Notice>
{:else}
	<!-- Covers the app (menu, header, Ask button): the customer sees only this. -->
	<section
		bind:this={screenEl}
		class="fixed inset-0 z-[80] flex flex-col overflow-hidden bg-wash bg-[radial-gradient(130%_70%_at_50%_0%,var(--color-accent-100),var(--color-wash)_68%)] text-ink"
		aria-label={t('display.aria')}
	>
		<header class="flex items-center justify-between gap-4 px-5 pt-[max(1.25rem,env(safe-area-inset-top))] sm:px-10 sm:pt-8">
			<div class="flex min-w-0 items-center gap-3 sm:gap-4">
				<BusinessMark template={app.template} size="lg" />
				<div class="min-w-0">
					<p class="truncate font-display text-3xl leading-tight sm:text-4xl">{business}</p>
					{#if locationName && locations.length > 1}<p class="truncate text-base font-semibold text-slate sm:text-lg">{locationName}</p>{/if}
				</div>
			</div>
			<p class="hidden shrink-0 text-2xl font-semibold text-ink-2 tabular sm:block">{time}</p>
		</header>

		<div class="flex min-h-0 flex-1 flex-col px-5 pt-5 pb-20 sm:px-10 sm:pt-6 sm:pb-20">
			{#if denied}
				<div class="m-auto max-w-lg"><Notice kind="warning">{denied}</Notice></div>
			{:else if !loaded}
				<div class="m-auto flex items-center gap-3 text-lg text-slate" role="status">
					<span class="size-5 animate-spin rounded-full border-2 border-rule-2 border-r-transparent" aria-hidden="true"></span>
					{t('common.loading')}
				</div>
			{:else if bill}
				<!-- A bill is being made: every line, the total, the UPI QR while paying, and the ad beside it. -->
				<div class="grid min-h-0 flex-1 gap-5 md:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)] md:gap-8" in:fade={{ duration: 200 }}>
					<section class="flex min-h-[16rem] flex-col overflow-hidden rounded-3xl bg-paper shadow-lg ring-1 ring-rule md:min-h-0" aria-labelledby="display-order">
						<div class="flex items-baseline justify-between gap-3 px-6 pt-5 pb-3">
							<h2 id="display-order" class="eyebrow !text-sm">{t('display.your_order')}</h2>
							<p class="truncate text-base font-semibold text-slate">{message || t('display.items', { n: formatNumber(itemCount, 3) })}</p>
						</div>
						<ul bind:this={listEl} class="min-h-0 flex-1 divide-y divide-rule overflow-y-auto px-6" aria-live="polite">
							{#each bill.lines as line, i (i)}
								<li class="flex items-baseline justify-between gap-4 py-3 text-xl sm:text-2xl">
									<span class="min-w-0 break-words">
										<span class="font-semibold text-slate tabular">{qtyText(line.qty)} ×</span>
										<span class="font-semibold">{line.name}</span>
									</span>
									<span class="shrink-0 font-semibold tabular">{rupees(line.total_paise)}</span>
								</li>
							{/each}
						</ul>
						<div class="flex items-end justify-between gap-4 border-t-2 border-dashed border-rule-2 bg-wash/60 px-6 py-5">
							<span class="text-xl font-bold text-ink-2 sm:text-2xl">{t('display.total')}</span>
							<span class="text-5xl leading-none font-extrabold tabular sm:text-6xl lg:text-7xl">{rupees(bill.total_paise)}</span>
						</div>
					</section>

					<div class="flex min-h-0 flex-col gap-5">
						{#if qr || qrImage}
							<!-- Paying: the QR comes first; on a wide screen it sits beside its words, so the ad still fits below. -->
							<section
								class="flex shrink-0 flex-col items-center gap-3 rounded-3xl bg-paper p-6 text-center shadow-lg ring-2 ring-accent {ad ? 'md:flex-row md:gap-6 md:p-5 md:text-left' : ''}"
								aria-labelledby="display-pay"
							>
								{#if qr}
									<div class="aspect-square w-full shrink-0 [&_svg]:size-full {ad ? 'max-w-[15rem] md:w-44' : 'max-w-[15rem]'}">{@html qr}</div>
								{:else}
									<img src={qrImage} alt={t('display.qr_alt')} class="aspect-square w-full shrink-0 {ad ? 'max-w-[15rem] md:w-44' : 'max-w-[15rem]'}" />
								{/if}
								<div class="flex min-w-0 flex-col gap-1 {ad ? '' : 'items-center'}">
									<h2 id="display-pay" class="text-2xl font-bold">{t('display.scan_to_pay')}</h2>
									<p class="text-4xl font-extrabold tabular">{rupees(bill.total_paise)}</p>
									<p class="text-base text-slate">{t('display.any_upi')}</p>
								</div>
							</section>
							{#if ad}
								{#key ad.id}<div class="min-h-0 overflow-hidden" in:fade={{ duration: 400 }}><AdCard {ad} size="strip" {business} /></div>{/key}
							{/if}
						{:else if ad}
							{#key ad.id}
								<div class="min-h-0 flex-1 max-md:hidden" in:fade={{ duration: 400 }}><AdCard {ad} size="panel" {business} /></div>
								<div class="md:hidden" in:fade={{ duration: 400 }}><AdCard {ad} size="strip" {business} /></div>
							{/key}
						{:else}
							<div class="flex flex-1 flex-col items-center justify-center gap-2 rounded-3xl bg-paper/70 p-6 text-center ring-1 ring-rule max-md:hidden">
								<p class="font-display text-4xl">{t('display.thanks')}</p>
								<p class="text-lg text-slate">{business}</p>
							</div>
						{/if}
					</div>
				</div>
			{:else}
				<!-- Between bills: one ad at a time, or a welcome. -->
				<div class="m-auto flex w-full max-w-6xl flex-col items-center gap-8">
					{#if message}<p class="text-center font-display text-4xl leading-tight text-balance sm:text-5xl" in:fade={{ duration: 300 }}>{message}</p>{/if}
					{#if ad}
						{#key ad.id}<div class="w-full" in:fade={{ duration: 600 }}><AdCard {ad} size="hero" {business} /></div>{/key}
					{:else if !message}
						<div class="flex flex-col items-center gap-3 text-center" in:fade={{ duration: 400 }}>
							<p class="font-display text-6xl leading-none sm:text-7xl">{t('display.welcome')}</p>
							<p class="text-xl text-ink-2 sm:text-2xl">{t('display.welcome_to', { business })}</p>
						</div>
					{/if}
				</div>
			{/if}
		</div>

		<!-- Staff controls, quiet in the corner: outlet, full screen, leave. -->
		<div
			class="absolute right-3 bottom-[max(0.75rem,env(safe-area-inset-bottom))] left-3 flex items-center justify-end gap-2 opacity-40 transition-opacity hover:opacity-100 focus-within:opacity-100 sm:right-5 sm:left-auto"
		>
			{#if offline}
				<p class="min-w-0 truncate rounded-full bg-warning-100 px-3 py-2 text-sm font-semibold text-warning" role="status">{t('display.offline')}</p>
			{/if}
			{#if locations.length > 1}
				<label class="sr-only" for="display-location">{t('display.outlet')}</label>
				<select id="display-location" class="input min-h-11 w-auto max-w-[10rem] rounded-full py-2 text-sm font-bold sm:max-w-[12rem]" value={locationId} onchange={(e) => chooseLocation(e.currentTarget.value)}>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			{/if}
			{#if canFull}
				<button type="button" class="{control} max-sm:w-11 max-sm:px-0" aria-pressed={full} onclick={toggleFull}>
					<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
						{#if full}<path d="M8 3.5V8H3.5M12 3.5V8h4.5M8 16.5V12H3.5M12 16.5V12h4.5" />{:else}<path d="M3.5 8V3.5H8M16.5 8V3.5H12M3.5 12v4.5H8M16.5 12v4.5H12" />{/if}
					</svg>
					<span class="max-sm:sr-only">{full ? t('display.exit_full') : t('display.full')}</span>
				</button>
			{/if}
			<a href="/app" class={control}>{t('display.leave')}</a>
		</div>
	</section>
{/if}
