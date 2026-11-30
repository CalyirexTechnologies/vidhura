// Upload bills: the owner drops in a pile of bills, the AI reads each one (POST /api/money/bills/read/), and each
// becomes a card to check. A supplier's stock invoice is saved as a stock purchase (and posted, so stock and costs
// follow); anything else is saved as an expense. Nothing is saved until the person taps Save on a card.
import { api } from '#lib/api/client.ts';
import type { FieldErrors } from '#lib/api/errors.ts';
import { newKey, sendOnce } from '#lib/api/idempotency.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import { app } from '#lib/state.svelte.ts';
import {
	fileForm,
	paiseInput,
	qtyInput,
	readNumber,
	readPaise,
	run,
	sayProblem,
	today,
	type CostChange,
	type Kind as StockKind,
	type PostResult,
	type Purchase,
	type Unit
} from '../inventory/inventory.ts';
import { StockData } from '../inventory/stock.svelte.ts';
import { MAINS, receiptForm, receiptPhoto, rupeeInput, toPaise, type Category, type Expense, type Main, type PaidBy } from '../money/money.ts';

export type BillKind = 'stock_purchase' | 'expense' | 'not_a_bill';
export type Status = 'queued' | 'reading' | 'ready' | 'saving' | 'saved' | 'failed';

/** One line the AI copied off a stock invoice. */
export type ReadLine = {
	stock_item: string | null;
	stock_item_name: string;
	printed_name: string;
	qty: number;
	amount_paise: number;
	gst_paise: number;
};

/** What POST /api/money/bills/read/ returns (money/bills.py). The schema types it as a plain object. */
export type BillRead = {
	kind: BillKind;
	vendor: string;
	vendor_gstin: string;
	bill_number: string;
	date: string | null;
	total_paise: number;
	gst_paise: number;
	summary: string;
	can_save?: boolean;
	unmatched?: number;
	detail?: string;
	purchase?: {
		supplier: string | null;
		supplier_name: string;
		invoice_number: string;
		invoice_date: string | null;
		lines: ReadLine[];
	};
	expense?: {
		vendor: string;
		vendor_gstin: string;
		bill_number: string;
		spent_on: string | null;
		amount_paise: number;
		gst_paise: number;
		main_category: Main;
		category: string | null;
		note: string;
	};
};

/** A line's choice is a stock item id, or one of these. */
export const NEW_ITEM = '__new__';
export const DROP = '__drop__';
export const TO_EXPENSE = '__expense__';
export const NEW_SUPPLIER = '__new__';

export type Line = {
	key: number;
	choice: string;
	printed: string;
	qty: string;
	amount: string;
	gst: string;
	newName: string;
	newUnit: Unit;
	newKind: StockKind;
	error: string;
};

export type Saved = {
	purchase: Purchase | null;
	expense: Expense | null;
	posted: boolean;
	postProblem: string;
	warnings: string[];
	costChanges: CostChange[];
};

const MAX_READ = 8_000_000;
const MAX_ATTACH = 5_000_000;
const CONCURRENCY = 2;

let billSeq = 0;
let lineSeq = 0;

export const isItem = (choice: string) => !!choice && !choice.startsWith('__');
const isStockLine = (l: Line) => isItem(l.choice) || l.choice === NEW_ITEM;
const paise = (text: string) => {
	const n = readPaise(text);
	return n === null || Number.isNaN(n) ? 0 : n;
};
const validDay = (iso: string | null | undefined) => (iso && /^\d{4}-\d{2}-\d{2}$/.test(iso) && iso <= today() ? iso : today());
const plain = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

/** "HOUSEKEEPING FLOOR CLEANER 5L" -> "Housekeeping floor cleaner 5l", a starting name for a new stock item. */
export function itemName(printed: string): string {
	const s = printed.trim().toLowerCase().slice(0, 80);
	return s.replace(/^\p{L}/u, (c) => c.toUpperCase());
}

/** Two printed names for the same shop: equal once case and punctuation are ignored, or one starts the other. */
export function sameName(a: string, b: string): boolean {
	const x = plain(a);
	const y = plain(b);
	if (!x || !y) return false;
	return x === y || (Math.min(x.length, y.length) >= 5 && (x.startsWith(y) || y.startsWith(x)));
}

