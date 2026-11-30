<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	// Bring a whole menu or price list in at once (catalog/importer.py): a spreadsheet, or a photo or text the AI reads.
	// Nothing is saved until the person has seen the preview; rows with problems are skipped, never half-saved.
	let { onimported }: { onimported: (message: string) => void } = $props();

	type Step = 'choose' | 'csv' | 'photo' | 'text' | 'preview' | 'done';
	/** A row as the server takes it: name, category, price (rupees), size, ... The AI's rows are edited in place. */
	type Raw = Record<string, unknown>;
	type Draft = { key: number; raw: Raw };
	type PreviewRow = {
		row: number;
		name: string;
		category: string;
		size: string;
		price_paise: number | null;
		cost_paise: number | null;
		tax_bp: number | null;
		hsn_code: string;
		kind: 'product' | 'service';
		action: 'create' | 'update';
		errors: string[];
	};
	type Preview = { rows: PreviewRow[]; ready: number; with_errors: number };
	type Result = { created: number; updated: number; categories_created: number; skipped: number };

	let open = $state(false);
	let step = $state<Step>('choose');
	let source = $state<'csv' | 'ai'>('csv');
	let csv = $state('');
	let fileName = $state('');
	let menuText = $state('');
	let photoUrl = $state('');
	let busy = $state(false);
	let error = $state('');
	let drafts = $state<Draft[]>([]);
	let preview = $state<Preview | null>(null);
	let previewKeys = $state<number[]>([]); // which drafts the preview rows belong to, in order
	let checking = $state(false);
	let result = $state<Result | null>(null);

	let keys = 0;
	let seq = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;

	export function start() {
		clearTimeout(timer);
		if (photoUrl) URL.revokeObjectURL(photoUrl);
		step = 'choose';
		source = 'csv';
		csv = '';
		fileName = '';
		menuText = '';
		photoUrl = '';
		busy = false;
		error = '';
		drafts = [];
		preview = null;
		previewKeys = [];
		checking = false;
		result = null;
		open = true;
	}

	function go(next: Step) {
		error = '';
		step = next;
	}

	/** The person-facing reason a request failed. */
	function problem(err: unknown): string {
		const { message, fields } = readError(err);
		return message || fields.csv || fields.rows || fields.file || fields.text || Object.values(fields)[0] || t('common.error');
	}

	// ---- spreadsheet / CSV -------------------------------------------------------------------------------------------

	const MAX_CSV_BYTES = 2_000_000;

	async function pickCsv(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		error = '';
		if (file.size > MAX_CSV_BYTES) {
			error = t('catalog.import.csv_too_big');
			return;
		}
		try {
			csv = await file.text();
			fileName = file.name;
		} catch {
			error = t('catalog.import.csv_unreadable');
		}
	}

	// Example rows that fit the business, under every column the importer understands. Column names stay in English.
	const HEADER = ['name', 'category', 'price', 'cost', 'gst', 'hsn', 'type', 'code', 'barcode', 'size', 'duration', 'description'];
	const SAMPLES: Record<string, string[][]> = {
		cafe: [
			['Masala chai', 'Hot drinks', '40', '12', '5', '', 'product', 'CHAI', '', 'Regular', '', 'Ginger and cardamom tea'],
			['Masala chai', 'Hot drinks', '60', '18', '5', '', 'product', 'CHAI', '', 'Large', '', 'Ginger and cardamom tea'],
			['Paneer sandwich', 'Sandwiches', '120', '45', '5', '', 'product', 'PSW', '', '', '', 'Grilled, with mint chutney']
		],
		salon: [
			['Haircut', 'Hair', '300', '', '18', '999721', 'service', 'HCUT', '', '', '30', 'Wash, cut and style'],
			['Head massage', 'Spa', '400', '', '18', '', 'service', 'HMAS', '', '', '45', 'With warm oil'],
			['Shampoo', 'Retail', '350', '220', '18', '3305', 'product', 'SH200', '', '200 ml', '', 'For dry hair']
		],
		services: [
			['AC service', 'Visits', '600', '', '18', '', 'service', 'ACS', '', '', '60', 'Filter and coil cleaning'],
			['Washing machine repair', 'Repairs', '450', '', '18', '', 'service', 'WMR', '', '', '45', 'Visit charge, parts extra'],
			['AC gas refill', 'Repairs', '2500', '1500', '18', '', 'service', 'GAS', '', '', '90', '']
		],
		retail: [
			['Toor dal 1 kg', 'Groceries', '160', '140', '5', '0713', 'product', 'TD1', '', '', '', ''],
			['Basmati rice', 'Groceries', '140', '120', '5', '1006', 'product', 'BR', '', '1 kg', '', 'Long grain'],
			['Basmati rice', 'Groceries', '650', '560', '5', '1006', 'product', 'BR', '', '5 kg', '', 'Long grain']
		],
		bakery: [
			['Plum cake', 'Cakes', '250', '110', '5', '1905', 'product', 'PLUM', '', '500 g', '', 'Rich fruit cake'],
			['Plum cake', 'Cakes', '450', '200', '5', '1905', 'product', 'PLUM', '', '1 kg', '', 'Rich fruit cake'],
			['Veg puff', 'Snacks', '25', '9', '5', '1905', 'product', 'VPUF', '', '', '', 'Baked fresh every morning']
		],
		// Each size is its own item, so stock is counted per size.
		boutique: [
			['Cotton kurti, blue (M)', 'Women', '799', '420', '5', '6204', 'product', 'KRB-M', '', '', '', 'Straight cut, three-quarter sleeves'],
			['Cotton kurti, blue (L)', 'Women', '799', '420', '5', '6204', 'product', 'KRB-L', '', '', '', 'Straight cut, three-quarter sleeves'],
			['Saree fall and pico', 'Alterations', '150', '40', '5', '998821', 'service', 'FALL', '', '', '45', 'Ready in 2 days']
		],
		gym: [
			['Monthly plan', 'Plans', '1500', '350', '18', '999723', 'service', 'M1', '', '', '', 'Gym floor, all days'],
			['Personal training', 'Training', '600', '300', '18', '999723', 'service', 'PT1', '', '', '60', 'One session with a trainer'],
			['Day pass', 'Plans', '200', '40', '18', '999723', 'service', 'DAY', '', '', '', 'One visit, any time']
		]
	};

	function downloadSample() {
		const cell = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
		const rows = [HEADER, ...(SAMPLES[app.template] ?? SAMPLES.retail)];
		const text = rows.map((r) => r.map(cell).join(',')).join('\r\n') + '\r\n';
		const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
		const a = document.createElement('a');
		a.href = url;
		a.download = 'menu-sample.csv';
		document.body.appendChild(a);
		a.click();
		a.remove();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}

	async function checkCsv() {
		const text = csv.replace(/^﻿/, '').trim();
		if (!text) {
			error = t('catalog.import.csv_empty');
			return;
		}
		source = 'csv';
		await runPreview({ csv: text, dry_run: true }, []);
	}

	// ---- AI: a photo or pasted text ----------------------------------------------------------------------------------

	const READABLE = ['image/jpeg', 'image/png', 'image/webp'];
	const MAX_PHOTO_BYTES = 8_000_000;
	const MAX_SIDE = 2000;

	/** Phone photos can be huge or HEIC: redraw anything big or unusual as a JPEG no wider than 2000 px (as receipts do). */
	async function readablePhoto(file: File): Promise<File> {
		if (READABLE.includes(file.type) && file.size < 3_500_000) return file;
		try {
			const url = URL.createObjectURL(file);
			const img = new Image();
			img.src = url;
			await img.decode();
			const scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
			const canvas = document.createElement('canvas');
			canvas.width = Math.round(img.naturalWidth * scale);
			canvas.height = Math.round(img.naturalHeight * scale);
			canvas.getContext('2d')?.drawImage(img, 0, 0, canvas.width, canvas.height);
			URL.revokeObjectURL(url);
			const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85));
			if (!blob) return file;
			return new File([blob], `${file.name.replace(/\.[^.]+$/, '') || 'menu'}.jpg`, { type: 'image/jpeg' });
		} catch {
			return file;
		}
	}

	async function pickPhoto(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const picked = input.files?.[0];
		input.value = '';
		if (!picked || busy) return;
		error = '';
		busy = true;
		const file = await readablePhoto(picked);
		if (!READABLE.includes(file.type) || file.size > MAX_PHOTO_BYTES) {
			busy = false;
			error = t('catalog.import.photo_bad');
			return;
		}
		if (photoUrl) URL.revokeObjectURL(photoUrl);
		photoUrl = URL.createObjectURL(file);
		const form = new FormData();
		form.append('file', file);
		await readWithAi(() => api.POST('/api/catalog/import/read/', { body: { text: '' }, bodySerializer: () => form }));
	}

	async function readText() {
		const text = menuText.trim();
		if (!text) {
			error = t('catalog.import.text_empty');
			return;
		}
		error = '';
		busy = true;
		// JSON works here too (the endpoint takes either); openapi-fetch sends it as application/json.
		await readWithAi(() => api.POST('/api/catalog/import/read/', { body: { text } }));
	}

	type Call = () => Promise<{ data?: unknown; error?: unknown; response: Response }>;

	async function readWithAi(call: Call) {
		busy = true;
		const res = await call().catch(() => null);
		if (!res) {
			busy = false;
			error = t('common.error');
			return;
		}
		if (!res.response.ok || !res.data) {
			busy = false;
			const status = res.response.status;
			error = status === 402 ? t('catalog.import.no_credits') : status === 503 ? t('catalog.import.ai_down') : problem(res.error);
			return;
		}
		const rows = ((res.data as { rows?: Raw[] }).rows ?? []).filter((r) => r && typeof r === 'object');
		if (!rows.length) {
			busy = false;
			error = t('catalog.import.ai_nothing');
			return;
		}
		source = 'ai';
		drafts = rows.map((raw) => ({ key: keys++, raw }));
		await previewDrafts();
	}

	// ---- preview, fix, import ----------------------------------------------------------------------------------------

	type Body = { csv: string; rows?: Raw[]; dry_run: boolean };

	const bodyFor = (dryRun: boolean): Body =>
		source === 'csv' ? { csv: csv.replace(/^﻿/, '').trim(), dry_run: dryRun } : { csv: '', rows: drafts.map((d) => $state.snapshot(d.raw)), dry_run: dryRun };

	async function runPreview(body: Body, sentKeys: number[]) {
		const mine = ++seq;
		busy = true;
		const res = await api.POST('/api/catalog/import/', { body }).catch(() => null);
		if (mine !== seq) return;
		busy = false;
		checking = false;
		if (!res?.data) {
			error = res ? problem(res.error) : t('common.error');
			return;
		}
		error = '';
		preview = res.data as unknown as Preview;
		previewKeys = sentKeys;
		step = 'preview';
	}

	function previewDrafts() {
		return runPreview(bodyFor(true), drafts.map((d) => d.key));
	}

	/** After a fix, check the rows again once typing pauses. Import waits until the check is back. */
	function edited() {
		checking = true;
		clearTimeout(timer);
		timer = setTimeout(previewDrafts, 600);
	}

	function setField(draft: Draft, field: 'name' | 'price' | 'category', value: string) {
		draft.raw[field] = value;
		if (field === 'price') delete draft.raw.price_paise;
		edited();
	}

	function leaveOut(key: number) {
		drafts = drafts.filter((d) => d.key !== key);
		if (drafts.length) edited();
		else {
			clearTimeout(timer);
			preview = null;
			checking = false;
			go('choose');
		}
	}

	const rowFor = $derived.by(() => {
		const map = new Map<number, PreviewRow>();
		previewKeys.forEach((key, i) => {
			const row = preview?.rows[i];
			if (row) map.set(key, row);
		});
		return map;
	});

	// Rows with the same name become one item with sizes, so count names, not rows.
	const readyItems = $derived(new Set((preview?.rows ?? []).filter((r) => !r.errors.length).map((r) => r.name.toLowerCase())).size);
	const counts = $derived.by(() => {
		const ok = (preview?.rows ?? []).filter((r) => !r.errors.length);
		return { create: ok.filter((r) => r.action === 'create').length, update: ok.filter((r) => r.action === 'update').length };
	});

	async function importNow() {
		if (!preview || !readyItems || busy || checking) return;
		busy = true;
		error = '';
		const res = await api.POST('/api/catalog/import/', { body: bodyFor(false) }).catch(() => null);
		busy = false;
		if (!res?.data) {
			error = res ? problem(res.error) : t('common.error');
			return;
		}
		result = res.data as unknown as Result;
		step = 'done';
		onimported(summary(result));
	}

	function summary(r: Result): string {
		// One sentence per count that isn't zero, singular when it is one.
		const say = (key: string, n: number) => (n === 1 ? t(`${key}_one`) : t(key, { n: formatNumber(n) }));
		const parts: string[] = [];
		if (r.created) parts.push(say('catalog.import.done_created', r.created));
		if (r.updated) parts.push(say('catalog.import.done_updated', r.updated));
		if (r.categories_created) parts.push(say('catalog.import.done_categories', r.categories_created));
		if (r.skipped) parts.push(say('catalog.import.done_skipped', r.skipped));
		return parts.join(' ');
	}

	const gstText = (bp: number | null) => (bp === null ? '' : `${t('catalog.import.gst')} ${formatNumber(bp / 100, 2)}%`);
	const priceValue = (raw: Raw) => (raw.price === null || raw.price === undefined ? '' : String(raw.price));
	const text = (v: unknown) => (v === null || v === undefined ? '' : String(v));

	const OPTIONS: { step: Step; key: string; icon: string }[] = [
		{ step: 'csv', key: 'csv', icon: 'M4 3h9l4 4v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm1 6v2h10V9H5Zm0 4v2h10v-2H5Zm4-4v8h2V9H9Z' },
		{
			step: 'photo',
			key: 'photo',
			icon: 'M7.4 3h5.2l1.2 2H17a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h3.2l1.2-2ZM10 7.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Zm0 2a1.5 1.5 0 1 1 0 3 1.5 1.5 0 0 1 0-3Z'
		},
		{ step: 'text', key: 'text', icon: 'M4 4h12v2H4V4Zm0 4h12v2H4V8Zm0 4h8v2H4v-2Z' }
	];
