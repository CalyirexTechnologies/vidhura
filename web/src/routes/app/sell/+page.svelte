<script lang="ts">
	// Sell: the counter billing screen. Items on the left, the bill on the right (a bottom bar + sheet on phones).
	// The server prices every bill (/api/sales/quote/); this screen only shows what it says.
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount, tick, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { attempts, sendOnce } from '#lib/api/idempotency.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { ownWord } from '#lib/labels.ts';
	import { isMode, modeLabel, modesFor, type OrderMode } from '#lib/receipt/modes.ts';
	import { asReceipt, type Receipt as ReceiptData } from '#lib/receipt/types.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Receipt from '#lib/ui/Receipt.svelte';
	import SendBill from '#lib/sales/SendBill.svelte';
	import { pushDisplay } from '#lib/display/push.ts';
	import { takeBill } from '#lib/ai/bill.ts';
	import Sheet from '#lib/ui/Sheet.svelte';
	import ApprovalSheet from './ApprovalSheet.svelte';
	import DiscountSheet from './DiscountSheet.svelte';
	import DrawerChip from './DrawerChip.svelte';
	import ItemSheet from './ItemSheet.svelte';
	import PaySheet from './PaySheet.svelte';
	import {
		basePrice,
		call,
		cleanGstin,
		clockIn,
		comboOf,
		errorCode,
		groupsOf,
		hasOptions,
		hhmm,
		isFullPhone,
		lineKey,
		optionName,
		outsideHours,
		problem,
		toPaise,
		type LineChoice,
		type LineExtras,
		type Selection
	} from './helpers.ts';

	type Item = components['schemas']['Item'];
	type Variant = components['schemas']['Variant'];
	type Category = components['schemas']['Category'];
	type Settings = components['schemas']['Settings'];
	type Customer = components['schemas']['Customer'];
	type Resource = components['schemas']['Resource'];
	type Order = components['schemas']['OrderOut'];
	type QuoteLine = components['schemas']['QuoteLineOut'];
	type Quote = components['schemas']['QuoteOut'] & { needs_approval?: boolean };
	type QuoteBody = components['schemas']['QuoteInRequest'];
	type Discount = components['schemas']['DiscountInRequest'];
	type Approval = components['schemas']['ApprovalInRequest'];
	type Payment = components['schemas']['PaymentInRequest'];
	type Ticket = components['schemas']['TicketOut'];
	type Person = components['schemas']['ApproverOut'];
	type Program = components['schemas']['Program'];
	type CancelReason = components['schemas']['CancelReasonEnum'];
	type Cancellation = components['schemas']['CancellationInRequest'];
	type CheckoutBody = components['schemas']['CheckoutInRequest'];
	/**
	 * One bill line. `open` is the typed price of an open-price item; `price` is the catalogue price with add-ons, for
	 * display. `details` are the add-ons and combo picks in words, shown under the name.
	 */
	type Line = {
		key: string;
		item: string;
		variant: string | null;
		name: string;
		qty: number;
		price: number;
		open: number | null;
		modifiers: string[];
		choices: LineChoice[];
		note: string;
		details: string[];
		/** Who served it (membership id), for commission. */
		staff: string | null;
	};
	type KotLine = { key: string; name: string; qty: number; note: string; details: string[] };

	const LOCATION_KEY = 'eq.sell.location';
	const MODE_KEY = 'eq.sell.mode';
	const STAFF_KEY = 'eq.sell.staff';

	// ---- location ------------------------------------------------------------------------------------------------
	const locations = $derived(app.session?.locations ?? []);
	let locationId = $state(initialLocation());

	function initialLocation(): string {
		const list = app.session?.locations ?? [];
		let saved: string | null = null;
		try {
			saved = localStorage.getItem(LOCATION_KEY);
		} catch {
			// per-device convenience only
		}
		return list.find((l) => l.id === saved)?.id ?? list[0]?.id ?? '';
	}

	function chooseLocation(id: string) {
		if (id === locationId) return;
		locationId = id;
		resourceId = null;
		try {
			localStorage.setItem(LOCATION_KEY, id);
		} catch {
			// per-device convenience only
		}
	}

	const locationName = $derived(locations.find((l) => l.id === locationId)?.name ?? '');
	const canSell = $derived(app.can('sales.checkout.use'));
	const canDrawer = $derived(app.can('sales.drawer.manage'));
	const canDiscount = $derived(app.can('sales.discount.give') || app.can('sales.discount.above_cap'));
	// Kitchen tickets (KOT) are for businesses that use tables or a kitchen display.
	const usesKitchen = $derived(app.can('tables.floor.use') || app.can('tables.kitchen.use'));

	// ---- order type --------------------------------------------------------------------------------------------------
	// Counter, dine-in, takeaway, delivery for cafés; in shop or home visit for salons. The last one tapped is
	// remembered on this device. Picking a table makes the bill dine-in (a salon chair: in shop).
	const PLACE_MODES: OrderMode[] = ['dine_in', 'appointment'];
	const tillModes = $derived(modesFor(app.template));
	let orderMode = $state<OrderMode>(savedMode());
	const modeChoices = $derived(tillModes.includes(orderMode) ? tillModes : [...tillModes, orderMode]);

	function modeKey(): string {
		return `${MODE_KEY}.${app.session?.tenant.id ?? ''}`;
	}

	function savedMode(): OrderMode {
		const list = modesFor(app.template);
		let saved: string | null = null;
		try {
			saved = localStorage.getItem(modeKey());
		} catch {
			// per-device convenience only
		}
		return isMode(saved) && list.includes(saved) ? saved : list[0];
	}

	function chooseMode(mode: OrderMode) {
		orderMode = mode;
		try {
			localStorage.setItem(modeKey(), mode);
		} catch {
			// per-device convenience only
		}
		// A table or chair only goes with eating in or being served in the shop.
		if (resourceId && !PLACE_MODES.includes(mode) && tillModes.some((m) => PLACE_MODES.includes(m))) resourceId = null;
	}

	// Another business picked in the sidebar: its own order types.
	$effect(() => {
		if (app.template) untrack(() => (orderMode = savedMode()));
	});

	// ---- who served each line -----------------------------------------------------------------------------------------
	// Salons ask who did each service (for commission); for products it is optional.
	let staff = $state<Person[]>([]);
	let lastStaff = $state<string | null>(null);

	function readStaff(loc: string): string | null {
		try {
			return localStorage.getItem(`${STAFF_KEY}.${loc}`);
		} catch {
			return null;
		}
	}

	function rememberStaff(id: string) {
		lastStaff = id;
		try {
			localStorage.setItem(`${STAFF_KEY}.${locationId}`, id);
		} catch {
			// per-device convenience only
		}
	}

	async function loadStaff(loc: string) {
		const res = await call(api.GET('/api/sales/staff/', { params: { query: { location: loc } } }));
		if (loc === locationId) staff = res.data ?? [];
	}

	$effect(() => {
		const loc = locationId;
		if (!loc) return;
		untrack(() => {
			lastStaff = readStaff(loc);
			loadStaff(loc);
		});
	});

	const isService = (item: Item) => item.kind === 'service';

	// ---- screen size -----------------------------------------------------------------------------------------------
	const wideQuery = typeof window !== 'undefined' ? window.matchMedia('(min-width: 768px)') : null;
	let wide = $state(wideQuery?.matches ?? true);
	const finePointer = () => typeof window !== 'undefined' && window.matchMedia('(hover: hover) and (pointer: fine)').matches;

	// ---- catalogue -------------------------------------------------------------------------------------------------
	let categories = $state<Category[]>([]);
	let items = $state<Item[]>([]);
	let settings = $state<Settings | null>(null);
	let loading = $state(true);
	let catalogError = $state('');
	let category = $state('');
	let search = $state('');
	let searchMiss = $state('');
	let searchEl = $state<HTMLInputElement | null>(null);

	async function loadCatalog(quiet = false) {
		if (!quiet) catalogError = '';
		const [cats, its, st] = await Promise.all([
			call(api.GET('/api/catalog/categories/')),
			call(api.GET('/api/catalog/items/')),
			call(api.GET('/api/sales/settings/'))
		]);
		if (!its.data) {
			if (!quiet) catalogError = problem(its);
		} else {
			items = its.data.filter((i) => i.is_active !== false);
			categories = (cats.data ?? []).filter((c) => c.is_active !== false).sort((a, b) => (a.position ?? 0) - (b.position ?? 0));
			if (st.data) settings = st.data;
		}
		loading = false;
	}
	const catalogReady = loadCatalog();

	const activeVariants = (item: Item): Variant[] => (item.variants ?? []).filter((v) => v.is_active !== false);
	const tabs = $derived(categories.filter((c) => items.some((i) => i.category === c.id)));
	const query = $derived(search.trim().toLowerCase());
	const visible = $derived(
		items.filter((i) =>
			query
				? i.name.toLowerCase().includes(query) || (i.code ?? '').toLowerCase().includes(query) || (!!i.barcode && i.barcode === search.trim())
				: !category || i.category === category
		)
	);

	function priceLabel(item: Item): string {
		if (item.is_open_price) return t('sell.open_price');
		const variants = activeVariants(item);
		if (!variants.length) return rupees(basePrice(item, null, locationId));
		const prices = variants.map((v) => basePrice(item, v.id ?? null, locationId));
		const low = Math.min(...prices);
		return low === Math.max(...prices) ? rupees(low) : t('sell.from', { price: rupees(low) });
	}

	// Selling hours (breakfast items and the like), checked against the business's clock like the server does.
	const timeZone = () => app.session?.tenant.timezone || 'Asia/Kolkata';
	let clock = $state(clockIn(timeZone()));
	const offHours = (item: Item) => outsideHours(item, clock);
	const hoursLabel = (item: Item) => `${hhmm(item.available_from)}–${hhmm(item.available_until)}`;

	function onSearchKey(event: KeyboardEvent) {
		if (event.key === 'Escape') {
			search = '';
			searchMiss = '';
			return;
		}
		if (event.key !== 'Enter') return;
		event.preventDefault();
		const typed = search.trim();
		if (!typed) return;
		const lower = typed.toLowerCase();
		const exact = items.find((i) => (!!i.barcode && i.barcode === typed) || (!!i.code && i.code.toLowerCase() === lower));
		const hit = exact ?? (visible.length === 1 ? visible[0] : null);
		if (!hit) {
			searchMiss = t('sell.no_match_code', { code: typed });
			return;
		}
		if (hit.sold_out) {
			searchMiss = t('sell.sold_out_named', { name: hit.name });
			return;
		}
		if (offHours(hit)) {
			searchMiss = t('sell.off_hours_named', { name: hit.name, from: hhmm(hit.available_from), until: hhmm(hit.available_until) });
			return;
		}
		search = '';
		searchMiss = '';
		addItem(hit);
	}

	// ---- the bill --------------------------------------------------------------------------------------------------
	let cart = $state<Line[]>([]);
	let discount = $state<Discount | null>(null);
	let offerCode = $state('');
	let approval = $state<Approval | null>(null);
	let heldOrderId = $state<string | null>(null);
	let confirmClear = $state(false);

	const itemCount = $derived(cart.reduce((sum, l) => sum + l.qty, 0));
	const countByItem = $derived(
		cart.reduce<Record<string, number>>((acc, l) => {
			acc[l.item] = (acc[l.item] ?? 0) + l.qty;
			return acc;
		}, {})
	);

	// Variant / open-price picker
	let picker = $state<{ item: Item; variant: string; price: string; error: string } | null>(null);
	let pickerOpen = $state(false);
	let priceEl = $state<HTMLInputElement | null>(null);
	const pickerVariants = $derived(picker ? activeVariants(picker.item) : []);

	// Options sheet: add-ons, combos, and changing a line already on the bill (its note, add-ons or size).
	let sheetItem = $state<Item | null>(null);
	let sheetInitial = $state<Selection | null>(null);
	let editKey = $state<string | null>(null);
	let itemOpen = $state(false);

	function addItem(item: Item) {
		if (item.sold_out || offHours(item)) return;
		if (hasOptions(item) || (isService(item) && staff.length)) {
			sheetItem = item;
			sheetInitial = null;
			editKey = null;
			openSheet(() => (itemOpen = true));
			return;
		}
		const variants = activeVariants(item);
		if (variants.length || item.is_open_price) {
			picker = { item, variant: variants[0]?.id ?? '', price: '', error: '' };
			openSheet(() => (pickerOpen = true));
			return;
		}
		addLine(item, null, null);
	}

	function editLine(line: Line) {
		const item = items.find((i) => i.id === line.item);
		if (!item) return;
		sheetItem = item;
		sheetInitial = {
			variant: line.variant,
			open: line.open,
			modifiers: [...line.modifiers],
			choices: $state.snapshot(line.choices),
			note: line.note,
			qty: line.qty,
			staff: line.staff
		};
		editKey = line.key;
		openSheet(() => (itemOpen = true));
	}

	function saveOptions(selection: Selection) {
		if (sheetItem && isService(sheetItem) && selection.staff) rememberStaff(selection.staff);
		if (sheetItem) placeLine(makeLine(sheetItem, selection), editKey);
		itemOpen = false;
		editKey = null;
	}

	/** Add-ons and combo picks in words: ["Oat milk, Extra shot", "Drink: Lime soda"]. */
	function describe(item: Item, modifiers: string[], choices: LineChoice[]): string[] {
		const names = groupsOf(item)
			.flatMap((g) => g.modifiers)
			.filter((m) => modifiers.includes(m.id))
			.map((m) => m.name);
		const out = names.length ? [names.join(', ')] : [];
		for (const def of comboOf(item)?.choices ?? []) {
			const chosen = choices.find((c) => c.choice === def.id)?.options ?? [];
			const picked = def.options.filter((o) => chosen.includes(o.id)).map((o) => optionName(o, items));
			if (picked.length) out.push(`${def.name}: ${picked.join(', ')}`);
		}
		return out;
	}

	function makeLine(item: Item, sel: Selection): Line {
		const variant = sel.variant ? (activeVariants(item).find((v) => v.id === sel.variant) ?? null) : null;
		const addOns = groupsOf(item)
			.flatMap((g) => g.modifiers)
			.filter((m) => sel.modifiers.includes(m.id))
			.reduce((sum, m) => sum + m.price_delta_paise, 0);
		const surcharge = (comboOf(item)?.choices ?? [])
			.flatMap((c) => c.options.filter((o) => sel.choices.find((x) => x.choice === c.id)?.options.includes(o.id)))
			.reduce((sum, o) => sum + o.surcharge_paise, 0);
		const choices = sel.choices.filter((c) => c.options.length);
		return {
			key: lineKey(item.id, { ...sel, variant: variant?.id ?? null, choices }),
			item: item.id,
			variant: variant?.id ?? null,
			name: variant ? `${item.name} (${variant.name})` : item.name,
			qty: sel.qty,
			price: (sel.open ?? basePrice(item, variant?.id ?? null, locationId)) + addOns + surcharge,
			open: sel.open,
			modifiers: sel.modifiers,
			choices,
			note: sel.note.trim(),
			details: describe(item, sel.modifiers, choices),
			staff: sel.staff
		};
	}

	/** Same line already on the bill: add to its quantity. `replacing` swaps out a line being changed, in place. */
	function placeLine(line: Line, replacing: string | null = null) {
		const same = cart.find((l) => l.key === line.key && l.key !== replacing);
		if (same) {
			same.qty += line.qty;
			if (replacing) cart = cart.filter((l) => l.key !== replacing);
		} else {
			const at = replacing ? cart.findIndex((l) => l.key === replacing) : -1;
			if (at >= 0) cart[at] = line;
			else cart.push(line);
		}
		confirmClear = false;
	}

	function addLine(item: Item, variant: Variant | null, open: number | null) {
		placeLine(makeLine(item, { variant: variant?.id ?? null, open, modifiers: [], choices: [], note: '', qty: 1, staff: null }));
	}

	function pickVariant(v: Variant) {
		if (!picker) return;
		if (picker.item.is_open_price) {
			picker.variant = v.id ?? '';
			priceEl?.focus();
			return;
		}
		addLine(picker.item, v, null);
		pickerOpen = false;
	}

	function addPicked(event: SubmitEvent) {
		event.preventDefault();
		if (!picker) return;
		const price = toPaise(picker.price);
		if (picker.item.is_open_price && price <= 0) {
			picker.error = t('sell.enter_price_error');
			return;
		}
		const variant = pickerVariants.find((v) => v.id === picker!.variant) ?? null;
		addLine(picker.item, variant, picker.item.is_open_price ? price : null);
		pickerOpen = false;
	}

	$effect(() => {
		if (pickerOpen && picker?.item.is_open_price && priceEl) priceEl.focus();
	});

	function less(line: Line) {
		if (line.qty <= 1) removeLine(line);
		else line.qty -= 1;
	}

	function removeLine(line: Line) {
		cart = cart.filter((l) => l.key !== line.key);
	}

	let clearTimer: ReturnType<typeof setTimeout> | undefined;
	function clearBill() {
		if (!confirmClear) {
			confirmClear = true;
			clearTimeout(clearTimer);
			clearTimer = setTimeout(() => (confirmClear = false), 3000);
			return;
		}
		clearSale();
	}

	// ---- customer --------------------------------------------------------------------------------------------------
	let phone = $state('');
	let custName = $state('');
	let optIn = $state(false);
	let known = $state<Customer | null>(null);
	let lookup = $state<'idle' | 'looking' | 'found' | 'new'>('idle');
	const phoneOk = $derived(isFullPhone(phone));
	let lookupSeq = 0;

	// Optional email: the bill goes there when "Email bills" is on, and the customer keeps it for next time.
	// A light check here; the server has the last word. A known customer's email fills in until someone types one.
	let custEmail = $state('');
	let emailTouched = $state(false);
	let filledEmail = '';
	const emailTyped = $derived(custEmail.trim());
	const emailValid = $derived(!emailTyped || /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(emailTyped));
	const emailError = $derived(emailTouched && !emailValid ? t('ebill.email_bad') : '');

	$effect(() => {
		const typed = phone.trim();
		const complete = phoneOk;
		known = null;
		if (filledEmail && untrack(() => custEmail) === filledEmail) custEmail = ''; // that was the last customer's
		filledEmail = '';
		redeemPoints = 0; // points belong to the customer on the bill
		pointsReject = null;
		const seq = ++lookupSeq;
		if (!complete) {
			lookup = 'idle';
			return;
		}
		lookup = 'looking';
		const timer = setTimeout(async () => {
			const res = await call(api.POST('/api/customers/lookup/', { body: { phone: typed } }));
			if (seq !== lookupSeq) return;
			if (res.data) {
				known = res.data;
				lookup = 'found';
				if (!custName.trim() && res.data.name) custName = res.data.name;
				if (!custEmail.trim() && res.data.email) custEmail = filledEmail = res.data.email;
			} else {
				lookup = res.status === 404 ? 'new' : 'idle';
			}
		}, 300);
		return () => clearTimeout(timer);
	});

	const segmentLabel = (segment: string) => tFirst([`sell.segment.${segment}`], segment);
	const askOptIn = $derived(phoneOk && lookup !== 'looking' && (!known || known.marketing_opt_in == null));

	// ---- loyalty points --------------------------------------------------------------------------------------------
	// A known customer with points can use them as a discount; the server checks the balance and the limits.
	let program = $state<Program | null>(null);
	let redeemPoints = $state(0);
	/** Points the server turned down, with its reason. The bill is priced without them until the number changes. */
	let pointsReject = $state<{ value: number; message: string } | null>(null);
	const pointsBalance = $derived(known?.loyalty_points ?? 0);
	const canRedeem = $derived(!!program?.is_active && phoneOk && !!known && pointsBalance > 0);
	const pointsError = $derived(pointsReject && pointsReject.value === redeemPoints ? pointsReject.message : '');
	const quoteRedeem = $derived(canRedeem && redeemPoints > 0 && !pointsError ? redeemPoints : 0);

	/** The most points this bill can take: the balance, and the programme's cap on a share of the bill. */
	const maxRedeem = $derived.by(() => {
		if (!canRedeem || !program) return 0;
		const value = program.point_value_paise || 100;
		const base = quote ? quote.gross_paise - (quote.discount_paise - (quote.loyalty_paise ?? 0)) : 0;
		const cap = Math.floor((base * (program.max_redeem_pct ?? 100)) / 100);
		return Math.max(0, Math.min(pointsBalance, Math.floor(cap / value)));
	});

	async function loadProgram() {
		const res = await call(api.GET('/api/loyalty/program/'));
		program = res.data ?? null;
	}
	loadProgram();

	// The payment gateway's UPI QR (confirms itself when paid); the shop's own static QR stays as the fallback.
	let upiOnline = $state<{ available: boolean; sandbox: boolean } | null>(null);
	async function loadUpi() {
		const res = await call(api.GET('/api/payments/upi/config/'));
		upiOnline = res.data ?? null;
	}
	loadUpi();

	/** Points a paid bill earns: the same sum the server does (taxable value, per ₹100, rounded down). */
	function pointsEarned(order: Order): number {
		if (!program?.is_active || !order.customer) return 0;
		return Math.floor(((order.taxable_paise ?? 0) / 10000) * Number(program.points_per_100 ?? 0));
	}

	// ---- table / chair ---------------------------------------------------------------------------------------------
	let resources = $state<Resource[]>([]);
	let resourceId = $state<string | null>(null);
	let resourceOpen = $state(false);
	const STATUS_ORDER: Record<string, number> = { in_use: 0, ready: 1, needs_cleaning: 2, cleaning: 3 };
	const sortedResources = $derived(
		[...resources].sort(
			(a, b) =>
				(STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9) || (a.position ?? 0) - (b.position ?? 0) || a.name.localeCompare(b.name)
		)
	);
	const resourceName = $derived(resources.find((r) => r.id === resourceId)?.name ?? '');
	// The business's word for where a customer is served: Table in a café, Chair in a salon, the owner's own word in a
	// "Not listed" business. Another kind picked in a mixed business (a spa room in a salon) goes by its own kind.
	const MAIN_KIND: Record<string, string> = { cafe: 'table', bakery: 'table', salon: 'chair', boutique: 'room', gym: 'station' };
	const placeLabel = $derived.by(() => {
		const own = ownWord('resource');
		if (own) return own;
		const kinds = new Set(resources.map((r) => r.kind ?? 'other'));
		const single = kinds.size === 1 ? tFirst([`resource.${[...kinds][0]}`], '') : '';
		return tFirst([`sell.place.${app.template}`], single || t('sell.place'));
	});
	const pickedPlaceLabel = $derived.by(() => {
		const kind = resources.find((r) => r.id === resourceId)?.kind;
		const main = MAIN_KIND[app.template];
		return kind && main && kind !== main ? tFirst([`resource.${kind}`], placeLabel) : placeLabel;
	});
	const statusStyle: Record<string, string> = {
		ready: 'bg-success-100 text-success',
		in_use: 'bg-info-100 text-info',
		needs_cleaning: 'bg-warning-100 text-warning',
		cleaning: 'bg-warning-100 text-warning'
	};

	async function loadResources(loc: string) {
		const res = await call(api.GET('/api/resources/'));
		if (loc !== locationId) return;
		resources = (res.data ?? []).filter((r) => r.location === loc && r.is_active !== false);
	}

	$effect(() => {
		const loc = locationId;
		if (loc) untrack(() => loadResources(loc));
	});

	function openResources() {
		loadResources(locationId);
		openSheet(() => (resourceOpen = true));
	}

	/** A table means dine-in, a salon chair means in the shop; taking it off goes back to the usual order type. */
	function chooseResource(id: string | null) {
		resourceId = id;
		resourceOpen = false;
		const place = tillModes.find((m) => PLACE_MODES.includes(m));
		if (id && place) orderMode = place;
		else if (!id && PLACE_MODES.includes(orderMode)) orderMode = savedMode();
		// The party already seated there, unless the count was set by hand.
		if (id && covers === null) covers = resources.find((r) => r.id === id)?.guests || null;
	}

	// ---- how many people (covers) ------------------------------------------------------------------------------------
	// Asked on every bill, next to the phone number, so the day's head count adds up. Empty until someone sets it.
	let covers = $state<number | null>(null);
	const coversText = (n: number) => (n === 1 ? t('sell.guests_one') : t('sell.guests_n', { count: formatNumber(n) }));

	// /app/sell?table=<id>&guests=<n> comes from the floor board: that table, dine-in, and how many sat down.
	$effect(() => {
		const id = page.url.searchParams.get('table');
		if (!id) return;
		const n = Number(page.url.searchParams.get('guests'));
		untrack(() => openTable(id, Number.isInteger(n) && n > 0 ? Math.min(n, 99) : null));
	});

	// /app/sell?from=ai: an order dictated to Vidhura ("two masala dosa for table 2") fills this bill.
	$effect(() => {
		if (page.url.searchParams.get('from') !== 'ai' || !items.length) return;
		untrack(() => takeAiBill());
	});

	async function takeAiBill() {
		const url = new URL(page.url.href);
		url.searchParams.delete('from');
		await goto(url, { replace: true, reset: false });
		const bill = takeBill();
		if (!bill) return;
		for (const ln of bill.lines) {
			const item = items.find((i) => i.id === ln.item);
			if (!item) continue;
			const variant = activeVariants(item)[0]?.id ?? null;
			placeLine(makeLine(item, { variant, open: null, modifiers: [], choices: [], note: ln.note ?? '', qty: ln.qty, staff: null }));
		}
		if (bill.phone) phone = bill.phone;
		if (bill.table) await openTable(bill.table.id, bill.guests ?? null);
		else if (bill.guests) covers = bill.guests;
	}

	async function openTable(id: string, guests: number | null) {
		const url = new URL(page.url.href);
		url.searchParams.delete('table');
		url.searchParams.delete('guests');
		await goto(url, { replace: true, reset: false });
		const res = await call(api.GET('/api/resources/'));
		const table = res.data?.find((r) => r.id === id);
		if (!table) return;
		if (locations.some((l) => l.id === table.location)) chooseLocation(table.location);
		resources = (res.data ?? []).filter((r) => r.location === table.location && r.is_active !== false);
		if (guests) covers = guests;
		chooseResource(id);
	}

	// ---- bill to a business (GST invoice) -------------------------------------------------------------------------
	let b2b = $state(false);
	let buyerName = $state('');
	let buyerGstin = $state('');
	/** A GSTIN the server turned down, with its reason. The bill is priced without it until it is changed. */
	let gstinReject = $state<{ value: string; message: string } | null>(null);
	const gstin = $derived(cleanGstin(buyerGstin));
	const gstinError = $derived(b2b && gstinReject && gstinReject.value === gstin ? gstinReject.message : '');
	/** Sent to the server only once it is whole; a buyer in another state is charged IGST. */
	const quoteGstin = $derived(b2b && gstin.length === 15 && !gstinError ? gstin : '');

	/** The server's message about the GSTIN, if that is what it refused. */
	const gstinProblem = (res: { error: unknown; status: number }, sent: string) =>
		sent && res.status === 400 ? (readError(res.error).fields.buyer_gstin ?? '') : '';
	/** The server's message about the points, if that is what it refused. */
	const pointsProblem = (res: { error: unknown; status: number }, sent: number) =>
		sent && res.status === 400 ? (readError(res.error).fields.redeem_points ?? '') : '';

	// ---- pricing (server quote) ------------------------------------------------------------------------------------
	let quote = $state<Quote | null>(null);
	// The customer screen (a tablet facing the customer) shows the bill as it is being made.
	$effect(() => {
		const q = quote;
		const loc = locationId;
		if (!loc) return;
		if (!q || !q.lines.length) pushDisplay(loc, null);
		else pushDisplay(loc, { lines: q.lines.map((l) => ({ name: l.name, qty: Number(l.qty), total_paise: l.total_paise })), total_paise: q.total_paise });
	});
	let priced = $state<Record<string, QuoteLine>>({});
	let pricing = $state(false);
	let quoteError = $state('');
	let quoteSeq = 0;

	const quoteBody = $derived<QuoteBody>({
		location: locationId,
		lines: cart.map((l) => ({
			item: l.item,
			variant: l.variant,
			qty: String(l.qty),
			unit_price_paise: l.open,
			modifiers: [...l.modifiers],
			choices: l.choices.map((c) => ({ choice: c.choice, options: [...c.options] })),
			note: l.note,
			staff: l.staff
		})),
		discount: discount ? { ...discount } : null,
		offer_code: offerCode,
		buyer_gstin: quoteGstin,
		approval: approval ? { ...approval } : null,
		redeem_points: quoteRedeem,
		customer_phone: phoneOk ? phone.trim() : '',
		// A resumed held bill: priced as checkout will price it (an amount line keeps its description and GST).
		order: heldOrderId
	});

	function remember(keys: string[], data: Quote) {
		quote = data;
		priced = Object.fromEntries(keys.map((k, i) => [k, data.lines[i]]).filter(([, line]) => line));
		quoteError = '';
	}

	// Every change re-prices after a short pause; an older answer never overwrites a newer one.
	$effect(() => {
		const body = $state.snapshot(quoteBody) as QuoteBody;
		const keys = cart.map((l) => l.key);
		const seq = ++quoteSeq;
		kotInfo = ''; // "nothing new to send" no longer holds once the bill changes
		if (!body.lines.length || !body.location) {
			quote = null;
			priced = {};
			pricing = false;
			quoteError = '';
			return;
		}
		pricing = true;
		const timer = setTimeout(async () => {
			const res = await call(api.POST('/api/sales/quote/', { body }));
			if (seq !== quoteSeq) return;
			pricing = false;
			if (!res.data) {
				const bad = gstinProblem(res, body.buyer_gstin);
				if (bad) {
					gstinReject = { value: body.buyer_gstin, message: bad }; // priced again without it
					return;
				}
				const badPoints = pointsProblem(res, body.redeem_points);
				if (badPoints) {
					pointsReject = { value: body.redeem_points, message: badPoints };
					return;
				}
				quoteError = problem(res);
				quote = null;
				// A manager PIN that stopped working (wrong, or locked) has to be typed again.
				if (res.status === 403 && body.approval) approval = null;
				return;
			}
			remember(keys, res.data as Quote);
		}, 250);
		return () => clearTimeout(timer);
	});

	const hasGst = $derived(!!quote && (quote.cgst_paise > 0 || quote.sgst_paise > 0 || quote.igst_paise > 0));
	const needsApproval = $derived(!!quote?.needs_approval && !approval);
	const canPay = $derived(cart.length > 0 && !!quote && !pricing && !quoteError);
	const signed = (paise: number) => `${paise < 0 ? '−' : '+'}${rupees(Math.abs(paise))}`;
	const discountChip = $derived(
		discount
			? discount.kind === 'percent'
				? t('sell.discount.chip_percent', { value: formatNumber(Number(discount.value), 2) })
				: t('sell.discount.chip_flat', { amount: rupees(Number(discount.value)) })
			: offerCode
				? t('sell.discount.chip_offer', { code: offerCode.toUpperCase() })
				: ''
	);

	// ---- sheets: one at a time on phones -----------------------------------------------------------------------
	let cartOpen = $state(false);
	let reopenCart = $state(false);
	let discountOpen = $state(false);
	let approvalOpen = $state(false);
	let payOpen = $state(false);
	let heldOpen = $state(false);

	/** On a phone the bill is itself a sheet: close it while another sheet is up, and bring it back afterwards. */
	function openSheet(show: () => void) {
		if (!wide && cartOpen) {
			cartOpen = false;
			reopenCart = true;
		}
		show();
	}

	$effect(() => {
		if (!reopenCart || pickerOpen || itemOpen || discountOpen || approvalOpen || payOpen || heldOpen || resourceOpen || cancelOpen) return;
		reopenCart = false;
		if (!wide && !done && cart.length) cartOpen = true;
	});

	$effect(() => {
		if (wide) cartOpen = false;
	});

	// ---- discount and manager approval --------------------------------------------------------------------------
	type Intent = 'manual' | 'pay' | 'hold' | 'checkout' | 'kitchen';
	let approvalIntent: Intent = 'manual';
	let pendingPayments: Payment[] = [];

	async function applyDiscount(next: Discount | null, code: string): Promise<string> {
		let needs = false;
		if (cart.length && (next || code)) {
			const body = { ...($state.snapshot(quoteBody) as QuoteBody), discount: next, offer_code: code, approval: null };
			const res = await call(api.POST('/api/sales/quote/', { body }));
			if (!res.data) return problem(res);
			needs = !!(res.data as Quote).needs_approval;
		}
		discount = next;
		offerCode = code;
		approval = null;
		if (needs) askApproval('manual');
		return '';
	}

	function askApproval(intent: Intent) {
		approvalIntent = intent;
		openSheet(() => (approvalOpen = true));
	}

	async function verifyApproval(candidate: Approval): Promise<string> {
		const body = { ...($state.snapshot(quoteBody) as QuoteBody), approval: candidate };
		const keys = cart.map((l) => l.key);
		const res = await call(api.POST('/api/sales/quote/', { body }));
		if (!res.data) return problem(res);
		approval = candidate;
		quoteSeq++; // this answer is the newest
		pricing = false;
		remember(keys, res.data as Quote);
		approvalOpen = false;
		const intent = approvalIntent;
		approvalIntent = 'manual';
		if (intent === 'pay') openPay();
		else if (intent === 'hold') checkout([], true);
		else if (intent === 'kitchen') sendToKitchen();
		else if (intent === 'checkout') {
			const paid = pendingPayments.reduce((sum, p) => sum + p.amount_paise, 0);
			if (paid === res.data.total_paise) checkout(pendingPayments);
			else openPay();
		}
		return '';
	}

	// ---- checkout and hold -----------------------------------------------------------------------------------------
	let busy = $state(false);
	let holding = $state(false);
	let payError = $state('');
	let holdError = $state('');
	let flash = $state('');
	let done = $state<{ order: Order; receipt: ReceiptData; earned: number; email: string; emailed: 'email' | 'preview' | null } | null>(null);
	let drawerTick = $state(0);
	let newSaleEl = $state<HTMLElement | null>(null);

	function openPay() {
		payError = '';
		openSheet(() => (payOpen = true));
		reopenCart = !wide; // back to the bill if payment is cancelled
	}

	function startPay() {
		if (!canPay) return;
		if (!emailValid) {
			emailTouched = true;
			document.getElementById('sell-email')?.focus();
			return;
		}
		if (needsApproval) return askApproval('pay');
		openPay();
	}

	function checkoutBody(payments: Payment[], hold: boolean): CheckoutBody {
		return {
			...($state.snapshot(quoteBody) as QuoteBody),
			order: heldOrderId,
			hold,
			payments,
			customer_phone: phone.trim(),
			customer_name: b2b && buyerName.trim() ? buyerName.trim() : custName.trim(),
			opt_in: phone.trim() && optIn ? true : null,
			...(!hold && emailTyped && emailValid ? { customer_email: emailTyped } : {}),
			resource: resourceId,
			...(covers ? { covers } : {}),
			mode: orderMode,
			channel: 'counter',
			note: '',
			...(cancellations.length ? { cancellations: $state.snapshot(cancellations) as Cancellation[] } : {})
		};
	}

	// ---- taking off what the kitchen already has -----------------------------------------------------------------------
	// Fewer of something the kitchen already got needs a reason (kept on the bill and shown on the kitchen screen).
	// The server says so with a 400 on `cancellations`; we ask why with four big buttons and send it again.
	const CANCEL_REASONS: CancelReason[] = ['changed_mind', 'out_of_stock', 'punched_wrong', 'took_too_long'];
	type CutKey = { item: string; variant: string | null };
	let cancellations = $state<Cancellation[]>([]);
	let cancelAsk = $state<{ intent: 'pay' | 'hold' | 'kitchen'; payments: Payment[]; names: string[]; keys: CutKey[] } | null>(null);
	let cancelOpen = $state(false);

	const cancelProblem = (res: { error: unknown; status: number }) =>
		res.status === 400 ? (readError(res.error).fields.cancellations ?? '') : '';

	/** What the held bill's kitchen tickets have per item and size, against the bill on screen now. */
	async function cutsSinceKitchen(): Promise<{ names: string[]; keys: CutKey[] }> {
		const orderId = heldOrderId;
		if (!orderId) return { names: [], keys: [] };
		const res = await call(api.GET('/api/kitchen/tickets/', { params: { query: { location: locationId, include_served: true } } }));
		const sent = new Map<string, { qty: number; name: string }>();
		for (const tk of (res.data ?? []).filter((x) => x.order === orderId)) {
			for (const row of (Array.isArray(tk.lines) ? tk.lines : []) as { key: string; name: string; qty: number | string }[]) {
				const [item, variant] = row.key.split('|');
				const key = `${item}|${variant}`;
				const got = sent.get(key) ?? { qty: 0, name: row.name };
				got.qty += Number(row.qty);
				sent.set(key, got);
			}
		}
		const now = new Map<string, number>();
		for (const l of cart) now.set(`${l.item}|${l.variant ?? 'None'}`, (now.get(`${l.item}|${l.variant ?? 'None'}`) ?? 0) + l.qty);
		const cut = [...sent].filter(([key, v]) => v.qty - (now.get(key) ?? 0) > 0);
		// A reason for something not cut is ignored by the server, so when unsure send one for everything sent.
		const keys = (cut.length ? cut : [...sent]).map(([key]) => {
			const [item, variant] = key.split('|');
			return { item, variant: variant === 'None' ? null : variant };
		});
		return { names: cut.map(([key, v]) => `${formatNumber(v.qty - (now.get(key) ?? 0), 3)} × ${v.name}`), keys };
	}

	/** Returns false when there is nothing we can ask about (the caller then shows the server's message). */
	async function askWhy(intent: 'pay' | 'hold' | 'kitchen', payments: Payment[]): Promise<boolean> {
		const { names, keys } = await cutsSinceKitchen();
		if (!keys.length) return false;
		cancelAsk = { intent, payments, names, keys };
		payOpen = false;
		openSheet(() => (cancelOpen = true));
		return true;
	}

	function chooseWhy(reason: CancelReason) {
		const ask = cancelAsk;
		if (!ask) return;
		cancellations = ask.keys.map((k) => ({ ...k, reason }));
		cancelOpen = false;
		cancelAsk = null;
		if (ask.intent === 'kitchen') sendToKitchen();
		else if (ask.intent === 'hold') checkout([], true);
		else checkout(ask.payments);
	}

	/** After a bill went through with reasons: "out of stock" marked items sold out, so refresh the tiles. */
	function settleCancellations() {
		if (cancellations.some((c) => c.reason === 'out_of_stock')) loadCatalog(true);
		cancellations = [];
	}

	// One key per attempt: a double tap, or a retry after the connection dropped, can't make a second bill. The same
	// bill sent again keeps its key; any change to it (or a success) starts a new one.
	const orderKeys = attempts();

	async function postOrder(body: CheckoutBody) {
		const res = await call(sendOnce(orderKeys.keyFor(body), (headers) => api.POST('/api/orders/', { body, headers })));
		if (res.data) orderKeys.done();
		return res;
	}

	async function checkout(payments: Payment[], hold = false) {
		busy = true;
		holding = hold;
		payError = '';
		holdError = '';
		const body = checkoutBody(payments, hold);
		const res = await postOrder(body);
		busy = false;
		holding = false;
		if (!res.data) {
			if (errorCode(res.error) === 'discount_needs_approval') {
				pendingPayments = payments;
				payOpen = false;
				askApproval(hold ? 'hold' : 'checkout');
				return;
			}
			const bad = gstinProblem(res, body.buyer_gstin);
			if (bad) {
				gstinReject = { value: body.buyer_gstin, message: bad };
				if (!hold && !payOpen) openSheet(() => (payOpen = true));
				if (hold) holdError = bad;
				return;
			}
			const badPoints = pointsProblem(res, body.redeem_points);
			if (badPoints && !hold) {
				pointsReject = { value: body.redeem_points, message: badPoints };
				if (!payOpen) openSheet(() => (payOpen = true));
				return;
			}
			if (cancelProblem(res) && !body.cancellations?.length && (await askWhy(hold ? 'hold' : 'pay', payments))) return;
			const message = problem(res);
			if (res.status === 403 && approval) approval = null;
			if (hold) holdError = message;
			else {
				payError = message;
				if (!payOpen) openSheet(() => (payOpen = true));
			}
			return;
		}
		const wasHeld = !!heldOrderId;
		settleCancellations();
		if (hold) {
			reopenCart = false;
			cartOpen = false;
			clearSale();
			showFlash(t('sell.held.saved'));
			loadHeld();
			return;
		}
		reopenCart = false;
		payOpen = false;
		cartOpen = false;
		// With "Email bills" on, the server already emailed the bill (or kept a preview while email isn't connected).
		const sentEmail = body.customer_email ?? '';
		const fromServer = (res.data as { emailed?: string | null }).emailed;
		const emailed: 'email' | 'preview' | null =
			fromServer === 'email' || fromServer === 'preview' ? fromServer : fromServer === undefined && sentEmail && settings?.email_bills ? (settings.email_ready ? 'email' : 'preview') : null;
		done = { order: res.data.order, receipt: asReceipt(res.data.receipt), earned: pointsEarned(res.data.order), email: sentEmail, emailed };
		clearSale();
		if (locationId) pushDisplay(locationId, null, t('sell.display.thanks'));
		drawerTick++;
		if (wasHeld) loadHeld();
		await tick();
		window.scrollTo({ top: 0 });
		newSaleEl?.focus();
	}

	const changeDue = $derived(done ? done.receipt.payments.reduce((sum, p) => sum + (p.change_paise || 0), 0) : 0);

	// ---- kitchen tickets (KOT) ----------------------------------------------------------------------------------
	// Sending holds the bill first (the same held bill every round), then the kitchen gets only what changed since
	// the last round: new items, or fewer than before as a cancellation. The bill stays on screen for more rounds.
	let sending = $state(false);
	let kot = $state<{ number: number; token: number | null; lines: KotLine[] } | null>(null);
	let kotInfo = $state('');
	let kotError = $state('');
	let kotRounds = $state(0);

	function ticketLines(ticket: Ticket): KotLine[] {
		const rows = (Array.isArray(ticket.lines) ? ticket.lines : []) as {
			key: string;
			name: string;
			qty: number | string;
			note?: string;
			extras?: LineExtras;
			cancel_reason?: string;
		}[];
		return rows.map((r) => ({
			key: r.key,
			name: r.name,
			qty: Number(r.qty),
			note: r.note ?? '',
			details: [
				...(r.cancel_reason ? [r.cancel_reason] : []),
				...(r.extras?.combo ?? []).map((p) => (p.choice ? `${p.choice}: ${p.name}` : `${formatNumber(p.qty, 3)} × ${p.name}`))
			]
		}));
	}

	async function sendToKitchen() {
		if (!cart.length || busy || sending || !canPay) return;
		if (needsApproval) return askApproval('kitchen');
		sending = true;
		kot = null;
		kotError = '';
		kotInfo = '';
		holdError = '';
		const held = await postOrder(checkoutBody([], true));
		if (!held.data) {
			sending = false;
			if (errorCode(held.error) === 'discount_needs_approval') return askApproval('kitchen');
			if (held.status === 403 && approval) approval = null;
			if (cancelProblem(held) && !cancellations.length && (await askWhy('kitchen', []))) return;
			kotError = problem(held);
			return;
		}
		settleCancellations();
		const id = held.data.order.id;
		heldOrderId = id;
		const sent = await call(api.POST('/api/orders/{id}/send-to-kitchen/', { params: { path: { id } } }));
		sending = false;
		loadHeld();
		if (heldOrderId !== id) return; // the bill on screen changed meanwhile
		if (!sent.data) {
			const message = problem(sent);
			if (sent.status === 400 && /nothing new/i.test(message)) kotInfo = t('sell.kot.nothing_new');
			else kotError = message;
			return;
		}
		kot = { number: sent.data.number, token: sent.data.token ?? null, lines: ticketLines(sent.data) };
		kotRounds += 1;
	}

	/** How many rounds a held bill has already sent (tickets from the last 12 hours). */
	async function countRounds(orderId: string, location: string) {
		if (!usesKitchen) return;
		const res = await call(api.GET('/api/kitchen/tickets/', { params: { query: { location, include_served: true } } }));
		if (res.data && heldOrderId === orderId) kotRounds = res.data.filter((tk) => tk.order === orderId).length;
	}

	function clearSale() {
		cart = [];
		discount = null;
		offerCode = '';
		approval = null;
		phone = '';
		custName = '';
		custEmail = '';
		filledEmail = '';
		emailTouched = false;
		optIn = false;
		known = null;
		resourceId = null;
		covers = null;
		heldOrderId = null;
		payError = '';
		holdError = '';
		confirmClear = false;
		pendingPayments = [];
		cancellations = [];
		redeemPoints = 0;
		pointsReject = null;
		kot = null;
		kotInfo = '';
		kotError = '';
		kotRounds = 0;
		b2b = false;
		buyerName = '';
		buyerGstin = '';
		gstinReject = null;
		orderMode = savedMode();
		orderKeys.done();
	}

	async function newSale() {
		done = null;
		clearSale();
		if (page.url.searchParams.has('order')) await goto('/app/sell', { replace: true, reset: false });
		await tick();
		if (finePointer()) searchEl?.focus();
	}

	let flashTimer: ReturnType<typeof setTimeout> | undefined;
	function showFlash(text: string) {
		flash = text;
		clearTimeout(flashTimer);
		flashTimer = setTimeout(() => (flash = ''), 5000);
	}

	// ---- held bills ------------------------------------------------------------------------------------------------
	let held = $state<Order[]>([]);
	let heldLoading = $state(false);
	let heldError = $state('');

	async function loadHeld() {
		const loc = locationId;
		if (!loc) return;
		heldLoading = true;
		heldError = '';
		const res = await call(api.GET('/api/orders/', { params: { query: { status: 'open', location: loc } } }));
		if (loc !== locationId) return;
		heldLoading = false;
		if (!res.data) {
			held = [];
			heldError = problem(res);
			return;
		}
		held = res.data;
	}

	$effect(() => {
		if (locationId) untrack(loadHeld);
	});

	function openHeld() {
		loadHeld();
		openSheet(() => (heldOpen = true));
	}

	const timeOf = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { timeStyle: 'short' }).format(new Date(iso));
	const heldTitle = (o: Order) => [o.resource_name, o.customer_name].filter(Boolean).join(' · ') || t('sell.held.untitled');
	const heldType = (o: Order) => [o.mode ? modeLabel(o.mode) : '', o.token ? t('sell.token', { token: o.token }) : ''].filter(Boolean).join(' · ');
	const staffName = (id: string) => staff.find((p) => p.id === id)?.name ?? '';
	const heldCount = (o: Order) => o.lines.reduce((sum, l) => sum + Number(l.qty ?? 1), 0);

	/** A held bill's line back on screen, with its add-ons, combo picks and note. */
	function heldLine(l: Order['lines'][number]): Line {
		const extras = (l.extras ?? {}) as LineExtras;
		const sold = extras.modifiers ?? [];
		const modifiers = sold.map((m) => m.id);
		const note = l.note ?? '';
		const qty = Number(l.qty ?? 1);
		const item = items.find((i) => i.id === l.item);
		if (!item) {
			// No longer in the catalogue: keep the line as sold (the server will say if it can't be sold now).
			const sel = { variant: l.variant ?? null, open: null, modifiers, choices: [], note, staff: l.staff ?? null };
			const details = sold.length ? [sold.map((m) => m.name).join(', ')] : [];
			return { key: lineKey(l.item!, sel), item: l.item!, name: l.name, qty, price: l.unit_price_paise, details, ...sel };
		}
		// Combo picks come back by name; match them to the combo's options.
		const parts = [...(extras.combo ?? [])];
		const choices: LineChoice[] = (comboOf(item)?.choices ?? []).map((c) => {
			const options: string[] = [];
			for (const o of c.options) {
				const at = parts.findIndex((p) => p.choice === c.name && p.name === optionName(o, items));
				if (at < 0) continue;
				options.push(o.id);
				parts.splice(at, 1);
			}
			return { choice: c.id, options };
		});
		const addOns = sold.reduce((sum, m) => sum + (m.price_delta_paise ?? 0), 0);
		const open = item.is_open_price ? l.unit_price_paise - addOns : null;
		const line = makeLine(item, { variant: l.variant ?? null, open, modifiers, choices, note, qty, staff: l.staff ?? null });
		// An amount line shows its own description ("Catering advance"), as the bill prints it.
		return { ...line, price: l.unit_price_paise, ...(item.is_open_price ? { name: l.name } : {}) };
	}

	async function resume(order: Order) {
		await catalogReady;
		clearSale();
		done = null;
		if (locations.some((l) => l.id === order.location)) chooseLocation(order.location);
		const lines: Line[] = [];
		for (const l of order.lines) {
			if (!l.item) continue;
			const line = heldLine(l);
			const same = lines.find((x) => x.key === line.key);
			if (same) same.qty += line.qty;
			else lines.push(line);
		}
		cart = lines;
		heldOrderId = order.id;
		countRounds(order.id, order.location);
		resourceId = order.resource ?? null;
		covers = order.covers ?? null;
		orderMode = isMode(order.mode) ? order.mode : savedMode();
		if (order.buyer_gstin) {
			b2b = true;
			buyerGstin = order.buyer_gstin;
			buyerName = order.customer_name ?? '';
		} else {
			custName = order.customer_name ?? '';
		}
		const reason = order.discount_reason ?? '';
		if ((order.discount_paise ?? 0) > 0) {
			if (reason.startsWith('Offer ')) offerCode = reason.slice(6);
			else discount = { kind: 'flat', value: String(order.discount_paise), reason };
		}
		heldOpen = false;
		reopenCart = !wide;
		// The bill keeps its customer only if we can send the phone number back; try to fetch it.
		if (order.customer) {
			const res = await call(api.GET('/api/customers/{id}/', { params: { path: { id: order.customer } } }));
			const full = res.data?.phone ?? '';
			if (heldOrderId === order.id && full && !full.includes('•') && !phone) phone = full;
		}
	}

	// /app/sell?order=<id> opens a held bill.
	let handledOrder = '';
	$effect(() => {
		const id = page.url.searchParams.get('order');
		if (!id) {
			handledOrder = '';
			return;
		}
		if (id === handledOrder) return;
		handledOrder = id;
		untrack(() => openOrder(id));
	});

	async function openOrder(id: string) {
		const res = await call(api.GET('/api/orders/{id}/', { params: { path: { id } } }));
		if (!res.data) {
			showFlash(t('sell.held.not_found'));
			return;
		}
		if (res.data.status !== 'open') {
			showFlash(t('sell.held.closed'));
			return;
		}
		await resume(res.data);
	}

	// ---- keyboard ------------------------------------------------------------------------------------------------
	// Typing anywhere on the screen (or a barcode scanner) goes into the search box.
	function onWindowKey(event: KeyboardEvent) {
		if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || done) return;
		if (event.key.length !== 1 || !/\S/.test(event.key)) return;
		const el = document.activeElement as HTMLElement | null;
		if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable)) return;
		if (document.querySelector('[aria-modal="true"]')) return;
		searchEl?.focus();
	}

	onMount(() => {
		const onWide = () => (wide = wideQuery?.matches ?? true);
		wideQuery?.addEventListener('change', onWide);
		if (finePointer()) searchEl?.focus();
		const refresh = setInterval(() => loadCatalog(true), 120_000); // sold-out marks change during the day
		const minute = setInterval(() => (clock = clockIn(timeZone())), 30_000); // selling hours
		return () => {
			wideQuery?.removeEventListener('change', onWide);
			clearInterval(refresh);
			clearInterval(minute);
			clearTimeout(flashTimer);
			clearTimeout(clearTimer);
		};
	});

	const tile =
		'relative flex min-h-24 w-full flex-col justify-between gap-2 rounded-2xl bg-paper p-3 text-left ring-1 ring-rule transition hover:ring-rule-2 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100';
	const chip = (on: boolean) =>
		`inline-flex min-h-10 shrink-0 items-center gap-2 rounded-full px-3.5 text-sm font-bold whitespace-nowrap ring-1 transition ${on ? 'bg-ink text-paper ring-ink' : 'bg-paper text-ink-2 ring-rule-2 hover:bg-wash'}`;
	const extra = (on: boolean) =>
		`inline-flex min-h-10 items-center gap-1.5 rounded-lg px-3 text-sm font-bold ring-1 transition ${on ? 'bg-accent-100 text-accent-txt ring-accent-200' : 'bg-paper text-ink-2 ring-rule-2 hover:bg-wash'}`;