function blankLine(): Line {
	return { key: ++lineSeq, choice: '', printed: '', qty: '', amount: '', gst: '', newName: '', newUnit: 'pc', newKind: 'ingredient', error: '' };
}

/** One uploaded file and everything about it: reading, the two drafts (stock purchase and expense), saving. */
export class Bill {
	readonly id = ++billSeq;
	readonly original: File;
	readonly name: string;
	readonly isPdf: boolean;
	readonly url: string;
	/** What is sent to the AI and attached when saved: photos are shrunk first. */
	upload: File;
	removed = false;
	startedAt = 0;

	status = $state<Status>('queued');
	error = $state('');
	errorKind = $state<'' | 'credits' | 'down' | 'other' | 'file'>('');
	read = $state<BillRead | null>(null);
	kind = $state<BillKind>('expense');
	open = $state(false);

	// the expense draft
	category = $state('');
	aiMain = $state<Main>('admin');
	spentOn = $state(today());
	amount = $state('');
	gst = $state('');
	vendor = $state('');
	vendorGstin = $state('');
	billNumber = $state('');
	paidBy = $state<PaidBy>('upi');
	note = $state('');

	// the stock purchase draft
	supplier = $state('');
	printedSupplier = $state('');
	newSupplierName = $state('');
	newSupplierGstin = $state('');
	invoiceNumber = $state('');
	invoiceDate = $state(today());
	purchaseNote = $state('');
	lines = $state<Line[]>([]);
	postNow = $state(true);
	lineCategory = $state('');

	// checking and saving
	fields = $state<FieldErrors>({});
	problem = $state('');
	/** Already entered: the same supplier's invoice number is in Purchases (`server` when the save was refused). */
	duplicate = $state<{ date: string; number: string; supplier: string; server?: boolean } | null>(null);
	expenseDup = $state<{ date: string; amount: number; number: string } | null>(null);
	/** Steps already done, so trying again never makes anything twice. */
	made = { supplier: '', items: {} as Record<number, string>, purchase: null as Purchase | null, expense: null as Expense | null, postKey: '' };
	saved = $state<Saved | null>(null);

	constructor(file: File) {
		this.original = file;
		this.upload = file;
		this.name = file.name || 'bill';
		this.isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name);
		this.url = URL.createObjectURL(file);
	}

	get isImage(): boolean {
		return !this.isPdf && this.original.type.startsWith('image/');
	}

	/** Total on the bill as read, else what the person has typed. */
	get total(): number {
		if (this.saved) return (this.saved.purchase?.total_paise ?? 0) + (this.saved.expense?.amount_paise ?? 0);
		if (this.kind === 'expense') return toPaise(this.amount);
		if (this.kind === 'stock_purchase') return this.lines.filter((l) => l.choice !== DROP).reduce((s, l) => s + paise(l.amount) + paise(l.gst), 0);
		return this.read?.total_paise ?? 0;
	}

	get gstTotal(): number {
		if (this.kind === 'expense') return toPaise(this.gst);
		if (this.kind === 'stock_purchase') return this.lines.filter((l) => l.choice !== DROP).reduce((s, l) => s + paise(l.gst), 0);
		return this.read?.gst_paise ?? 0;
	}

	get date(): string {
		return this.kind === 'stock_purchase' ? this.invoiceDate : this.kind === 'expense' ? this.spentOn : (this.read?.date ?? '');
	}

	get title(): string {
		return (this.kind === 'stock_purchase' && this.printedSupplier) || this.vendor || this.read?.vendor || '';
	}

	get toMatch(): number {
		return this.lines.filter((l) => !l.choice).length;
	}
}

/** Everything the Upload bills screen shares: the cards, the reading queue, stock and categories, saving. */
export class BillDesk {
	bills = $state<Bill[]>([]);
	location = $state('');
	categories = $state<Category[]>([]);
	categoriesError = $state('');
	creditsOut = $state(false);
	/** Bumped when something is saved here, so the "already entered" checks look again. */
	version = $state(0);
	readonly stock = new StockData();

	#active = 0;
	#purchases = new Map<string, Promise<Purchase[]>>();
	#expenses = new Map<string, Promise<Expense[]>>();

