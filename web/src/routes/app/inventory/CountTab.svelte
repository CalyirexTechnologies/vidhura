<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatDateTime, formatNumber, rupees } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { groupBy, qty, qtyInput, readNumber, run, sayProblem, unitName, type Count, type FinishResult } from './inventory.ts';
	import LoadFailed from './LoadFailed.svelte';
	import type { StockData } from './stock.svelte.ts';

	// Counting stock. The count is blind: what the books expect is never shown while counting, only after Finish.
	// Every number saves itself a moment after it is typed, so a count can be left and picked up again.
	let { location, data }: { location: string; data: StockData } = $props();

	type Entry = { counted: string; reason: string; note: boolean; error: string };

	const canView = $derived(app.can('inventory.stock.view'));
	const canManage = $derived(app.can('inventory.stock.manage'));
	const canCount = $derived(canManage || app.can('inventory.count.do'));

	let counts = $state<Count[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let seq = 0;

	let active = $state<Count | null>(null);
	let entries = $state<Record<string, Entry>>({});
	let saveState = $state<'idle' | 'saving' | 'saved' | 'error'>('idle');
	let saveProblem = $state('');
	let savedAt = $state<number | null>(null);
	let dirty = new Set<string>();
	let timer: ReturnType<typeof setTimeout> | undefined;
	let inflight: Promise<boolean> | null = null;

	let busy = $state<'start' | 'finish' | 'cancel' | null>(null);
	let actionProblem = $state('');
	let confirm = $state<'finish' | 'cancel' | null>(null);
	let result = $state<FinishResult | null>(null);

	let spot = $state(false);
	let picked = $state<Record<string, boolean>>({});
	let spotSearch = $state('');
	let note = $state('');
	let openPast = $state<string | null>(null);

	function useCount(c: Count | null) {
		active = c;
		dirty = new Set();
		saveState = 'idle';
		saveProblem = '';
		entries = Object.fromEntries(
			(c?.lines ?? []).map((l) => [l.stock_item, { counted: l.counted === null ? '' : qtyInput(l.counted), reason: l.reason ?? '', note: !!l.reason, error: '' }])
		);
	}

	async function load(loc: string) {
		const mine = ++seq;
		if (!canView) {
			// Without "See stock" the list can't be read; a count started here is still filled in below.
			status = 'ready';
			return;
		}
		const res = await run(api.GET('/api/inventory/counts/'));
		if (mine !== seq) return;
		if (res.data) {
			counts = res.data;
			status = 'ready';
			const open = res.data.find((c) => c.location === loc && c.status === 'open') ?? null;
			if (open?.id !== active?.id) useCount(open);
		} else {
			problem = sayProblem(res.problem);
			status = 'error';
		}
	}

	$effect(() => {
		const loc = location;
		untrack(() => {
			status = 'loading';
			result = null;
			confirm = null;
			actionProblem = '';
			if (active && active.location !== loc) useCount(null);
			load(loc);
			if (canView) data.loadItems();
		});
	});

	onDestroy(() => {
		if (dirty.size) flush();
	});

	// ---- filling in -----------------------------------------------------------------------------------------------

	function touch(id: string) {
		dirty.add(id);
		saveState = 'idle';
		clearTimeout(timer);
		timer = setTimeout(flush, 900);
	}

	/** Sends what changed since the last save. Resolves true when everything typed is saved. */
	async function flush(): Promise<boolean> {
		clearTimeout(timer);
		if (inflight) await inflight;
		const count = active;
		if (!count || !dirty.size) return saveState !== 'error';
		const lines = [];
		let bad = false;
		for (const id of dirty) {
			const e = entries[id];
			if (!e) continue;
			const n = readNumber(e.counted);
			if (n !== null && (Number.isNaN(n) || n < 0)) {
				e.error = t('inv.count.bad_number');
				bad = true;
				continue;
			}
			e.error = '';
			lines.push({ stock_item: id, counted: n, reason: e.reason.trim() });
		}
		const sent = lines.map((l) => l.stock_item);
		for (const id of sent) dirty.delete(id);
		if (!lines.length) return !bad;
		saveState = 'saving';
		inflight = run(api.POST('/api/inventory/counts/{id}/save/', { params: { path: { id: count.id } }, body: { lines } })).then((res) => {
			inflight = null;
			if (res.data) {
				if (active?.id === count.id) active = { ...active, counted_lines: res.data.counted_lines, status: res.data.status };
				saveState = dirty.size ? 'idle' : 'saved';
				savedAt = Date.now();
				return !bad;
			}
			for (const id of sent) dirty.add(id);
			saveState = 'error';
			saveProblem = sayProblem(res.problem);
			return false;
		});
		return inflight;
	}

	const lines = $derived(active?.lines ?? []);
	const sections = $derived(groupBy(lines, (l) => l.group));
	const filled = $derived(lines.filter((l) => entries[l.stock_item]?.counted.trim()).length);

	// ---- start, finish, cancel ----------------------------------------------------------------------------------

	async function start(items: string[] = []) {
		busy = 'start';
		actionProblem = '';
		result = null;
		const res = await run(api.POST('/api/inventory/counts/', { body: { location, items, note: note.trim() } }));
		busy = null;
		if (!res.data) {
			actionProblem = sayProblem(res.problem);
			if (res.status === 400) load(location);
			return;
		}
		useCount(res.data);
		counts = [res.data, ...counts];
		spot = false;
		picked = {};
		note = '';
	}

	async function finish() {
		if (!active) return;
		busy = 'finish';
		actionProblem = '';
		if (!(await flush())) {
			busy = null;
			actionProblem = saveProblem || t('inv.count.fix_first');
			return;
		}
		const res = await run(api.POST('/api/inventory/counts/{id}/finish/', { params: { path: { id: active.id } } }));
		busy = null;
		confirm = null;
		if (!res.data) {
			actionProblem = sayProblem(res.problem);
			return;
		}
		result = res.data as unknown as FinishResult;
		useCount(null);
		window.scrollTo({ top: 0, behavior: 'smooth' });
		load(location);
	}

	async function cancel() {
		if (!active) return;
		busy = 'cancel';
		actionProblem = '';
		clearTimeout(timer);
		const res = await run(api.POST('/api/inventory/counts/{id}/cancel/', { params: { path: { id: active.id } } }));
		busy = null;
		confirm = null;
		if (!res.data) {
			actionProblem = sayProblem(res.problem);
			return;
		}
		useCount(null);
		load(location);
	}

	// ---- spot check picker and past counts ----------------------------------------------------------------------

	const spotOptions = $derived.by(() => {
		const q = spotSearch.trim().toLowerCase();
		return groupBy(
			data.active.filter((i) => !q || i.name.toLowerCase().includes(q)),
			(i) => i.group ?? ''
		);
	});
	const pickedIds = $derived(Object.keys(picked).filter((id) => picked[id]));
	const past = $derived(counts.filter((c) => c.location === location && c.status !== 'open'));
	const timeOf = (ms: number) => new Intl.DateTimeFormat(i18n.locale, { timeStyle: 'short' }).format(ms);
	const signed = (n: number, unit: string) => (n > 0 ? `+${qty(n, unit)}` : n < 0 ? `−${qty(-n, unit)}` : qty(0, unit));
</script>

{#if result}
	<section class="mb-6 flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="count-result">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div>
				<h2 id="count-result" class="text-lg font-extrabold">{t('inv.count.finished')}</h2>
				<p class="text-sm text-slate">{result.counted === 1 ? t('inv.count.counted_one') : t('inv.count.counted_n', { n: formatNumber(result.counted) })}</p>
			</div>
			{#if result.short_value_paise > 0}
				<p class="rounded-xl bg-danger-100 px-3 py-2 text-lg font-extrabold text-danger tabular">{t('inv.count.short', { amount: rupees(result.short_value_paise) })}</p>
			{:else}
				<p class="rounded-xl bg-success-100 px-3 py-2 font-bold text-success">{t('inv.count.none_short')}</p>
			{/if}
		</div>
		{#if !result.variance.length}
			<p class="text-sm">{t('inv.count.all_match')}</p>
		{:else}
			<p class="text-sm text-slate">{t('inv.count.variance_intro')}</p>
			<ul class="divide-y divide-rule">
				{#each result.variance as v, i (i)}
					<li class="py-2.5 text-sm">
						<div class="flex items-start justify-between gap-3">
							<span class="min-w-0 font-bold">{v.stock_item}</span>
							<span class="shrink-0 text-right font-bold tabular {v.difference < 0 ? 'text-danger' : 'text-success'}">
								{signed(v.difference, v.unit)}{v.value_paise !== null ? ` · ${v.value_paise < 0 ? '−' : '+'}${rupees(Math.abs(v.value_paise))}` : ''}
							</span>
						</div>
						<p class="text-slate">
							{[t('inv.count.expected', { qty: qty(v.book, v.unit) }), t('inv.count.counted', { qty: qty(v.counted, v.unit) }), v.reason].filter(Boolean).join(' · ')}
						</p>
					</li>
				{/each}
			</ul>
		{/if}
		<div><Button variant="ghost" onclick={() => (result = null)}>{t('common.close')}</Button></div>
	</section>
{/if}

{#if actionProblem}<div class="mb-4"><Notice kind="danger">{actionProblem}</Notice></div>{/if}

{#if status === 'loading' && !active}
	<p class="text-slate" role="status">{t('common.loading')}</p>
{:else if status === 'error' && !active}
	<LoadFailed message={problem} onretry={() => ((status = 'loading'), load(location))} />
{:else if active}
	<!-- Counting -->
	<div class="mb-4 flex flex-col gap-1">
		<h2 class="text-xl font-extrabold">{active.full ? t('inv.count.full_title') : lines.length === 1 ? t('inv.count.spot_title_one') : t('inv.count.spot_title', { n: formatNumber(lines.length) })}</h2>
		<p class="text-sm text-slate">
			{[t('inv.count.started', { name: active.started_by_name || '—', time: formatDateTime(active.created_at) }), active.note].filter(Boolean).join(' · ')}
		</p>
	</div>
	<p class="mb-5 rounded-xl bg-info-100 p-3 text-sm font-medium text-info">{t('inv.count.blind')}</p>

	<div class="flex flex-col gap-6">
		{#each sections as section, si (section.name)}
			<section aria-labelledby="cnt-g{si}">
				<h3 id="cnt-g{si}" class="eyebrow mb-2">{section.name || t('inv.stock.other')}</h3>
				<ul class="grid grid-cols-1 gap-2 lg:grid-cols-2">
					{#each section.rows as l (l.stock_item)}
						{@const e = entries[l.stock_item]}
						{#if e}
							<li class="rounded-2xl bg-paper p-3 ring-1 {e.error ? 'ring-danger/50' : e.counted.trim() ? 'ring-success/40' : 'ring-rule'}">
								<div class="flex items-center justify-between gap-3">
									<label for="cnt-{l.stock_item}" class="min-w-0 flex-1 font-bold [overflow-wrap:anywhere]">{l.stock_item_name}</label>
									<div class="relative w-32 shrink-0">
										<input
											id="cnt-{l.stock_item}"
											class="input pr-11 text-right text-lg font-bold tabular"
											inputmode="decimal"
											autocomplete="off"
											enterkeyhint="next"
											bind:value={e.counted}
											oninput={() => touch(l.stock_item)}
											onblur={() => dirty.size && flush()}
											aria-invalid={e.error ? 'true' : undefined}
										/>
										<span class="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-sm font-bold text-slate">{unitName(l.unit)}</span>
									</div>
								</div>
								{#if e.error}<p class="mt-1.5 text-sm text-danger" role="alert">{e.error}</p>{/if}
								{#if e.note}
									<div class="mt-2">
										<label class="sr-only" for="cnt-r-{l.stock_item}">{t('inv.count.note_for', { name: l.stock_item_name })}</label>
										<input
											id="cnt-r-{l.stock_item}"
											class="input py-2 text-sm"
											maxlength="200"
											placeholder={t('inv.count.note_eg')}
											bind:value={e.reason}
											oninput={() => touch(l.stock_item)}
											onblur={() => dirty.size && flush()}
										/>
									</div>
								{:else}
									<button type="button" class="mt-1 min-h-9 text-sm font-semibold text-ink-2 hover:text-ink" onclick={() => (e.note = true)}>{t('inv.count.add_note')}</button>
								{/if}
							</li>
						{/if}
					{/each}
				</ul>
			</section>
		{/each}
	</div>

	<!-- Progress and the finishing actions stay in reach. Right padding clears the round Ask button on phones. -->
	<div class="sticky bottom-3 z-20 mt-6 rounded-2xl bg-ink p-3 pr-16 text-paper shadow-2xl sm:p-4 sm:pr-4">
		<div class="flex flex-wrap items-center justify-between gap-3">
			<div>
				<p class="font-bold tabular">{t('inv.count.progress', { done: formatNumber(filled), total: formatNumber(lines.length) })}</p>
				<p class="text-xs text-on-dark-mute" aria-live="polite">
					{saveState === 'saving'
						? t('common.saving')
						: saveState === 'error'
							? t('inv.count.save_failed')
							: saveState === 'saved' && savedAt
								? t('inv.count.saved_at', { time: timeOf(savedAt) })
								: t('inv.count.autosave')}
				</p>
			</div>
			{#if canManage}
				{#if confirm}
					<div class="flex flex-wrap items-center gap-2">
						<span class="text-sm font-semibold">{confirm === 'finish' ? t('inv.count.finish_ask') : t('inv.count.cancel_ask')}</span>
						<button
							type="button"
							class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 text-sm font-bold text-ink hover:bg-accent-100 disabled:opacity-50"
							disabled={!!busy}
							onclick={() => (confirm === 'finish' ? finish() : cancel())}
						>
							{#if busy}<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
							{confirm === 'finish' ? t('inv.count.finish_yes') : t('inv.count.cancel_yes')}
						</button>
						<button type="button" class="min-h-11 rounded-lg px-3 text-sm font-semibold text-on-dark-2 hover:bg-paper/10" onclick={() => (confirm = null)}>{t('inv.count.not_yet')}</button>
					</div>
				{:else}
					<div class="flex flex-wrap gap-2">
						<button type="button" class="min-h-11 rounded-lg px-3 text-sm font-semibold text-on-dark-2 hover:bg-paper/10" onclick={() => (confirm = 'cancel')}>{t('inv.count.cancel')}</button>
						<button type="button" class="min-h-11 rounded-lg bg-paper px-4 text-sm font-bold text-ink hover:bg-accent-100 disabled:opacity-50" disabled={!filled} onclick={() => (confirm = 'finish')}>
							{t('inv.count.finish')}
						</button>
					</div>
				{/if}
			{:else}
				<p class="max-w-xs text-xs text-on-dark-2">{t('inv.count.manager_finishes')}</p>
			{/if}
		</div>
		{#if saveState === 'error'}
			<p class="mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-danger-100 px-3 py-2 text-sm font-semibold text-danger" role="alert">
				{saveProblem}
				<button type="button" class="underline underline-offset-4" onclick={flush}>{t('common.retry')}</button>
			</p>
		{/if}
	</div>
{:else}
	<!-- No count open here -->
	{#if canCount}
		<section class="mb-8 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="count-start">
			<h2 id="count-start" class="mb-1 text-lg font-extrabold">{t('inv.count.start_title')}</h2>
			<p class="mb-4 text-sm text-slate">{t('inv.count.start_intro')}</p>
			{#if !spot}
				<Field id="count-note" label={t('inv.count.note')} optional={t('common.optional')}>
					<input id="count-note" class="input" maxlength="200" placeholder={t('inv.count.note_start_eg')} bind:value={note} />
				</Field>
				<div class="mt-4 flex flex-wrap gap-2">
					<Button loading={busy === 'start'} disabled={!!busy} onclick={() => start()}>{t('inv.count.start_full')}</Button>
					{#if canView}<Button variant="secondary" onclick={() => (spot = true)}>{t('inv.count.start_spot')}</Button>{/if}
				</div>
			{:else}
				<div class="flex flex-col gap-3">
					<p class="text-sm font-semibold">{t('inv.count.spot_intro')}</p>
					<input type="search" class="input" placeholder={t('inv.stock.search')} aria-label={t('inv.stock.search')} bind:value={spotSearch} />
					{#if data.itemsState === 'error'}
						<Notice kind="warning">{data.itemsError}</Notice>
					{:else if data.itemsState !== 'ready'}
						<p class="text-sm text-slate">{t('common.loading')}</p>
					{:else}
						<div class="max-h-80 overflow-y-auto rounded-xl ring-1 ring-rule">
							{#each spotOptions as g (g.name)}
								<fieldset class="px-2 py-1">
									<legend class="eyebrow px-2 pt-2">{g.name || t('inv.stock.other')}</legend>
									{#each g.rows as i (i.id)}
										<label class="flex min-h-11 items-center gap-3 rounded-lg px-2 hover:bg-wash">
											<input type="checkbox" class="size-5 accent-ink" bind:checked={picked[i.id]} />
											<span class="font-semibold">{i.name}</span>
										</label>
									{/each}
								</fieldset>
							{:else}
								<p class="p-4 text-sm text-slate">{t('inv.stock.no_match')}</p>
							{/each}
						</div>
					{/if}
					<Field id="count-spot-note" label={t('inv.count.note')} optional={t('common.optional')}>
						<input id="count-spot-note" class="input" maxlength="200" bind:value={note} />
					</Field>
					<div class="flex flex-wrap gap-2">
						<Button loading={busy === 'start'} disabled={!pickedIds.length || !!busy} onclick={() => start(pickedIds)}>
							{pickedIds.length ? pickedIds.length === 1 ? t('inv.count.spot_go_one') : t('inv.count.spot_go', { n: formatNumber(pickedIds.length) }) : t('inv.count.spot_pick')}
						</Button>
						<Button variant="ghost" onclick={() => ((spot = false), (picked = {}))}>{t('common.cancel')}</Button>
					</div>
				</div>
			{/if}
		</section>
	{/if}

	{#if canView}
		<section aria-labelledby="count-past">
			<h2 id="count-past" class="mb-3 text-lg font-extrabold">{t('inv.count.past')}</h2>
			{#if !past.length}
				<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('inv.count.past_empty')}</p>
			{:else}
				<ul class="flex flex-col gap-2">
					{#each past as c (c.id)}
						{@const off = c.lines.filter((l) => l.counted !== null && l.book !== null && Math.abs((l.counted ?? 0) - (l.book ?? 0)) > 0.0005)}
						<li class="rounded-2xl bg-paper ring-1 ring-rule">
							<button
								type="button"
								class="flex w-full items-center justify-between gap-3 p-4 text-left"
								aria-expanded={openPast === c.id}
								onclick={() => (openPast = openPast === c.id ? null : c.id)}
							>
								<span class="min-w-0">
									<span class="block font-bold">{c.full ? t('inv.count.full') : t('inv.count.spot')} · {formatDateTime(c.finished_at ?? c.created_at)}</span>
									<span class="block text-sm text-slate">
										{[
											c.status === 'cancelled' ? t('inv.count.was_cancelled') : c.counted_lines === 1 ? t('inv.count.counted_one') : t('inv.count.counted_n', { n: formatNumber(c.counted_lines) }),
											c.status === 'done' ? (off.length === 1 ? t('inv.count.off_one') : t('inv.count.off_n', { n: formatNumber(off.length) })) : '',
											c.started_by_name,
											c.note
										]
											.filter(Boolean)
											.join(' · ')}
									</span>
								</span>
								<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition {openPast === c.id ? 'rotate-180' : ''}" fill="currentColor" aria-hidden="true"
									><path d="M5.2 7.2a.75.75 0 0 1 1.06 0L10 10.94l3.74-3.74a.75.75 0 1 1 1.06 1.06l-4.27 4.27a.75.75 0 0 1-1.06 0L5.2 8.26a.75.75 0 0 1 0-1.06Z" /></svg
								>
							</button>
							{#if openPast === c.id}
								<div class="border-t border-rule px-4 pb-4">
									{#if c.status !== 'done' || !off.length}
										<p class="pt-3 text-sm text-slate">{c.status === 'done' ? t('inv.count.all_match') : t('inv.count.was_cancelled')}</p>
									{:else}
										<ul class="divide-y divide-rule">
											{#each off as l (l.stock_item)}
												{@const diff = (l.counted ?? 0) - (l.book ?? 0)}
												<li class="py-2.5 text-sm">
													<div class="flex items-start justify-between gap-3">
														<span class="min-w-0 font-bold">{l.stock_item_name}</span>
														<span class="shrink-0 font-bold tabular {diff < 0 ? 'text-danger' : 'text-success'}">{signed(Math.round(diff * 1000) / 1000, l.unit)}</span>
													</div>
													<p class="text-slate">
														{[t('inv.count.expected', { qty: qty(l.book, l.unit) }), t('inv.count.counted', { qty: qty(l.counted, l.unit) }), l.reason].filter(Boolean).join(' · ')}
													</p>
												</li>
											{/each}
										</ul>
									{/if}
								</div>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}
		</section>
	{/if}
{/if}