</script>

<svelte:window onkeydown={onWindowKey} />

<!-- how many people: "–" until set, the first tap on + makes it 1 -->
{#snippet guestsStepper()}
	<div class="flex shrink-0 items-center rounded-lg bg-paper ring-1 ring-rule-2" role="group" aria-label={t('sell.guests')}>
		<button
			type="button"
			class="grid size-11 place-items-center rounded-l-lg text-lg font-bold hover:bg-wash disabled:opacity-40"
			aria-label={t('sell.guests_less')}
			disabled={!covers}
			onclick={() => (covers = covers && covers > 1 ? covers - 1 : null)}>−</button
		>
		<span class="flex min-w-12 flex-col items-center leading-none" aria-live="polite">
			<span class="text-base font-extrabold tabular">{covers ? formatNumber(covers) : '–'}</span>
			<span class="mt-0.5 text-[0.6875rem] font-semibold text-slate">{t('sell.guests_short')}</span>
		</span>
		<button
			type="button"
			class="grid size-11 place-items-center rounded-r-lg text-lg font-bold hover:bg-wash"
			aria-label={t('sell.guests_more')}
			onclick={() => (covers = Math.min((covers ?? 0) + 1, 99))}>+</button
		>
	</div>
{/snippet}

{#snippet totalRow(label: string, value: string, style = '')}
	<div class="flex justify-between gap-3 {style}"><span>{label}</span><span class="tabular">{value}</span></div>
{/snippet}

{#snippet cartPanel(inSheet: boolean)}
	<div class="flex min-h-0 flex-1 flex-col">
		<div class="flex items-center justify-between gap-2 {inSheet ? 'pb-3' : 'border-b border-rule px-4 py-3'}">
			<div class="min-w-0">
				{#if !inSheet}
					<h2 class="text-lg font-extrabold">
						{t('sell.bill')}
						{#if itemCount}<span class="text-sm font-semibold text-slate">· {t('sell.items_count', { count: formatNumber(itemCount) })}</span>{/if}
					</h2>
				{/if}
				{#if inSheet && itemCount}<p class="text-sm font-semibold text-slate">{t('sell.items_count', { count: formatNumber(itemCount) })}</p>{/if}
				{#if heldOrderId}<p class="text-xs font-bold text-info">{t('sell.held.resumed')}</p>{/if}
				{#if kotRounds > 0}<p class="text-xs font-bold text-success">{t('sell.kot.rounds', { count: formatNumber(kotRounds) })}</p>{/if}
			</div>
			{#if cart.length}
				<button
					type="button"
					class="min-h-9 rounded-lg px-2.5 text-sm font-semibold transition {confirmClear ? 'bg-danger-100 text-danger' : 'text-slate hover:bg-surface'}"
					onclick={clearBill}
				>
					{confirmClear ? t('sell.clear_confirm') : t('sell.clear')}
				</button>
			{/if}
		</div>

		{#if modeChoices.length > 1}
			<div class={inSheet ? 'pb-3' : 'px-4 pt-3'}>
				<div class="grid grid-cols-[repeat(auto-fit,minmax(4.25rem,1fr))] gap-1 rounded-xl bg-surface p-1" role="radiogroup" aria-label={t('sell.mode.label')}>
					{#each modeChoices as m (m)}
						{@const on = orderMode === m}
						<button
							type="button"
							role="radio"
							aria-checked={on}
							class="min-h-10 rounded-lg px-1.5 text-[0.8125rem] leading-tight font-bold transition {on ? 'bg-ink text-paper shadow-sm' : 'text-ink-2 hover:bg-paper'}"
							onclick={() => chooseMode(m)}
						>
							{modeLabel(m)}
						</button>
					{/each}
				</div>
			</div>
		{/if}

		<div class="min-h-0 flex-1 {inSheet ? '' : 'overflow-y-auto px-4'}">
			{#if !cart.length}
				<p class="py-10 text-center text-slate">{t('sell.empty_bill')}</p>
			{:else}
				<ul class="divide-y divide-rule" aria-label={t('sell.bill')}>
					{#each cart as line (line.key)}
						{@const p = priced[line.key]}
						{@const stale = !p || Number(p.qty) !== line.qty}
						<li class="py-3">
							<div class="flex items-start justify-between gap-3">
								<button
									type="button"
									class="min-w-0 rounded text-left leading-snug hover:underline hover:decoration-dotted hover:underline-offset-4"
									title={t('sell.line.change')}
									onclick={() => editLine(line)}
								>
									<span class="block font-semibold">{line.name}<span class="sr-only"> · {t('sell.line.change')}</span></span>
									{#each line.details as d, i (i)}<span class="block text-sm text-slate">{d}</span>{/each}
									{#if line.note}<span class="block text-sm font-semibold text-warning">{t('sell.line.note', { note: line.note })}</span>{/if}
								</button>
								<p class="shrink-0 font-bold tabular {stale ? 'text-slate' : ''}">{p ? rupees(p.total_paise) : '…'}</p>
							</div>
							<div class="mt-1.5 flex items-center justify-between gap-2">
								<p class="min-w-0 text-sm text-slate tabular">
									{rupees(p?.unit_price_paise ?? line.price)}{p?.tax_pct ? ` · GST ${formatNumber(p.tax_pct, 2)}%` : ''}{#if p?.discount_paise}<span class="text-success">{` · ${t('receipt.discount')} −${rupees(p.discount_paise)}`}</span>{/if}{#if line.staff}{#if staffName(line.staff)}<span class="font-semibold text-ink-2"
												><span class="sr-only">{` · ${t('sell.staff.label')}: `}</span><span aria-hidden="true">{' · '}</span>{staffName(line.staff)}</span
											>{:else}<span class="font-semibold text-warning">{` · ${t('sell.staff.not_here')}`}</span>{/if}{/if}
								</p>
								<div class="flex shrink-0 items-center gap-1">
									<button type="button" class="grid size-10 place-items-center rounded-lg text-slate hover:bg-surface hover:text-danger" aria-label={t('sell.remove', { name: line.name })} onclick={() => removeLine(line)}>
										<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
											><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg
										>
									</button>
									<div class="flex items-center rounded-lg ring-1 ring-rule-2">
										<button type="button" class="grid size-10 place-items-center rounded-l-lg text-lg font-bold hover:bg-wash" aria-label={t('sell.less', { name: line.name })} onclick={() => less(line)}>−</button>
										<span class="min-w-8 text-center font-bold tabular" aria-live="polite">{formatNumber(line.qty, 3)}</span>
										<button type="button" class="grid size-10 place-items-center rounded-r-lg text-lg font-bold hover:bg-wash" aria-label={t('sell.more', { name: line.name })} onclick={() => (line.qty += 1)}>+</button>
									</div>
								</div>
							</div>
						</li>
					{/each}
				</ul>
			{/if}

			<section class="border-t border-rule py-3" aria-labelledby="cust-title">
				<h3 id="cust-title" class="mb-2 text-sm font-semibold text-ink-2">
					{t('sell.customer')} <span class="font-normal text-slate">({t('common.optional')})</span>
				</h3>
				<div class="flex gap-2">
					<input type="tel" inputmode="tel" autocomplete="off" class="input min-w-0 flex-1" placeholder={t('sell.phone')} aria-label={t('sell.phone')} bind:value={phone} />
					{@render guestsStepper()}
				</div>
				<input autocomplete="off" class="input mt-2" placeholder={t('sell.name')} aria-label={t('sell.name')} bind:value={custName} />
				<input
					id="sell-email"
					type="email"
					inputmode="email"
					autocomplete="off"
					autocapitalize="off"
					spellcheck="false"
					maxlength="254"
					class="input mt-2"
					placeholder={t('ebill.email_field')}
					aria-label={t('ebill.email_field')}
					aria-invalid={emailError ? 'true' : undefined}
					aria-describedby={emailError ? 'sell-email-error' : undefined}
					bind:value={custEmail}
					onblur={() => (emailTouched = true)}
					oninput={() => emailTouched && emailValid && (emailTouched = false)}
				/>
				{#if emailError}<p id="sell-email-error" class="mt-1.5 text-sm text-danger" role="alert">{emailError}</p>{/if}
				{#if lookup === 'looking'}
					<p class="mt-2 text-sm text-slate">{t('sell.looking_up')}</p>
				{:else if lookup === 'found' && known}
					<div class="mt-2 rounded-xl bg-success-100 px-3 py-2 text-sm text-success">
						<p class="font-bold">{t('sell.welcome_back', { name: known.name || t('sell.customer') })}</p>
						<p>
							{t('sell.visits', { count: formatNumber(known.visits) })} · {segmentLabel(known.segment)}
							{#if known.udhaar_paise > 0}· <span class="font-bold text-warning">{t('sell.udhaar_due', { amount: rupees(known.udhaar_paise) })}</span>{/if}
						</p>
					</div>
				{:else if lookup === 'new'}
					<p class="mt-2 text-sm font-semibold text-info">{t('sell.new_customer')}</p>
				{/if}
				{#if askOptIn}
					<label class="mt-2 flex min-h-10 items-center gap-2 text-sm font-semibold">
						<input type="checkbox" class="size-5 accent-ink" bind:checked={optIn} />{t('sell.opt_in')}
					</label>
				{:else if phoneOk && known?.marketing_opt_in}
					<p class="mt-2 text-sm text-slate">{t('sell.opted_in')}</p>
				{/if}
			</section>

			<div class="flex flex-wrap gap-2 border-t border-rule py-3">
				<button type="button" class={extra(!!discountChip)} onclick={() => openSheet(() => (discountOpen = true))}>
					{discountChip || t('sell.add_discount')}
				</button>
				{#if resources.length}
					<button type="button" class={extra(!!resourceName)} onclick={openResources}>
						{resourceName ? `${pickedPlaceLabel}: ${resourceName}${covers ? ` · ${coversText(covers)}` : ''}` : t('sell.add_place', { place: placeLabel.toLowerCase() })}
					</button>
				{/if}
			</div>
		</div>

		<div class="flex flex-col gap-2 {inSheet ? 'border-t border-rule pt-3' : 'border-t border-rule px-4 py-3'}">
			{#if quoteError}<Notice kind="danger">{quoteError}</Notice>{/if}
			{#if holdError}<Notice kind="danger">{holdError}</Notice>{/if}
			{#if kotError}<Notice kind="danger">{kotError}</Notice>{/if}
			{#if kotInfo}<Notice kind="info">{kotInfo}</Notice>{/if}
			{#if kot}
				<section class="rounded-xl bg-success-100 px-3 py-2.5 text-success" aria-live="polite" aria-labelledby="kot-title">
					<div class="flex items-center justify-between gap-2">
						<h3 id="kot-title" class="flex items-center gap-2 text-sm font-extrabold">
							<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="currentColor" aria-hidden="true"
								><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
							>
							{kot.token ? t('sell.kot.sent_token', { number: kot.number, token: kot.token }) : t('sell.kot.sent', { number: kot.number })}
						</h3>
						<button type="button" class="grid size-8 place-items-center rounded-lg hover:bg-paper/60" aria-label={t('common.close')} onclick={() => (kot = null)}>
							<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
								><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg
							>
						</button>
					</div>
					<ul class="mt-1 flex max-h-28 flex-col gap-1 overflow-y-auto text-sm text-ink">
						{#each kot.lines as l (l.key)}
							<li class={l.qty < 0 ? 'text-danger' : ''}>
								<span class="font-bold tabular">{formatNumber(Math.abs(l.qty), 3)} ×</span>
								<span class={l.qty < 0 ? 'line-through' : ''}>{l.name}</span>
								{#if l.qty < 0}<span class="ml-1 rounded bg-danger px-1 text-xs font-bold text-paper">{t('sell.kot.cancel')}</span>{/if}
								{#each l.details as d, i (i)}<span class="block pl-5 text-xs text-slate">{d}</span>{/each}
								{#if l.note}<span class="block pl-5 text-xs font-semibold text-warning">{t('sell.line.note', { note: l.note })}</span>{/if}
							</li>
						{/each}
					</ul>
				</section>
			{/if}
			{#if needsApproval}
				<Notice kind="warning">
					{t('sell.needs_approval')}
					<button type="button" class="ml-1 font-bold underline underline-offset-2" onclick={() => askApproval('manual')}>{t('sell.ask_manager')}</button>
				</Notice>
			{:else if approval && quote?.discount_paise}
				<p class="text-xs font-semibold text-success">{t('sell.approved')}</p>
			{/if}

			{#if b2b && (buyerName.trim() || gstin)}
				<p class="text-xs font-semibold text-info">
					{t('sell.b2b.note', { name: buyerName.trim() || '—', gstin: gstin || '—' })}{#if gstinError}<span class="text-danger">{` · ${t('sell.b2b.gstin_wrong')}`}</span>{/if}
				</p>
			{/if}
			{#if quote}
				<div class="flex flex-col gap-1 text-sm transition-opacity {pricing ? 'opacity-60' : ''}">
					{@render totalRow(t('receipt.subtotal'), rupees(quote.gross_paise))}
					{#if quote.discount_paise - (quote.loyalty_paise ?? 0) > 0}
						{@render totalRow(
							quote.offer ? `${t('receipt.discount')} (${quote.offer})` : t('receipt.discount'),
							`−${rupees(quote.discount_paise - (quote.loyalty_paise ?? 0))}`,
							'font-semibold text-success'
						)}
					{/if}
					{#if quote.loyalty_paise}
						{@render totalRow(t('sell.points.row', { points: formatNumber(quote.loyalty_points) }), `−${rupees(quote.loyalty_paise)}`, 'font-semibold text-success')}
					{/if}
					{#if hasGst}
						{@render totalRow(t('receipt.taxable'), rupees(quote.taxable_paise), 'text-slate')}
						{#if quote.igst_paise}
							{@render totalRow('IGST', rupees(quote.igst_paise), 'text-slate')}
						{:else}
							{@render totalRow('CGST', rupees(quote.cgst_paise), 'text-slate')}
							{@render totalRow('SGST', rupees(quote.sgst_paise), 'text-slate')}
						{/if}
					{/if}
					{#if quote.round_off_paise}{@render totalRow(t('receipt.round_off'), signed(quote.round_off_paise), 'text-slate')}{/if}
					<div class="mt-1 flex items-baseline justify-between gap-3 border-t border-rule pt-2">
						<span class="text-base font-extrabold">{t('receipt.total')}</span>
						<span class="text-3xl font-extrabold tabular" aria-live="polite">{rupees(quote.total_paise)}</span>
					</div>
				</div>
			{:else if pricing}
				<p class="py-2 text-sm text-slate">{t('sell.pricing')}</p>
			{/if}

			{#if usesKitchen}
				<Button variant="secondary" class="mt-1 min-h-12 w-full" disabled={!canPay || busy || sending} loading={sending} onclick={sendToKitchen}>
					<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
						><path
							d="M3.105 2.288a.75.75 0 0 0-.826.95l1.414 4.926A1.5 1.5 0 0 0 5.135 9.25h6.115a.75.75 0 0 1 0 1.5H5.135a1.5 1.5 0 0 0-1.442 1.086l-1.414 4.926a.75.75 0 0 0 .826.95 28.897 28.897 0 0 0 15.293-7.155.75.75 0 0 0 0-1.114A28.897 28.897 0 0 0 3.105 2.288Z"
						/></svg
					>
					{t('sell.kot.send')}
				</Button>
			{/if}
			<div class="mt-1 flex gap-2">
				<Button variant="secondary" class="min-h-12" disabled={!cart.length || busy || sending} loading={holding} onclick={() => checkout([], true)}>{t('sell.hold')}</Button>
				<Button
					class="min-h-12 flex-1 text-base disabled:!bg-surface disabled:!text-slate disabled:!opacity-100 disabled:!shadow-[inset_0_0_0_1px_var(--color-rule)]"
					disabled={!canPay || busy || sending}
					onclick={startPay}
				>
					{quote && cart.length ? t('sell.pay_amount', { amount: rupees(quote.total_paise) }) : t('sell.pay')}
				</Button>
			</div>
		</div>
	</div>
{/snippet}

<div class="mb-4 flex flex-wrap items-end justify-between gap-3">
	<div class="min-w-0">
		<p class="eyebrow mb-1 truncate">{app.session?.tenant.name}{locations.length > 1 && locationName ? ` · ${locationName}` : ''}</p>
		<h1 class="text-3xl font-extrabold">{t('sell.title')}</h1>
	</div>
	{#if canSell && locationId && !done}
		<div class="flex flex-wrap items-center gap-2">
			{#if locations.length > 1}
				<label class="sr-only" for="sell-location">{t('sell.location')}</label>
				<select id="sell-location" class="input min-h-10 w-auto max-w-[12rem] py-2 text-sm font-bold" value={locationId} onchange={(e) => chooseLocation(e.currentTarget.value)}>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			{/if}
			<button type="button" class={chip(false)} onclick={openHeld}>
				{t('sell.held.button')}
				{#if held.length}<span class="grid min-w-6 place-items-center rounded-full bg-ink px-1.5 text-xs text-paper tabular">{held.length}</span>{/if}
			</button>
			{#if canDrawer}<DrawerChip location={locationId} refresh={drawerTick} />{/if}
		</div>
	{/if}
</div>

{#if flash}<div class="mb-4"><Notice kind="success">{flash}</Notice></div>{/if}

{#if !canSell}
	<Notice kind="warning">{t('sell.no_permission')}</Notice>
{:else if !locationId}
	<Notice kind="warning">{t('sell.no_location')}</Notice>
{:else if done}
	<!-- Paid: on wide screens the bill on the left and what to do next on the right (kept in view while the bill
	     scrolls); on phones the actions come first, then the bill. -->
	<section class="mx-auto grid w-full max-w-5xl items-start gap-6 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]" aria-labelledby="done-title">
		<h2 id="done-title" class="sr-only">{t('sell.done.title')}</h2>
		<div class="flex min-w-0 flex-col gap-4 lg:sticky lg:top-4 lg:order-2">
		<Notice kind="success">
			{done.order.bill_number ? t('sell.done.paid_bill', { bill: done.order.bill_number }) : t('sell.done.paid')}
		</Notice>
		{#if done.order.token}
			<div class="rounded-2xl bg-paper p-5 text-center text-ink ring-2 ring-ink" role="status">
				<p class="text-sm font-bold tracking-widest uppercase">
					{done.order.mode && done.order.mode !== 'counter' ? `${t('sell.done.token')} · ${modeLabel(done.order.mode)}` : t('sell.done.token')}
				</p>
				<p class="mt-1 text-7xl leading-none font-extrabold tabular" aria-label={t('sell.token', { token: done.order.token })}>{done.order.token}</p>
				<p class="mt-2 text-sm text-slate">{t('sell.done.token_hint')}</p>
			</div>
		{:else if done.order.mode && done.order.mode !== 'counter' && modeChoices.length > 1}
			<p class="text-center text-lg font-extrabold">{modeLabel(done.order.mode)}</p>
		{/if}
		{#if done.earned > 0}
			<p class="text-center font-bold text-success">{t('sell.points.earned', { points: formatNumber(done.earned) })}</p>
		{/if}
		{#if changeDue > 0}
			<div class="rounded-2xl bg-paper p-5 text-center ring-1 ring-rule">
				<p class="eyebrow">{t('sell.done.change')}</p>
				<p class="mt-1 text-4xl font-extrabold tabular">{rupees(changeDue)}</p>
			</div>
		{/if}
		<div class="flex gap-2">
			<button
				bind:this={newSaleEl}
				type="button"
				class="inline-flex min-h-12 flex-1 items-center justify-center rounded-lg bg-ink px-4 text-base font-bold text-paper transition hover:bg-ink-2"
				onclick={newSale}
			>
				{t('sell.done.new_sale')}
			</button>
			<Button variant="secondary" class="min-h-12" onclick={() => window.print()}>{t('receipt.print')}</Button>
		</div>
		<div class="rounded-2xl bg-paper p-4 ring-1 ring-rule">
		<SendBill
			order={{
				id: done.order.id,
				status: 'paid',
				customer: done.order.customer ?? null,
				customer_phone: done.receipt.customer?.phone ?? null,
				customer_name: done.order.customer_name,
				bill_number: done.order.bill_number,
				total_paise: done.order.total_paise,
				customer_email: done.email || undefined,
				emailed: done.emailed
			}}
			compact
		/>
		</div>
		</div>
		<div class="min-w-0 overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-rule lg:order-1">
			<Receipt receipt={done.receipt} />
		</div>
	</section>
{:else}
	<div class="grid items-start gap-6 md:grid-cols-[minmax(0,1fr)_20rem] xl:grid-cols-[minmax(0,1fr)_23rem]">
		<div class="flex min-w-0 flex-col gap-3">
			<div>
				<label class="sr-only" for="sell-search">{t('sell.search')}</label>
				<div class="relative">
					<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 left-3 size-5 -translate-y-1/2 text-slate" fill="currentColor" aria-hidden="true"
						><path d="M8.5 3a5.5 5.5 0 1 0 3.3 9.9l3.65 3.65a.75.75 0 1 0 1.06-1.06l-3.65-3.65A5.5 5.5 0 0 0 8.5 3Zm-4 5.5a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z" /></svg
					>
					<input
						id="sell-search"
						bind:this={searchEl}
						type="search"
						class="input min-h-12 pl-10 text-base"
						placeholder={t('sell.search_placeholder')}
						autocomplete="off"
						spellcheck="false"
						enterkeyhint="go"
						bind:value={search}
						oninput={() => (searchMiss = '')}
						onkeydown={onSearchKey}
					/>
				</div>
				{#if searchMiss}<p class="mt-1.5 text-sm font-semibold text-danger" role="alert">{searchMiss}</p>{/if}
			</div>

			{#if tabs.length && !query}
				<div
					class="-mx-4 flex gap-2 overflow-x-auto px-4 pt-0.5 pb-1 [scrollbar-width:none] [mask-image:linear-gradient(to_right,transparent,#000_1rem,#000_calc(100%-1rem),transparent)] [&::-webkit-scrollbar]:hidden"
					role="group"
					aria-label={t('sell.categories')}
				>
					<button type="button" class={chip(!category)} aria-pressed={!category} onclick={() => (category = '')}>{t('sell.all')}</button>
					{#each tabs as c (c.id)}
						<button type="button" class={chip(category === c.id)} aria-pressed={category === c.id} onclick={() => (category = c.id)}>
							{c.name}
						</button>
					{/each}
				</div>
			{/if}

			{#if loading}
				<div class="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-2 xl:grid-cols-3" aria-hidden="true">
					{#each [1, 2, 3, 4, 5, 6] as n (n)}<div class="h-24 animate-pulse rounded-2xl bg-surface"></div>{/each}
				</div>
				<p class="sr-only" role="status">{t('common.loading')}</p>
			{:else if catalogError}
				<Notice kind="danger">{catalogError}</Notice>
				<Button variant="secondary" class="self-start" onclick={() => loadCatalog()}>{t('common.retry')}</Button>
			{:else if !items.length}
				<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('sell.no_items')}</p>
			{:else if !visible.length}
				<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{query ? t('sell.no_match', { text: search.trim() }) : t('sell.empty_category')}</p>
			{:else}
				<ul class="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
					{#each visible as item (item.id)}
						{@const n = countByItem[item.id] ?? 0}
						{@const off = !item.sold_out && offHours(item)}
						{@const pic = item.photo_url}
						<li>
							<button type="button" class="{tile} {n ? '!ring-2 !ring-ink' : ''}" disabled={item.sold_out || off} onclick={() => addItem(item)}>
								<!-- the item's own photo sits beside the name; on phones it moves down by the price so the name keeps the width.
								     No stand-in picture here: one category photo on every tile would show the wrong dish. -->
								<span class="flex min-w-0 items-start gap-2 pr-6">
									{#if pic}<img src={pic} alt="" loading="lazy" decoding="async" class="hidden size-11 shrink-0 rounded-lg bg-surface object-cover sm:block" />{/if}
									<span class="line-clamp-2 leading-snug font-bold">{item.name}</span>
								</span>
								<span class="flex items-end justify-between gap-2">
									<span class="flex min-w-0 items-center gap-1.5 text-xs text-slate">
										{#if pic}<img src={pic} alt="" loading="lazy" decoding="async" class="size-8 shrink-0 rounded-md bg-surface object-cover sm:hidden" />{/if}
										{#if item.is_combo}<span class="shrink-0 rounded bg-accent-100 px-1 py-0.5 text-[0.65rem] font-bold text-accent-txt uppercase">{t('sell.combo.badge')}</span>{/if}
										<span class="truncate">{item.code ?? ''}</span>
									</span>
									{#if item.sold_out}
										<span class="shrink-0 rounded bg-surface px-1.5 py-0.5 text-xs font-bold text-slate uppercase">{t('sell.sold_out')}</span>
									{:else if off}
										<span class="shrink-0 rounded bg-surface px-1.5 py-0.5 text-xs font-bold text-slate tabular" title={t('sell.hours', { from: hhmm(item.available_from), until: hhmm(item.available_until) })}
											><span class="sr-only">{t('sell.hours', { from: hhmm(item.available_from), until: hhmm(item.available_until) })}</span><span aria-hidden="true">{hoursLabel(item)}</span></span
										>
									{:else}
										<span class="shrink-0 font-extrabold tabular">{priceLabel(item)}</span>
									{/if}
								</span>
								{#if n}
									<span class="absolute top-2 right-2 grid min-w-6 place-items-center rounded-full bg-ink px-1.5 text-xs font-bold text-paper tabular">
										<span class="sr-only">{t('sell.in_bill')}</span>{formatNumber(n, 3)}
									</span>
								{/if}
							</button>
						</li>
					{/each}
				</ul>
			{/if}
		</div>

		{#if wide}
			<aside class="sticky top-20 flex max-h-[calc(100dvh-10.5rem)] min-h-[24rem] flex-col overflow-hidden rounded-2xl bg-paper ring-1 ring-rule" aria-label={t('sell.bill')}>
				{@render cartPanel(false)}
			</aside>
		{/if}
	</div>

	{#if !wide}
		<div class="h-20" aria-hidden="true"></div>
		<div class="fixed inset-x-0 bottom-0 z-30 border-t border-rule bg-paper/95 px-4 py-3 backdrop-blur">
			<button
				type="button"
				class="flex min-h-12 w-full items-center justify-between gap-3 rounded-xl bg-ink px-4 py-2 text-paper transition hover:bg-ink-2 disabled:cursor-not-allowed disabled:bg-surface disabled:text-slate disabled:shadow-[inset_0_0_0_1px_var(--color-rule)] disabled:[&_.text-on-dark-2]:text-slate"
				disabled={!cart.length}
				onclick={() => (cartOpen = true)}
			>
				<span class="min-w-0 truncate text-left font-bold"
					>{cart.length ? t('sell.items_count', { count: formatNumber(itemCount) }) : t('sell.empty_bar')}{#if cart.length && modeChoices.length > 1}<span class="font-semibold text-on-dark-2">{` · ${modeLabel(orderMode)}`}</span>{/if}</span
				>
				<span class="flex items-center gap-2">
					{#if cart.length}<span class="text-lg font-extrabold tabular">{quote ? rupees(quote.total_paise) : '…'}</span>{/if}
					<span class="text-sm font-semibold text-on-dark-2">{t('sell.view_bill')}</span>
				</span>
			</button>
		</div>
		<Sheet bind:open={cartOpen} title={t('sell.bill')}>
			{@render cartPanel(true)}
		</Sheet>
	{/if}
{/if}

<!-- size / price picker -->
<Sheet bind:open={pickerOpen} title={picker?.item.name ?? ''}>
	{#if picker}
		<form class="flex flex-col gap-4" onsubmit={addPicked}>
			{#if pickerVariants.length}
				<fieldset>
					<legend class="mb-2 text-sm font-semibold text-ink-2">{t('sell.pick_size')}</legend>
					<div class="grid grid-cols-2 gap-2">
						{#each pickerVariants as v (v.id ?? v.name)}
							<button
								type="button"
								class="flex min-h-14 flex-col items-start justify-center rounded-xl px-3 py-2 text-left ring-1 transition {picker.item.is_open_price && picker.variant === v.id ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-wash'}"
								onclick={() => pickVariant(v)}
							>
								<span class="font-bold">{v.name}</span>
								{#if !picker.item.is_open_price}<span class="text-sm tabular">{rupees(v.price_paise)}</span>{/if}
							</button>
						{/each}
					</div>
				</fieldset>
			{/if}
			{#if picker.item.is_open_price}
				<Field id="open-price" label={t('sell.enter_price')} error={picker.error}>
					<input id="open-price" bind:this={priceEl} class="input text-lg tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={picker.price} />
				</Field>
				<div class="flex justify-end gap-2">
					<Button variant="ghost" onclick={() => (pickerOpen = false)}>{t('common.cancel')}</Button>
					<Button type="submit">{t('sell.add_to_bill')}</Button>
				</div>
			{/if}
		</form>
	{/if}
</Sheet>

<!-- add-ons, combo picks, note -->
<ItemSheet bind:open={itemOpen} item={sheetItem} {items} location={locationId} initial={sheetInitial} {staff} {lastStaff} onsave={saveOptions} />

<DiscountSheet bind:open={discountOpen} {discount} {offerCode} {canDiscount} onapply={applyDiscount} />

<ApprovalSheet bind:open={approvalOpen} verify={verifyApproval} />

<PaySheet
	bind:open={payOpen}
	total={quote?.total_paise ?? 0}
	methods={settings?.payment_methods ?? []}
	upiVpa={settings?.upi_vpa ?? ''}
	upiName={settings?.upi_name || app.session?.tenant.name || ''}
	hasPhone={phoneOk}
	{busy}
	{pricing}
	error={payError}
	bind:b2b
	bind:buyerName
	bind:buyerGstin
	{gstinError}
	taxes={quote ? { cgst: quote.cgst_paise, sgst: quote.sgst_paise, igst: quote.igst_paise } : null}
	points={canRedeem
		? { name: known?.name ?? '', balance: pointsBalance, valuePaise: program?.point_value_paise ?? 100, min: program?.min_redeem_points ?? 0, max: maxRedeem }
		: null}
	bind:redeem={redeemPoints}
	{pointsError}
	pointsOff={quote?.loyalty_paise ?? 0}
	location={locationId}
	phone={phoneOk ? phone.trim() : ''}
	{upiOnline}
	onconfirm={(payments) => checkout(payments)}
/>

<!-- table / chair -->
<Sheet bind:open={resourceOpen} title={t('sell.place_title', { place: placeLabel.toLowerCase() })}>
	<div class="flex flex-col gap-4">
		<p class="text-sm text-slate">{t('sell.place_intro')}</p>
		{#if resourceId}
			<div class="flex items-center justify-between gap-3 rounded-xl bg-wash px-3 py-2">
				<p class="min-w-0 truncate text-sm font-bold">{resourceName}{covers ? ` · ${coversText(covers)}` : ''}</p>
				{@render guestsStepper()}
			</div>
		{/if}
		{#if !sortedResources.length}
			<p class="rounded-2xl bg-wash p-6 text-center text-slate">{t('sell.no_places')}</p>
		{:else}
			<ul class="grid grid-cols-2 gap-2 sm:grid-cols-3">
				{#each sortedResources as r (r.id)}
					<li>
						<button
							type="button"
							class="flex min-h-16 w-full flex-col items-start justify-center gap-1 rounded-xl px-3 py-2 text-left ring-1 transition {resourceId === r.id ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-wash'}"
							aria-pressed={resourceId === r.id}
							onclick={() => chooseResource(r.id)}
						>
							<span class="font-extrabold">{r.name}</span>
							<span class="rounded px-1.5 py-0.5 text-xs font-bold {statusStyle[r.status] ?? 'bg-surface text-slate'}">{tFirst([`floor.status.${r.status}`], r.status)}</span>
						</button>
					</li>
				{/each}
			</ul>
		{/if}
		<div class="flex justify-end gap-2">
			{#if resourceId}<Button variant="ghost" onclick={() => chooseResource(null)}>{t('sell.place_none')}</Button>{/if}
			<Button variant="secondary" onclick={() => (resourceOpen = false)}>{t('common.close')}</Button>
		</div>
	</div>
</Sheet>

<!-- why something the kitchen already has is coming off -->
<Sheet bind:open={cancelOpen} title={t('sell.cut.title')}>
	{#if cancelAsk}
		<div class="flex flex-col gap-4">
			<p class="text-slate">{t('sell.cut.intro')}</p>
			{#if cancelAsk.names.length}
				<ul class="flex flex-col gap-1 rounded-xl bg-wash p-3 font-bold">
					{#each cancelAsk.names as n, i (i)}<li>{n}</li>{/each}
				</ul>
			{/if}
			<div class="grid gap-2 sm:grid-cols-2">
				{#each CANCEL_REASONS as r (r)}
					<button
						type="button"
						class="flex min-h-16 flex-col items-start justify-center rounded-xl bg-paper px-4 py-3 text-left ring-1 ring-rule-2 transition hover:bg-wash active:scale-[0.99]"
						onclick={() => chooseWhy(r)}
					>
						<span class="text-base font-extrabold">{t(`cancel.${r}`)}</span>
						{#if r === 'out_of_stock'}<span class="text-sm text-slate">{t('sell.cut.sold_out_note')}</span>{/if}
					</button>
				{/each}
			</div>
			<div class="flex justify-end">
				<Button variant="ghost" onclick={() => ((cancelOpen = false), (cancelAsk = null))}>{t('common.cancel')}</Button>
			</div>
		</div>
	{/if}
</Sheet>

<!-- held bills -->
<Sheet bind:open={heldOpen} title={t('sell.held.title')}>
	<div class="flex flex-col gap-3">
		{#if cart.length && !heldOrderId}<Notice kind="warning">{t('sell.held.replace_warning')}</Notice>{/if}
		{#if heldLoading && !held.length}
			<p class="text-slate">{t('common.loading')}</p>
		{:else if heldError}
			<Notice kind="danger">{heldError}</Notice>
		{:else if !held.length}
			<p class="rounded-2xl bg-wash p-6 text-center text-slate">{t('sell.held.empty')}</p>
		{:else}
			<ul class="flex flex-col gap-2">
				{#each held as o (o.id)}
					<li>
						<button
							type="button"
							class="flex w-full items-center justify-between gap-3 rounded-2xl bg-paper p-4 text-left ring-1 transition hover:ring-rule-2 {o.id === heldOrderId ? 'ring-2 ring-ink' : 'ring-rule'}"
							onclick={() => resume(o)}
						>
							<span class="min-w-0">
								<span class="block truncate font-bold">{heldTitle(o)}</span>
								{#if heldType(o)}<span class="block truncate text-sm font-bold text-ink-2">{heldType(o)}</span>{/if}
								<span class="block truncate text-sm text-slate">
									{timeOf(o.created_at)} · {t('sell.items_count', { count: formatNumber(heldCount(o), 3) })}{o.cashier ? ` · ${o.cashier}` : ''}
								</span>
							</span>
							<span class="shrink-0 font-extrabold tabular">{rupees(o.total_paise)}</span>
						</button>
					</li>
				{/each}
			</ul>
		{/if}
	</div>
</Sheet>