	get canStock(): boolean {
		return app.can('inventory.stock.manage');
	}
	get canExpense(): boolean {
		return app.can('money.expenses.manage');
	}
	get canApprove(): boolean {
		return app.can('money.expenses.approve');
	}
	get canCredits(): boolean {
		return app.can('business.credits.view');
	}

	activeCategories = $derived(this.categories.filter((c) => c.is_active !== false));

	/** Bills still on the screen (not removed), and what the summary bar says about them. */
	summary = $derived.by(() => {
		let saved = 0;
		let filed = 0;
		let reading = 0;
		let look = 0;
		let check = 0;
		let failed = 0;
		let unsaved = 0;
		let toStock = 0;
		let toExpenses = 0;
		for (const b of this.bills) {
			if (b.status === 'saved') {
				saved++;
				filed += b.total;
				if (b.saved?.purchase) toStock++;
				if (b.saved?.expense) toExpenses++;
				continue;
			}
			if (b.errorKind !== 'file' && (b.kind !== 'not_a_bill' || b.status !== 'ready')) unsaved++;
			if (b.status === 'queued' || b.status === 'reading') reading++;
			else if (b.status === 'failed') {
				failed++;
				look++;
			} else if (this.needsLook(b)) look++;
			else check++;
		}
		return { count: this.bills.length, saved, filed, reading, look, check, failed, unsaved, toStock, toExpenses };
	});

	/** A card that can't simply be checked and saved: not a bill, already entered, lines to match, no permission. */
	needsLook(b: Bill): boolean {
		if (b.kind === 'not_a_bill') return true;
		if (b.kind === 'stock_purchase') return !this.canStock || !!b.duplicate || b.toMatch > 0;
		return !this.canExpense || !b.category || !!b.expenseDup;
	}

	// ---- loading --------------------------------------------------------------------------------------------------------

	start(): void {
		if (this.canStock) {
			this.stock.loadItems();
			this.stock.loadSuppliers();
		}
		if (this.canExpense) this.loadCategories();
	}

	async loadCategories(): Promise<void> {
		const res = await run(api.GET('/api/money/categories/'));
		if (!res.data) {
			this.categoriesError = sayProblem(res.problem);
			return;
		}
		this.categories = res.data;
		this.categoriesError = '';
		for (const b of this.bills) {
			if (!b.category && b.read) b.category = this.defaultCategory(b.aiMain);
			if (!b.lineCategory && b.read) b.lineCategory = this.defaultCategory('supplies');
		}
	}

	/** The first category in a group (or any category when the group has none). */
	defaultCategory(main: Main): string {
		const list = this.activeCategories;
		return (list.find((c) => c.main === main) ?? list[0])?.id ?? '';
	}

	mainOf(b: Bill): Main {
		return (this.categories.find((c) => c.id === b.category)?.main as Main | undefined) ?? b.aiMain;
	}

	// ---- adding, reading, removing ------------------------------------------------------------------------------------------

	add(files: Iterable<File>): void {
		for (const file of files) {
			const b = new Bill(file);
			const ok = b.isPdf || file.type.startsWith('image/');
			if (!ok) this.#fail(b, 'file', t('bills.file.type'));
			else if (b.isPdf && file.size > MAX_READ) this.#fail(b, 'file', t('bills.file.big'));
			else if (this.creditsOut) this.#fail(b, 'credits', t('bills.err.credits'));
			this.bills.push(b);
		}
		this.pump();
	}

	remove(b: Bill): void {
		b.removed = true;
		URL.revokeObjectURL(b.url);
		this.bills = this.bills.filter((x) => x !== b);
		this.pump();
	}

	retry(b: Bill): void {
		if (b.errorKind === 'credits') this.creditsOut = false;
		b.status = 'queued';
		b.error = '';
		b.errorKind = '';
		this.pump();
	}

	retryFailed(): void {
		this.creditsOut = false;
		for (const b of this.bills) if (b.status === 'failed' && b.errorKind !== 'file') this.retry(b);
	}

	dispose(): void {
		for (const b of this.bills) {
			b.removed = true;
			URL.revokeObjectURL(b.url);
		}
	}