</script>

<Sheet bind:open title={t('catalog.import.title')}>
	{#if error}
		<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
	{/if}

	{#if step === 'choose'}
		<p class="mb-4 text-slate">{t('catalog.import.intro')}</p>
		<ul class="flex flex-col gap-3">
			{#each OPTIONS as o (o.key)}
				<li>
					<button type="button" onclick={() => go(o.step)} class="flex w-full items-start gap-3 rounded-xl bg-paper p-4 text-left ring-1 ring-rule-2 transition hover:bg-wash">
						<svg viewBox="0 0 20 20" class="mt-0.5 size-5 shrink-0 text-ink-2" fill="currentColor" aria-hidden="true"><path d={o.icon} /></svg>
						<span class="min-w-0">
							<span class="block font-bold">{t(`catalog.import.way.${o.key}`)}</span>
							<span class="block text-sm text-slate">{t(`catalog.import.way.${o.key}.hint`)}</span>
						</span>
					</button>
				</li>
			{/each}
		</ul>
	{:else if step === 'csv'}
		<div class="flex flex-col gap-4">
			<div class="flex flex-col gap-1.5">
				<label for="import-csv" class="text-sm font-semibold text-ink-2">{t('catalog.import.csv_label')}</label>
				<textarea id="import-csv" class="input min-h-40 font-mono text-xs" spellcheck="false" bind:value={csv} placeholder={HEADER.slice(0, 4).join(',')}></textarea>
				<p class="text-sm text-slate">{t('catalog.import.csv_hint')}</p>
			</div>
			<div class="flex flex-wrap items-center gap-2">
				<label class="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-lg bg-paper px-4 py-2 text-sm font-bold shadow-[inset_0_0_0_1px_var(--color-rule-2)] hover:bg-accent-100 focus-within:ring-2 focus-within:ring-ink">
					<input type="file" class="sr-only" accept=".csv,.tsv,.txt,text/csv,text/plain,text/tab-separated-values" onchange={pickCsv} />
					{t('catalog.import.csv_pick')}
				</label>
				<button type="button" class="min-h-10 rounded-lg px-3 text-sm font-bold text-accent-txt underline-offset-2 hover:underline" onclick={downloadSample}>
					{t('catalog.import.sample')}
				</button>
			</div>
			{#if fileName}<p class="-mt-2 text-sm text-slate">{t('catalog.import.csv_file', { name: fileName })}</p>{/if}
			<details class="text-sm">
				<summary class="cursor-pointer font-semibold text-ink-2">{t('catalog.import.columns')}</summary>
				<p class="mt-2 text-slate">{t('catalog.import.columns_text')}</p>
			</details>
			<div class="flex flex-wrap justify-between gap-2 border-t border-rule pt-4">
				<Button variant="ghost" onclick={() => go('choose')}>{t('common.back')}</Button>
				<Button onclick={checkCsv} loading={busy} disabled={!csv.trim()}>{t('catalog.import.check')}</Button>
			</div>
		</div>
	{:else if step === 'photo'}
		<div class="flex flex-col gap-4">
			<p class="text-slate">{t('catalog.import.photo_intro')}</p>
			<label
				class="flex min-h-36 cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-rule-2 p-5 text-center hover:bg-wash focus-within:ring-2 focus-within:ring-ink {busy ? 'pointer-events-none opacity-70' : ''}"
			>
				<input type="file" class="sr-only" accept="image/*" onchange={pickPhoto} disabled={busy} />
				{#if photoUrl}
					<img src={photoUrl} alt={t('catalog.import.photo_alt')} class="max-h-48 rounded-lg object-contain" />
				{:else}
					<svg viewBox="0 0 20 20" class="size-8 text-slate" fill="currentColor" aria-hidden="true"><path d={OPTIONS[1].icon} /></svg>
				{/if}
				<span class="font-bold">{busy ? t('catalog.import.reading') : photoUrl ? t('catalog.import.photo_again') : t('catalog.import.photo_pick')}</span>
				{#if busy}
					<span class="flex items-center gap-2 text-sm text-slate">
						<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
						{t('catalog.import.reading_hint')}
					</span>
				{/if}
			</label>
			<p class="text-sm text-slate">{t('catalog.import.photo_tip')} {t('catalog.import.uses_credits')}</p>
			<div class="flex justify-between gap-2 border-t border-rule pt-4">
				<Button variant="ghost" onclick={() => go('choose')} disabled={busy}>{t('common.back')}</Button>
			</div>
		</div>
	{:else if step === 'text'}
		<div class="flex flex-col gap-4">
			<div class="flex flex-col gap-1.5">
				<label for="import-text" class="text-sm font-semibold text-ink-2">{t('catalog.import.text_label')}</label>
				<textarea id="import-text" class="input min-h-48 text-sm" bind:value={menuText} placeholder={t('catalog.import.text_placeholder')}></textarea>
				<p class="text-sm text-slate">{t('catalog.import.uses_credits')}</p>
			</div>
			<div class="flex flex-wrap justify-between gap-2 border-t border-rule pt-4">
				<Button variant="ghost" onclick={() => go('choose')} disabled={busy}>{t('common.back')}</Button>
				<Button onclick={readText} loading={busy} disabled={!menuText.trim()}>{busy ? t('catalog.import.reading') : t('catalog.import.read')}</Button>
			</div>
		</div>
	{:else if step === 'preview' && preview}
		<div class="flex flex-col gap-4">
			{#if source === 'ai'}
				<Notice kind="info">{t('catalog.import.ai_check')}</Notice>
			{/if}
			<div class="flex flex-wrap gap-2 text-sm" aria-live="polite">
				<span class="rounded-full bg-success-100 px-2.5 py-1 font-bold text-success">{t('catalog.import.n_new', { n: formatNumber(counts.create) })}</span>
				<span class="rounded-full bg-info-100 px-2.5 py-1 font-bold text-info">{t('catalog.import.n_update', { n: formatNumber(counts.update) })}</span>
				{#if preview.with_errors}
					<span class="rounded-full bg-danger-100 px-2.5 py-1 font-bold text-danger">{t('catalog.import.n_skip', { n: formatNumber(preview.with_errors) })}</span>
				{/if}
				{#if checking}<span class="px-1 py-1 text-slate">{t('catalog.import.checking')}</span>{/if}
			</div>

			{#snippet badge(row: PreviewRow)}
				{#if row.errors.length}
					<span class="shrink-0 rounded bg-surface px-1.5 py-0.5 text-xs font-bold text-slate">{t('catalog.import.skipped')}</span>
				{:else if row.action === 'update'}
					<span class="shrink-0 rounded bg-info-100 px-1.5 py-0.5 text-xs font-bold text-info">{t('catalog.import.update')}</span>
				{:else}
					<span class="shrink-0 rounded bg-success-100 px-1.5 py-0.5 text-xs font-bold text-success">{t('catalog.import.new')}</span>
				{/if}
			{/snippet}

			{#snippet errors(row: PreviewRow)}
				{#if row.errors.length}
					<ul class="mt-1.5 flex flex-col gap-0.5 text-sm text-danger">
						{#each row.errors as e, i (i)}
							<li class="flex items-start gap-1.5">
								<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
									><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg
								>{e}
							</li>
						{/each}
					</ul>
				{/if}
			{/snippet}

			{#snippet details(row: PreviewRow)}
				<p class="text-sm text-slate">
					{[row.size, row.kind === 'service' ? t('catalog.import.service') : '', gstText(row.tax_bp), row.hsn_code ? `HSN ${row.hsn_code}` : '', row.cost_paise ? t('catalog.import.cost', { amount: rupees(row.cost_paise) }) : '']
						.filter(Boolean)
						.join(' · ')}
				</p>
			{/snippet}

			<ul class="flex flex-col gap-2">
				{#if source === 'csv'}
					{#each preview.rows as row (row.row)}
						<li class="rounded-xl p-3 ring-1 {row.errors.length ? 'bg-wash ring-rule' : 'bg-paper ring-rule-2'}">
							<div class="flex items-start justify-between gap-3">
								<div class="min-w-0 {row.errors.length ? 'text-slate' : ''}">
									<p class="font-semibold">{row.name || t('catalog.import.no_name')}</p>
									<p class="text-sm text-slate">{row.category}</p>
								</div>
								<div class="flex shrink-0 flex-col items-end gap-1">
									{@render badge(row)}
									<span class="font-bold tabular {row.errors.length ? 'text-slate' : ''}">{row.price_paise ? rupees(row.price_paise) : '—'}</span>
								</div>
							</div>
							{@render details(row)}
							{@render errors(row)}
						</li>
					{/each}
				{:else}
					{#each drafts as d, i (d.key)}
						{@const row = rowFor.get(d.key)}
						{@const bad = !!row?.errors.length}
						<li class="rounded-xl p-3 ring-1 {bad ? 'bg-wash ring-rule' : 'bg-paper ring-rule-2'}">
							<div class="mb-2 flex items-center justify-between gap-2">
								<span class="text-xs font-semibold text-slate">{t('catalog.import.row', { n: i + 1 })}</span>
								<div class="flex items-center gap-2">
									{#if row}{@render badge(row)}{/if}
									<button type="button" class="rounded-md px-2 py-1 text-xs font-bold text-ink-2 hover:bg-surface" onclick={() => leaveOut(d.key)}>
										{t('catalog.import.leave_out')}
									</button>
								</div>
							</div>
							<div class="grid grid-cols-[minmax(0,1fr)_6.5rem] gap-2">
								<label class="sr-only" for="imp-name-{d.key}">{t('catalog.import.name_n', { n: i + 1 })}</label>
								<input id="imp-name-{d.key}" class="input py-2 font-semibold" value={text(d.raw.name)} oninput={(e) => setField(d, 'name', e.currentTarget.value)} />
								<label class="sr-only" for="imp-price-{d.key}">{t('catalog.import.price_n', { n: i + 1 })}</label>
								<div class="relative">
									<span class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate">₹</span>
									<input id="imp-price-{d.key}" class="input py-2 pl-7 text-right tabular" inputmode="decimal" value={priceValue(d.raw)} oninput={(e) => setField(d, 'price', e.currentTarget.value)} />
								</div>
								<label class="sr-only" for="imp-cat-{d.key}">{t('catalog.import.category_n', { n: i + 1 })}</label>
								<input
									id="imp-cat-{d.key}"
									class="input col-span-2 py-2 text-sm"
									placeholder={t('catalog.f.category')}
									value={text(d.raw.category)}
									oninput={(e) => setField(d, 'category', e.currentTarget.value)}
								/>
							</div>
							{#if row}
								<div class="mt-1.5">{@render details(row)}</div>
								{@render errors(row)}
							{/if}
						</li>
					{/each}
				{/if}
			</ul>

			<div class="sticky -bottom-5 -mx-5 flex flex-wrap items-center justify-between gap-2 border-t border-rule bg-paper px-5 py-4 sm:-bottom-6 sm:-mx-6 sm:px-6">
				<Button variant="ghost" onclick={() => go(source === 'csv' ? 'csv' : 'choose')} disabled={busy}>{t('common.back')}</Button>
				<Button onclick={importNow} loading={busy && !checking} disabled={!readyItems || checking}>
					{readyItems === 1 ? t('catalog.import.go_one') : t('catalog.import.go', { n: formatNumber(readyItems) })}
				</Button>
			</div>
		</div>
	{:else if step === 'done' && result}
		<div class="flex flex-col gap-4">
			<Notice kind="success">{summary(result)}</Notice>
			<p class="text-sm text-slate">{t('catalog.import.done_hint')}</p>
			<div class="flex flex-wrap justify-between gap-2 border-t border-rule pt-4">
				<Button variant="ghost" onclick={start}>{t('catalog.import.more')}</Button>
				<Button onclick={() => (open = false)}>{t('catalog.import.close')}</Button>
			</div>
		</div>
	{/if}
</Sheet>
