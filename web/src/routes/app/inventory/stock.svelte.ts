// What several stock tabs share: the stock items and the suppliers. Loaded once, refreshed after a change.
// One instance lives on the Stock page, so nothing carries over to another business.
import { api } from '#lib/api/client.ts';
import { run, sayProblem, type StockItem, type Supplier } from './inventory.ts';

type Load = 'idle' | 'loading' | 'ready' | 'error';

export class StockData {
	items = $state<StockItem[]>([]);
	itemsState = $state<Load>('idle');
	itemsError = $state('');
	suppliers = $state<Supplier[]>([]);
	suppliersState = $state<Load>('idle');
	suppliersError = $state('');

	#items: Promise<void> | null = null;
	#suppliers: Promise<void> | null = null;

	/** Items still tracked, in group then name order. */
	active = $derived(this.items.filter((i) => i.is_active !== false));
	activeSuppliers = $derived(this.suppliers.filter((s) => s.is_active !== false));
	/** Group names in use, for the group field's suggestions. */
	groups = $derived([...new Set(this.items.map((i) => i.group ?? '').filter(Boolean))].sort((a, b) => a.localeCompare(b)));

	item(id: string | null | undefined): StockItem | undefined {
		return id ? this.items.find((i) => i.id === id) : undefined;
	}

	supplier(id: string | null | undefined): Supplier | undefined {
		return id ? this.suppliers.find((s) => s.id === id) : undefined;
	}

	/** Resolves once the items are in (or failed); a second caller waits for the same request. */
	loadItems(force = false): Promise<void> {
		if (this.#items) return this.#items;
		if (!force && this.itemsState === 'ready') return Promise.resolve();
		this.itemsState = 'loading';
		this.#items = run(api.GET('/api/inventory/items/')).then((res) => {
			this.#items = null;
			if (res.data) {
				this.items = res.data;
				this.itemsState = 'ready';
				this.itemsError = '';
			} else {
				this.itemsState = 'error';
				this.itemsError = sayProblem(res.problem);
			}
		});
		return this.#items;
	}

	loadSuppliers(force = false): Promise<void> {
		if (this.#suppliers) return this.#suppliers;
		if (!force && this.suppliersState === 'ready') return Promise.resolve();
		this.suppliersState = 'loading';
		this.#suppliers = run(api.GET('/api/inventory/suppliers/')).then((res) => {
			this.#suppliers = null;
			if (res.data) {
				this.suppliers = res.data;
				this.suppliersState = 'ready';
				this.suppliersError = '';
			} else {
				this.suppliersState = 'error';
				this.suppliersError = sayProblem(res.problem);
			}
		});
		return this.#suppliers;
	}

	/** Put a saved item in place (or add it). */
	putItem(item: StockItem): void {
		const i = this.items.findIndex((x) => x.id === item.id);
		if (i === -1) this.items = [...this.items, item];
		else this.items[i] = item;
	}

	putSupplier(supplier: Supplier): void {
		const i = this.suppliers.findIndex((x) => x.id === supplier.id);
		if (i === -1) this.suppliers = [...this.suppliers, supplier].sort((a, b) => a.name.localeCompare(b.name));
		else this.suppliers[i] = supplier;
	}
}