	/** Read up to two bills at a time; each takes 5 to 15 seconds. */
	pump(): void {
		while (this.#active < CONCURRENCY) {
			const next = this.bills.find((b) => b.status === 'queued');
			if (!next) return;
			this.#active++;
			next.status = 'reading';
			this.#read(next).finally(() => {
				this.#active--;
				this.pump();
			});
		}
	}

	#fail(b: Bill, kind: Bill['errorKind'], message: string): void {
		b.status = 'failed';
		b.errorKind = kind;
		b.error = message;
	}

	async #read(b: Bill): Promise<void> {
		b.error = '';
		b.errorKind = '';
		b.startedAt = Date.now();
		if (b.isImage) b.upload = await receiptPhoto(b.original);
		const file = b.upload;
		if (file.size > MAX_READ) {
			this.#fail(b, 'file', t('bills.file.big'));
			return;
		}
		const res = await run(api.POST('/api/money/bills/read/', { body: { file: '' }, bodySerializer: () => fileForm(file) }));
		if (b.removed) return;
		if (res.data) {
			this.fill(b, res.data as unknown as BillRead);
			b.status = 'ready';
			return;
		}
		if (res.status === 402) {
			this.creditsOut = true;
			this.#fail(b, 'credits', t('bills.err.credits'));
			// the rest can't be read either until credits are topped up
			for (const o of this.bills) if (o.status === 'queued') this.#fail(o, 'credits', t('bills.err.credits'));
		} else if (res.status === 503) this.#fail(b, 'down', t('bills.err.down'));
		else this.#fail(b, 'other', sayProblem(res.problem));
	}

	/** Both drafts are filled from what was read, so switching a card's kind keeps the numbers. */
	fill(b: Bill, r: BillRead): void {
		b.read = r;
		const e = r.expense;
		const p = r.purchase;

		b.vendor = (e?.vendor ?? r.vendor ?? '').slice(0, 120);
		b.vendorGstin = (e?.vendor_gstin ?? r.vendor_gstin ?? '').slice(0, 15);
		b.billNumber = (e?.bill_number ?? r.bill_number ?? '').slice(0, 40);
		b.spentOn = validDay(e?.spent_on ?? r.date);
		b.amount = rupeeInput(e?.amount_paise ?? r.total_paise);
		b.gst = rupeeInput(e?.gst_paise ?? r.gst_paise);
		b.aiMain = e?.main_category && MAINS.includes(e.main_category) ? e.main_category : r.kind === 'stock_purchase' ? 'supplies' : 'admin';
		b.category = (e?.category && this.activeCategories.some((c) => c.id === e.category) ? e.category : '') || this.defaultCategory(b.aiMain);
		b.note = (e?.note ?? r.summary ?? '').slice(0, 300);

		b.printedSupplier = p?.supplier_name || r.vendor || '';
		b.supplier = p?.supplier ?? this.matchSupplier(b.printedSupplier);
		b.newSupplierName = (b.printedSupplier || '').slice(0, 120);
		b.newSupplierGstin = (r.vendor_gstin ?? '').slice(0, 15);
		b.invoiceNumber = (p?.invoice_number ?? r.bill_number ?? '').slice(0, 40);
		b.invoiceDate = validDay(p?.invoice_date ?? r.date);
		b.lines = p?.lines.length ? p.lines.map((l) => this.#line(l)) : [this.#wholeBillLine(r)];
		b.lineCategory = this.defaultCategory('supplies');

		if (r.kind === 'not_a_bill') b.kind = 'not_a_bill';
		else if (r.kind === 'stock_purchase') b.kind = this.canStock || !this.canExpense ? 'stock_purchase' : 'expense';
		else b.kind = 'expense';
	}

	#line(l: ReadLine): Line {
		const known = l.stock_item && (this.stock.itemsState !== 'ready' || this.stock.item(l.stock_item)) ? l.stock_item : '';
		return {
			...blankLine(),
			choice: known,
			printed: l.printed_name || l.stock_item_name || '',
			qty: l.qty ? qtyInput(l.qty) : '',
			amount: paiseInput(l.amount_paise ?? 0),
			gst: l.gst_paise ? paiseInput(l.gst_paise) : '',
			newName: itemName(l.printed_name || ''),
			newUnit: 'pc'
		};
	}

	/** An expense switched to a stock purchase starts as one line for the whole bill. */
	#wholeBillLine(r: BillRead): Line {
		const gst = r.gst_paise ?? 0;
		const before = Math.max(0, (r.total_paise ?? 0) - gst);
		const printed = (r.summary || r.vendor || '').slice(0, 120);
		return { ...blankLine(), printed, qty: '1', amount: before ? paiseInput(before) : '', gst: gst ? paiseInput(gst) : '', newName: itemName(printed) };
	}

	matchSupplier(name: string): string {
		if (!name) return '';
		return this.stock.activeSuppliers.find((s) => sameName(s.name, name))?.id ?? '';
	}

	/** The person says the AI guessed wrong (or files a "not a bill" anyway). */
	switchKind(b: Bill, kind: BillKind): void {
		b.fields = {};
		b.problem = '';
		if (kind === 'stock_purchase') {
			if (!b.supplier) b.supplier = this.matchSupplier(b.printedSupplier || b.vendor);
			if (!b.printedSupplier) b.printedSupplier = b.vendor;
			if (!b.newSupplierName) b.newSupplierName = b.vendor;
			if (!b.lines.length) b.lines = [this.#wholeBillLine(b.read ?? this.#emptyRead())];
		} else if (kind === 'expense') {
			if (!toPaise(b.amount) && b.kind === 'stock_purchase') {
				b.amount = rupeeInput(b.total);
				b.gst = rupeeInput(b.gstTotal);
			}
			if (b.kind === 'stock_purchase') {
				if (!b.vendor) b.vendor = b.printedSupplier;
				if (!b.billNumber) b.billNumber = b.invoiceNumber;
				b.spentOn = validDay(b.invoiceDate);
				// a stock bill filed as an expense most likely belongs with supplies
				if (b.read?.kind === 'stock_purchase') b.category = this.defaultCategory('supplies');
			}
			if (!b.category) b.category = this.defaultCategory(b.aiMain);
		}
		b.kind = kind;
	}

	#emptyRead(): BillRead {
		return { kind: 'expense', vendor: '', vendor_gstin: '', bill_number: '', date: null, total_paise: 0, gst_paise: 0, summary: '' };
	}

	addLine(b: Bill): void {
		b.lines.push(blankLine());
	}

	// ---- already entered? -----------------------------------------------------------------------------------------------------

	#purchasesFor(supplier: string): Promise<Purchase[]> {
		let list = this.#purchases.get(supplier);
		if (!list) {
			list = run(api.GET('/api/inventory/purchases/', { params: { query: { supplier } } })).then((r) => r.data ?? []);
			this.#purchases.set(supplier, list);
		}
		return list;
	}

	#expensesFor(month: string): Promise<Expense[]> {
		let list = this.#expenses.get(month);
		if (!list) {
			list = run(api.GET('/api/money/expenses/', { params: { query: { month } } })).then((r) => r.data ?? []);
			this.#expenses.set(month, list);
		}
		return list;
	}

	/** Same supplier and invoice number as a purchase already entered (the server refuses those). */
	async checkPurchase(b: Bill): Promise<void> {
		const supplier = b.supplier;
		const number = b.invoiceNumber.trim();
		if (b.kind !== 'stock_purchase' || !isItem(supplier) || !number || !app.can('inventory.stock.view')) {
			b.duplicate = null;
			return;
		}
		const list = await this.#purchasesFor(supplier);
		if (b.supplier !== supplier || b.invoiceNumber.trim() !== number) return;
		const hit = list.find((p) => p.status !== 'reversed' && (p.invoice_number ?? '').trim() === number && p.id !== b.made.purchase?.id);
		const refused = b.duplicate?.server && b.duplicate.number === number && b.duplicate.supplier === supplier;
		b.duplicate = hit ? { date: hit.invoice_date, number, supplier } : refused ? b.duplicate : null;
	}

	/** Same bill number (and vendor) as an expense already in that month: a gentle warning, not a block. */
	async checkExpense(b: Bill): Promise<void> {
		const number = b.billNumber.trim().toLowerCase();
		const month = b.spentOn.slice(0, 7);
		if (b.kind !== 'expense' || !number || month.length !== 7 || !app.can('money.expenses.view')) {
			b.expenseDup = null;
			return;
		}
		const list = await this.#expensesFor(month);
		if (b.billNumber.trim().toLowerCase() !== number || b.spentOn.slice(0, 7) !== month) return;
		const hit = list.find(
			(e) =>
				e.status !== 'void' &&
				e.status !== 'rejected' &&
				e.id !== b.made.expense?.id &&
				(e.bill_number ?? '').trim().toLowerCase() === number &&
				(!e.vendor || !b.vendor || sameName(e.vendor, b.vendor))
		);
		b.expenseDup = hit ? { date: hit.spent_on, amount: hit.amount_paise, number: b.billNumber.trim() } : null;
	}

	#notePurchase(p: Purchase): void {
		const prev = p.supplier ? this.#purchases.get(p.supplier) : undefined;
		if (p.supplier && prev) this.#purchases.set(p.supplier, prev.then((list) => [...list.filter((x) => x.id !== p.id), p]));
		this.version++;
	}

	#noteExpense(e: Expense): void {
		const month = e.spent_on.slice(0, 7);
		const prev = this.#expenses.get(month);
		if (prev) this.#expenses.set(month, prev.then((list) => [...list.filter((x) => x.id !== e.id), e]));
		this.version++;
	}

	// ---- checking -----------------------------------------------------------------------------------------------------------

	/** Checks a stock purchase card; shows what's wrong and returns false when it can't be saved yet. */
	#checkPurchaseForm(b: Bill): boolean {
		const fields: FieldErrors = {};
		if (!b.invoiceDate) fields.invoice_date = t('bills.err.date');
		if (b.supplier === NEW_SUPPLIER && !b.newSupplierName.trim()) fields.supplier_name = t('bills.err.supplier_name');
		let bad = false;
		for (const l of b.lines) {
			l.error = '';
			if (l.choice === DROP) continue;
			const q = readNumber(l.qty);
			const amount = readPaise(l.amount);
			const gst = readPaise(l.gst);
			if (!l.choice) l.error = t('bills.err.pick_item');
			else if (l.choice === NEW_ITEM && !l.newName.trim()) l.error = t('bills.err.new_name');
			else if (l.choice !== TO_EXPENSE && (q === null || Number.isNaN(q) || q <= 0)) l.error = t('bills.err.qty');
			else if (amount === null || Number.isNaN(amount) || amount < 0) l.error = t('bills.err.amount');
			else if (gst !== null && (Number.isNaN(gst) || gst < 0)) l.error = t('bills.err.gst_bad');
			if (l.error) bad = true;
		}
		const stockLines = b.lines.filter(isStockLine);
		if (!stockLines.length) fields.lines = t('bills.err.no_lines');
		const ids = stockLines.map((l) => l.choice).filter(isItem);
		if (new Set(ids).size !== ids.length) fields.lines = t('bills.err.twice');
		if (b.lines.some((l) => l.choice === TO_EXPENSE) && !b.lineCategory) fields.line_category = t('bills.err.expense_cat');
		b.fields = fields;
		if (bad || Object.keys(fields).length) {
			b.problem = fields.lines && !bad && Object.keys(fields).length === 1 ? '' : t('bills.err.check');
			return false;
		}
		return true;
	}

	#checkExpenseForm(b: Bill): boolean {
		const fields: FieldErrors = {};
		const amount = toPaise(b.amount);
		const gst = toPaise(b.gst);
		if (!amount) fields.amount_paise = t('bills.err.amount_total');
		if (gst > amount) fields.gst_paise = t('bills.err.gst_more');
		if (!b.category) fields.category = t('bills.err.category');
		if (!b.spentOn) fields.spent_on = t('bills.err.date');
		b.fields = fields;
		b.problem = Object.keys(fields).length ? t('bills.err.check') : '';
		return !Object.keys(fields).length;
	}

	// ---- saving -------------------------------------------------------------------------------------------------------------

	/** Attach the bill file to what was saved. Returns a warning to show, or ''. */
	async #attach(b: Bill, to: { purchase?: string; expense?: string }): Promise<string> {
		if (b.upload.size > MAX_ATTACH) return t('bills.saved.too_big');
		if (to.purchase) {
			const id = to.purchase;
			const res = await run(api.POST('/api/inventory/purchases/{id}/attach/', { params: { path: { id } }, body: { file: '' }, bodySerializer: () => fileForm(b.upload) }));
			if (res.data) b.made.purchase = res.data;
			return res.data ? '' : t('bills.saved.attach_failed', { reason: sayProblem(res.problem) });
		}
		if (to.expense) {
			const id = to.expense;
			const res = await run(api.POST('/api/money/expenses/{id}/receipt/', { params: { path: { id } }, body: receiptForm(b.upload) }));
			if (res.data) b.made.expense = res.data;
			return res.data ? '' : t('bills.saved.attach_failed', { reason: sayProblem(res.problem) });
		}
		return '';
	}

	/** Save a stock purchase card: new supplier and items first, then the purchase, the file, posting, and any lines filed as an expense. */
	async savePurchase(b: Bill): Promise<void> {
		b.problem = '';
		if (b.duplicate || !this.#checkPurchaseForm(b)) return;
		b.status = 'saving';
		const warnings: string[] = [];

		// 1. a supplier read off the bill that isn't in the list yet
		if (b.supplier === NEW_SUPPLIER) {
			if (!b.made.supplier) {
				const body = { name: b.newSupplierName.trim(), gstin: b.newSupplierGstin.trim().toUpperCase() };
				const res = await run(api.POST('/api/inventory/suppliers/', { body }));
				if (!res.data) return this.#stop(b, { supplier_name: res.problem.fields.name ?? '', supplier_gstin: res.problem.fields.gstin ?? '' }, sayProblem(res.problem));
				b.made.supplier = res.data.id;
				this.stock.putSupplier(res.data);
				// other bills from the same supplier pick it up too
				for (const o of this.bills) {
					if (o !== b && o.status !== 'saved' && (!o.supplier || o.supplier === NEW_SUPPLIER) && sameName(o.printedSupplier, b.printedSupplier || body.name)) o.supplier = res.data.id;
				}
			}
			b.supplier = b.made.supplier;
		}

		// 2. new stock items for lines that didn't match
		for (const l of b.lines) {
			if (l.choice !== NEW_ITEM) continue;
			if (!b.made.items[l.key]) {
				const res = await run(api.POST('/api/inventory/items/', { body: { name: l.newName.trim(), unit: l.newUnit, kind: l.newKind } }));
				if (!res.data) {
					l.error = sayProblem(res.problem);
					return this.#stop(b, {}, t('bills.err.check'));
				}
				b.made.items[l.key] = res.data.id;
				this.stock.putItem(res.data);
				for (const o of this.bills) {
					if (o === b || o.status === 'saved') continue;
					for (const ol of o.lines) if (!ol.choice && sameName(ol.printed, l.printed)) ol.choice = res.data.id;
				}
			}
			l.choice = b.made.items[l.key];
		}

		// 3. the purchase itself, then the bill file
		if (!b.made.purchase) {
			const body = {
				location: this.location,
				supplier: isItem(b.supplier) ? b.supplier : null,
				invoice_number: b.invoiceNumber.trim(),
				invoice_date: b.invoiceDate,
				note: b.purchaseNote.trim(),
				lines: b.lines.filter(isStockLine).map((l) => ({
					stock_item: l.choice,
					qty: readNumber(l.qty) ?? 0,
					amount_paise: paise(l.amount),
					gst_paise: paise(l.gst)
				}))
			};
			const res = await run(api.POST('/api/inventory/purchases/', { body }));
			if (!res.data) {
				if (res.problem.fields.invoice_number) {
					if (body.supplier) this.#purchases.delete(body.supplier);
					b.duplicate = { date: '', number: body.invoice_number, supplier: body.supplier ?? '', server: true };
					return this.#stop(b, {}, '');
				}
				return this.#stop(b, res.problem.fields, res.problem.message || sayProblem(res.problem));
			}
			b.made.purchase = res.data;
			this.#notePurchase(res.data);
			const warn = await this.#attach(b, { purchase: res.data.id });
			if (warn) warnings.push(warn);
		}

		// 4. add it to stock now (once, even if the tap is repeated)
		let posted = b.made.purchase.status === 'posted';
		let postProblem = '';
		let costChanges: CostChange[] = [];
		if (b.postNow && !posted) {
			const id = b.made.purchase.id;
			b.made.postKey ||= newKey();
			const res = await run(sendOnce(b.made.postKey, (headers) => api.POST('/api/inventory/purchases/{id}/post/', { params: { path: { id } }, headers })));
			if (res.data) {
				const result = res.data as unknown as PostResult;
				b.made.purchase = result.purchase;
				posted = true;
				costChanges = result.cost_changes ?? [];
				this.#notePurchase(result.purchase);
				this.stock.loadItems(true);
			} else postProblem = sayProblem(res.problem);
		}

		// 5. lines the person moved to expenses become one expense with the same bill attached
		const toExpense = b.lines.filter((l) => l.choice === TO_EXPENSE);
		if (toExpense.length && !b.made.expense) {
			const gst = toExpense.reduce((s, l) => s + paise(l.gst), 0);
			const body = {
				location: this.location,
				category: b.lineCategory,
				kind: 'bill' as const,
				spent_on: validDay(b.invoiceDate),
				amount_paise: toExpense.reduce((s, l) => s + paise(l.amount), 0) + gst,
				gst_paise: gst,
				vendor: (b.printedSupplier || this.stock.supplier(b.supplier)?.name || '').slice(0, 120),
				vendor_gstin: b.newSupplierGstin.trim().toUpperCase().slice(0, 15),
				bill_number: b.invoiceNumber.trim().slice(0, 40),
				paid_by: b.paidBy,
				note: toExpense.map((l) => l.printed).filter(Boolean).join(', ').slice(0, 300)
			};
			const res = await run(api.POST('/api/money/expenses/', { body }));
			if (!res.data) {
				b.status = 'ready';
				b.problem = t('bills.err.partial', { reason: sayProblem(res.problem) });
				return;
			}
			b.made.expense = res.data;
			this.#noteExpense(res.data);
			const warn = await this.#attach(b, { expense: res.data.id });
			if (warn && !warnings.includes(warn)) warnings.push(warn);
		}

		this.#done(b, { purchase: b.made.purchase, expense: b.made.expense, posted, postProblem, warnings, costChanges });
	}

	/** A purchase saved as a draft because posting failed: try adding it to stock again. */
	async postAgain(b: Bill): Promise<void> {
		if (!b.saved?.purchase || b.saved.posted) return;
		b.status = 'saving';
		const id = b.saved.purchase.id;
		b.made.postKey ||= newKey();
		const res = await run(sendOnce(b.made.postKey, (headers) => api.POST('/api/inventory/purchases/{id}/post/', { params: { path: { id } }, headers })));
		b.status = 'saved';
		if (!res.data) {
			b.saved = { ...b.saved, postProblem: sayProblem(res.problem) };
			return;
		}
		const result = res.data as unknown as PostResult;
		b.made.purchase = result.purchase;
		this.#notePurchase(result.purchase);
		this.stock.loadItems(true);
		b.saved = { ...b.saved, purchase: result.purchase, posted: true, postProblem: '', costChanges: result.cost_changes ?? [] };
	}

	async saveExpense(b: Bill): Promise<void> {
		b.problem = '';
		if (!this.#checkExpenseForm(b)) return;
		b.status = 'saving';
		if (!b.made.expense) {
			const body = {
				location: this.location,
				category: b.category,
				kind: 'bill' as const,
				spent_on: b.spentOn,
				amount_paise: toPaise(b.amount),
				gst_paise: toPaise(b.gst),
				vendor: b.vendor.trim(),
				vendor_gstin: b.vendorGstin.trim().toUpperCase(),
				bill_number: b.billNumber.trim(),
				paid_by: b.paidBy,
				note: b.note.trim()
			};
			const res = await run(api.POST('/api/money/expenses/', { body }));
			if (!res.data) return this.#stop(b, res.problem.fields, res.problem.message || sayProblem(res.problem));
			b.made.expense = res.data;
			this.#noteExpense(res.data);
		}
		const warn = await this.#attach(b, { expense: b.made.expense.id });
		this.#done(b, { purchase: null, expense: b.made.expense, posted: false, postProblem: '', warnings: warn ? [warn] : [], costChanges: [] });
	}

	#stop(b: Bill, fields: FieldErrors, message: string): void {
		b.status = 'ready';
		b.fields = Object.fromEntries(Object.entries(fields).filter(([, v]) => v));
		b.problem = message;
	}

	#done(b: Bill, saved: Saved): void {
		b.saved = saved;
		b.status = 'saved';
		b.open = false;
		b.fields = {};
		b.problem = '';
		b.duplicate = null;
		b.expenseDup = null;
	}
}
