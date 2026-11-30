<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { dateLabel, fileForm, run, sayProblem, type InvoiceRead, type Purchase } from './inventory.ts';
	import LoadFailed from './LoadFailed.svelte';
	import PurchaseEditor from './PurchaseEditor.svelte';
	import type { StockData } from './stock.svelte.ts';

	// Goods received. Drafts first (they still need checking), then the rest, newest first.
	// "Read invoice with AI" fills a new draft from a photo of the supplier's bill; nothing is saved until Save.
	let { location, data, focus = $bindable(null) }: { location: string; data: StockData; focus?: Purchase | null } = $props();

	type Filter = 'all' | 'draft' | 'posted' | 'reversed';
	type Editing = { purchase: Purchase | null; read: InvoiceRead | null; photo: File | null; key: number };
	const FILTERS: Filter[] = ['all', 'draft', 'posted', 'reversed'];
	const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
	const tone: Record<string, string> = {
		draft: 'bg-warning-100 text-warning',
		posted: 'bg-success-100 text-success',
		reversed: 'bg-surface text-slate'
	};

	const canManage = $derived(app.can('inventory.stock.manage'));
	const canCredits = $derived(app.can('business.credits.view'));

	let list = $state<Purchase[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let filter = $state<Filter>('all');
	let editing = $state<Editing | null>(null);
	let editKey = 0;
	let reading = $state(false);
	let aiProblem = $state<{ kind: 'credits' | 'down' | 'other'; message: string } | null>(null);
	let fileInput = $state<HTMLInputElement>();

	async function load() {
		const res = await run(api.GET('/api/inventory/purchases/'));
		if (res.data) {
			list = res.data;
			status = 'ready';
		} else {
			problem = sayProblem(res.problem);
			status = 'error';
		}
	}

	onMount(() => {
		load();
		data.loadItems();
		data.loadSuppliers();
	});

	// A received order arrives here as a draft to check and post.
	$effect(() => {
		if (!focus) return;
		const p = focus;
		focus = null;
		open(p);
	});

	const here = $derived(
		list
			.filter((p) => p.location === location)
			.sort(
				(a, b) =>
					Number(b.status === 'draft') - Number(a.status === 'draft') ||
					b.invoice_date.localeCompare(a.invoice_date) ||
					b.created_at.localeCompare(a.created_at)
			)
	);
	const shown = $derived(filter === 'all' ? here : here.filter((p) => p.status === filter));
	const drafts = $derived(here.filter((p) => p.status === 'draft').length);

	async function open(purchase: Purchase | null, read: InvoiceRead | null = null, photo: File | null = null) {
		aiProblem = null;
		editing = { purchase, read, photo, key: ++editKey };
		await tick();
		window.scrollTo({ top: 0, behavior: 'smooth' });
	}

	function close() {
		editing = null;
		load();
	}

	async function readInvoice(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		aiProblem = null;
		if (!IMAGE_TYPES.includes(file.type)) {
			aiProblem = { kind: 'other', message: t('inv.ai_read.type') };
			return;
		}
		if (file.size > 5_000_000) {
			aiProblem = { kind: 'other', message: t('inv.pur.photo_big') };
			return;
		}
		reading = true;
		const res = await run(
			api.POST('/api/inventory/purchases/read-invoice/', { body: { file: '' }, bodySerializer: () => fileForm(file) })
		);
		reading = false;
		if (res.data) {
			open(null, res.data as unknown as InvoiceRead, file);
			return;
		}
		if (res.status === 402) aiProblem = { kind: 'credits', message: t('inv.ai_read.credits') };
		else if (res.status === 503) aiProblem = { kind: 'down', message: t('inv.ai_read.down') };
		else aiProblem = { kind: 'other', message: sayProblem(res.problem) };
	}
</script>

{#if editing}
	{#key editing.key}
		<PurchaseEditor purchase={editing.purchase} read={editing.read} photo={editing.photo} {location} {data} onclose={close} />
	{/key}
{:else}
	{#if canManage}
		<div class="mb-5 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
			<input bind:this={fileInput} type="file" accept="image/*" capture="environment" class="sr-only" tabindex="-1" aria-hidden="true" onchange={readInvoice} />
			<button
				type="button"
				class="inline-flex min-h-12 items-center justify-center gap-2 rounded-lg bg-accent px-4 text-sm font-bold text-paper transition hover:bg-accent-500 disabled:opacity-60"
				disabled={reading}
				onclick={() => fileInput?.click()}
			>
				{#if reading}
					<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
				{:else}
					<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"
						><path d="M7.4 3.5a1 1 0 0 0-.86.5l-.7 1.2H4A2 2 0 0 0 2 7.2v7.3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.2a2 2 0 0 0-2-2h-1.84l-.7-1.2a1 1 0 0 0-.86-.5H7.4ZM10 14a3.2 3.2 0 1 1 0-6.4 3.2 3.2 0 0 1 0 6.4Z" /></svg
					>
				{/if}
				{reading ? t('inv.ai_read.reading') : t('inv.ai_read.button')}
			</button>
			<Button variant="secondary" class="min-h-12" onclick={() => open(null)}>{t('inv.pur.add')}</Button>
			<!-- many bills at once (photos or PDFs): Vidhura reads each and files it as a purchase or an expense -->
			<Button variant="secondary" class="min-h-12" href="/app/bills?back={encodeURIComponent('/app/inventory?tab=purchases')}">
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M9.25 13.25a.75.75 0 0 0 1.5 0V5.66l2.47 2.47a.75.75 0 1 0 1.06-1.06l-3.75-3.75a.75.75 0 0 0-1.06 0L5.72 7.07a.75.75 0 0 0 1.06 1.06l2.47-2.47v7.59Z" /><path d="M3.5 12.75a.75.75 0 0 0-1.5 0v2.5A2.75 2.75 0 0 0 4.75 18h10.5A2.75 2.75 0 0 0 18 15.25v-2.5a.75.75 0 0 0-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5Z" /></svg>
				{t('bills.upload')}
			</Button>
			<p class="text-sm text-slate sm:basis-full">{t('inv.ai_read.hint')}</p>
		</div>
		{#if reading}<p class="sr-only" role="status">{t('inv.ai_read.reading')}</p>{/if}
		{#if aiProblem}
			<div class="mb-5 flex flex-col gap-2">
				<Notice kind={aiProblem.kind === 'other' ? 'danger' : 'warning'}>{aiProblem.message}</Notice>
				<div class="flex flex-wrap gap-2">
					{#if aiProblem.kind === 'credits' && canCredits}<Button variant="secondary" href="/app/settings/credits">{t('inv.ai_read.top_up')}</Button>{/if}
					<Button variant="ghost" onclick={() => open(null)}>{t('inv.ai_read.by_hand')}</Button>
				</div>
			</div>
		{/if}
	{/if}

	{#if status === 'loading' && !list.length}
		<ul class="flex flex-col gap-2" aria-hidden="true">
			{#each [0, 1, 2] as i (i)}<li class="h-20 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></li>{/each}
		</ul>
		<p class="sr-only" role="status">{t('common.loading')}</p>
	{:else if status === 'error' && !list.length}
		<LoadFailed message={problem} onretry={() => ((status = 'loading'), load())} />
	{:else if !here.length}
		<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
			<p class="text-slate">{t('inv.pur.empty')}</p>
			{#if canManage}<Button onclick={() => open(null)}>{t('inv.pur.add')}</Button>{/if}
		</div>
	{:else}
		{#if drafts}<p class="mb-3 text-sm font-semibold text-warning">{drafts === 1 ? t('inv.pur.drafts_one') : t('inv.pur.drafts', { n: formatNumber(drafts) })}</p>{/if}
		<div class="mb-4 flex flex-wrap gap-2" role="group" aria-label={t('inv.pur.filter')}>
			{#each FILTERS as f (f)}
				<button
					type="button"
					aria-pressed={filter === f}
					onclick={() => (filter = f)}
					class="min-h-11 rounded-full px-4 py-1.5 text-sm font-bold ring-1 transition {filter === f ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
				>{t(`inv.pur.filter_${f}`)}</button>
			{/each}
		</div>
		{#if !shown.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('inv.pur.filter_empty')}</p>
		{:else}
			<ul class="grid grid-cols-1 gap-2 lg:grid-cols-2">
				{#each shown as p (p.id)}
					<li>
						<button
							type="button"
							class="flex w-full items-center justify-between gap-3 rounded-2xl bg-paper p-4 text-left ring-1 transition hover:ring-rule-2 {p.status === 'draft' ? 'ring-warning/50' : 'ring-rule'}"
							onclick={() => open(p)}
						>
							<span class="min-w-0">
								<span class="block truncate font-bold">{p.supplier_name || t('inv.pur.no_supplier')}</span>
								<span class="block truncate text-sm text-slate">
									{[dateLabel(p.invoice_date), p.invoice_number, p.lines.length === 1 ? t('inv.pur.lines_one') : t('inv.pur.lines_n', { n: formatNumber(p.lines.length) })]
										.filter(Boolean)
										.join(' · ')}
								</span>
							</span>
							<span class="flex shrink-0 flex-col items-end gap-1">
								<span class="font-extrabold tabular {p.status === 'reversed' ? 'text-slate line-through' : ''}">{rupees(p.total_paise)}</span>
								<span class="rounded-full px-2 py-0.5 text-xs font-bold {tone[p.status] ?? tone.draft}">{t(`inv.pur.status.${p.status}`)}</span>
							</span>
						</button>
					</li>
				{/each}
			</ul>
		{/if}
	{/if}
{/if}
