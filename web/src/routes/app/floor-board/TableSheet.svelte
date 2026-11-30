<script lang="ts">
	// Tap a table: what you can do depends on its state. Seat guests at a free table; take the order, change the
	// head count, move, push tables together or see them off at a busy one; clean and confirm the checklist after.
	// At any table, "Menu QR" shows the code guests scan to open the menu (/m/<token>), to print or copy.
	import QRCode from 'qrcode';
	import { tick, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, guestsText, isFree, kindText, problem, seatsFor, sinceText, usesSeats, type Group, type Person, type Status, type Table } from './floor.ts';
	import { fetchReport, shiftDate, today, type TablesReport } from '../reports/report.ts';
	import Seats from './Seats.svelte';
	import Stepper from './Stepper.svelte';

	type Task = components['schemas']['Task'];
	type View = 'main' | 'override' | 'seated' | 'guests' | 'move' | 'join' | 'left' | 'checklist' | 'menu';
	type MenuLink = components['schemas']['MenuLinkOut'];

	let {
		open = $bindable(false),
		table,
		groups,
		staff,
		canOverride,
		canSell,
		drift = 0,
		labelOf,
		onchanged,
		onopen,
		location = ''
	}: {
		open?: boolean;
		table: Table | null;
		groups: Group[];
		staff: Person[];
		canOverride: boolean;
		canSell: boolean;
		drift?: number;
		labelOf: (g: Group) => string;
		onchanged: () => Promise<void>;
		onopen: (id: string) => void;
		/** The outlet on the board: its menu links are looked up for the Menu QR. */
		location?: string;
	} = $props();

	let view = $state<View>('main');
	let guests = $state(2);
	let waiter = $state('');
	let error = $state('');
	let busy = $state('');
	let seated = $state(0);
	let cleanup = $state<Task | null>(null);
	let ticks = $state<Record<string, boolean>>({});
	// Each table's last 30 days (parties, average bill, guests), for people who can see reports; fetched at most every 2 min.
	let history = $state<TablesReport | null>(null);
	let historyAt = 0;
	const past = $derived(history?.tables.find((r) => r.id === table?.id && r.bills > 0) ?? null);

	async function loadHistory() {
		if (!app.can('reports.sales.view') || Date.now() - historyAt < 120_000) return;
		historyAt = Date.now();
		const res = await fetchReport<TablesReport>('tables', { start: shiftDate(today(), -29), end: today(), location });
		if (res.data) history = res.data;
	}

	// A fresh start each time a table is opened (not when the board refreshes underneath).
	let shown = '';
	$effect(() => {
		const key = open && table ? table.id : '';
		if (key === shown) return;
		shown = key;
		if (key) untrack(reset);
	});

	function reset() {
		view = 'main';
		error = '';
		busy = '';
		waiter = '';
		cleanup = null;
		guests = table && table.capacity === 1 ? 1 : 2;
		menuUrl = '';
		menuQr = '';
		menuError = '';
		copied = '';
		loadHistory();
	}

	const all = $derived(groups.flatMap((g) => g.tables));
	const joinedHere = $derived(table ? all.filter((x) => x.joined_to === table.id) : []);
	const seatsHere = $derived((table?.capacity ?? 0) + joinedHere.reduce((sum, x) => sum + x.capacity, 0));
	const freeGroups = $derived(
		groups.map((g) => ({ g, tables: g.tables.filter((x) => isFree(x) && x.id !== table?.id) })).filter((x) => x.tables.length)
	);
	const waiting = $derived(table?.status === 'needs_cleaning' || table?.status === 'cleaning');
	const minutes = $derived.by(() => {
		if (!table) return null;
		if (table.status === 'in_use') return (table.seated_minutes ?? Math.floor(table.seconds_in_status / 60)) + Math.floor(drift / 60);
		if (waiting) return Math.floor((table.seconds_in_status + drift) / 60);
		return null;
	});
	const pill: Record<Status, string> = {
		ready: 'bg-success-100 text-success',
		in_use: 'bg-info-100 text-info',
		needs_cleaning: 'bg-warning-100 text-warning',
		cleaning: 'bg-warning-100 text-warning'
	};
	const sellHref = $derived(
		table?.bill ? `/app/sell?order=${table.bill.order}` : table ? `/app/sell?table=${table.id}&guests=${table.guests || 1}` : '/app/sell'
	);
	const tile =
		'flex min-h-14 w-full items-center gap-2.5 rounded-xl bg-paper px-3.5 text-left text-sm font-bold text-ink ring-1 ring-rule-2 transition hover:bg-wash active:scale-[0.98] disabled:opacity-50';

	/** Run one action; the board reloads afterwards either way, so what is on screen is what the server has. */
	async function act(name: string, send: () => Promise<{ ok: boolean; error: unknown; status: number }>): Promise<boolean> {
		if (busy) return false;
		busy = name;
		error = '';
		const res = await send();
		if (!res.ok) error = problem(res);
		await onchanged();
		busy = '';
		return res.ok;
	}

	async function seat(override = false) {
		if (!table) return;
		const id = table.id;
		const body = { guests, waiter: waiter || null, override };
		if (await act('seat', () => call(api.POST('/api/resources/{id}/seat/', { params: { path: { id } }, body })))) {
			seated = body.guests;
			view = 'seated';
		}
	}

	async function saveGuests() {
		if (!table) return;
		const id = table.id;
		const n = guests;
		if (await act('guests', () => call(api.POST('/api/resources/{id}/guests/', { params: { path: { id } }, body: { guests: n } })))) view = 'main';
	}

	async function moveTo(other: Table) {
		if (!table) return;
		const id = table.id;
		if (await act('move', () => call(api.POST('/api/resources/{id}/move/', { params: { path: { id } }, body: { to: other.id } })))) onopen(other.id);
	}

	async function joinWith(other: Table) {
		if (!table) return;
		const id = table.id;
		if (await act('join', () => call(api.POST('/api/resources/{id}/join/', { params: { path: { id } }, body: { to: other.id } })))) view = 'main';
	}

	async function unjoin(id: string) {
		await act(`unjoin-${id}`, () => call(api.POST('/api/resources/{id}/unjoin/', { params: { path: { id } } })));
	}

	async function transition(to: Status) {
		if (!table) return;
		const id = table.id;
		if (await act(to, () => call(api.POST('/api/resources/{id}/transition/', { params: { path: { id } }, body: { to, override: false } })))) view = 'main';
	}

	/** "Mark ready" confirms the cleanup checklist, which completes the cleanup task and frees the table. */
	async function askReady() {
		if (!table || busy) return;
		const id = table.id;
		busy = 'ready';
		error = '';
		const res = await call(api.GET('/api/tasks/'));
		busy = '';
		const task = (res.data ?? []).find((x) => x.kind === 'cleanup' && x.status === 'open' && x.resource === id) ?? null;
		if (!task) return transition('ready');
		cleanup = task;
		ticks = Object.fromEntries(task.items.map((i) => [i.id, false]));
		view = 'checklist';
	}

	async function confirmClean() {
		if (!cleanup || busy) return;
		const task = cleanup;
		busy = 'checklist';
		error = '';
		const res = await call(
			api.POST('/api/tasks/{id}/progress/', {
				params: { path: { id: task.id } },
				body: { items: task.items.map((i) => ({ id: i.id, done: !!ticks[i.id], reading: i.reading })), note: '', complete: true }
			})
		);
		if (!res.ok) {
			error = readError(res.error).message || problem(res) || t('todo.finish_all');
			busy = '';
			return;
		}
		await onchanged();
		busy = '';
		view = 'main';
	}

	// ---- Menu QR -------------------------------------------------------------------------------------------------------
	// The server signs a menu link per table (GET /api/marketing/menu-links/); the code is drawn here, like the
	// "rate your visit" code on the bill.
	const canMenuQr = $derived(app.can('marketing.campaigns.manage') || app.can('resources.setup.manage'));
	const business = $derived(app.session?.tenant.name ?? '');
	const servicesWord = $derived(['salon', 'spa', 'clinic', 'services', 'gym'].includes(app.template));
	let links = $state<{ location: string; list: MenuLink[] } | null>(null);
	let menuUrl = $state('');
	let menuQr = $state('');
	let menuError = $state('');
	let copied = $state<'' | 'yes' | 'no'>('');

	async function openMenuQr() {
		if (!table) return;
		const id = table.id;
		const name = table.name;
		view = 'menu';
		menuError = '';
		copied = '';
		if (!links || links.location !== location) {
			const res = await call(api.GET('/api/marketing/menu-links/', { params: { query: location ? { location } : {} } }));
			if (table?.id !== id) return;
			if (!res.ok || !res.data) {
				menuError = problem(res);
				return;
			}
			links = { location, list: res.data };
		}
		const link = links.list.find((x) => x.kind === 'table' && x.name === name);
		if (!link) {
			menuError = t('guest.qr.missing');
			links = null; // a table added since: look again next time
			return;
		}
		// The server's address for guests (its WEB_URL: the shop's network address now, the real domain when live).
		const url = /^https?:\/\//.test(link.url) ? link.url : `${window.location.origin}${link.url.startsWith('/') ? '' : '/'}${link.url}`;
		const svg = await QRCode.toString(url, { type: 'svg', margin: 0, errorCorrectionLevel: 'M', color: { dark: '#000000', light: '#ffffff' } });
		if (table?.id !== id) return;
		menuUrl = url;
		menuQr = svg;
	}

	async function copyMenu() {
		try {
			await navigator.clipboard.writeText(menuUrl);
			copied = 'yes';
			setTimeout(() => (copied = copied === 'yes' ? '' : copied), 2500);
		} catch {
			copied = 'no';
			await tick();
			(document.getElementById('menu-qr-link') as HTMLInputElement | null)?.select();
		}
	}

	/** The print card lives straight under <body>, so the print styles below can leave out everything else. */
	function toBody(node: HTMLElement) {
		document.body.appendChild(node);
		return { destroy: () => node.remove() };
	}
</script>

{#snippet icon(path: string)}
	<svg viewBox="0 0 20 20" class="size-5 shrink-0 text-ink-2" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={path} /></svg>
{/snippet}

{#snippet qrCard(name: string, print: boolean)}
	<div
		class="flex flex-col items-center text-center {print
			? 'w-[100mm] gap-[5mm] rounded-[6mm] border border-dashed border-ink/40 px-[10mm] py-[12mm]'
			: 'w-full gap-3 rounded-3xl bg-paper px-5 py-6 shadow-sm ring-1 ring-rule'}"
	>
		<p class="max-w-full font-display leading-tight text-balance text-ink {print ? 'text-[26pt]' : 'text-[1.75rem]'}">{business}</p>
		<p class="rounded-full bg-accent-100 px-3.5 py-1 font-bold text-accent-txt [print-color-adjust:exact] {print ? 'text-[14pt]' : 'text-sm'}">{name}</p>
		<div class="aspect-square bg-white [&_svg]:block [&_svg]:size-full {print ? 'w-[62mm]' : 'w-full max-w-52'}">{@html menuQr}</div>
		<p class="font-extrabold text-ink {print ? 'text-[16pt]' : 'text-lg'}">{servicesWord ? t('guest.qr.scan_services') : t('guest.qr.scan')}</p>
	</div>
{/snippet}

{#snippet seatForm(override: boolean)}
	{#if table && usesSeats(table)}
		<div class="flex justify-center rounded-2xl bg-wash py-5"><Seats seats={seatsFor(table.capacity, guests)} tone="info" size="lg" /></div>
		<Stepper bind:value={guests} label={t('floor.how_many')} id="seat-guests" />
	{/if}
	{#if staff.length}
		<Field id="seat-waiter" label={t('floor.waiter_label')} optional={t('common.optional')}>
			<select id="seat-waiter" class="input" bind:value={waiter}>
				<option value="">{t('floor.waiter_you')}</option>
				{#each staff as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
			</select>
		</Field>
	{/if}
	{#if table}
		<Button class="min-h-14 w-full text-base" loading={busy === 'seat'} onclick={() => seat(override)}>
			{override
				? t('floor.override_seat_go')
				: usesSeats(table)
					? t('floor.seat_n', { guests: guestsText(guests) })
					: kindText('floor.action.seat', table.kind)}
		</Button>
	{/if}
{/snippet}

{#snippet picker(kind: 'move' | 'join')}
	{#if table}
		<div>
			<p class="font-bold">{kind === 'move' ? t('floor.move_title') : t('floor.join_title', { name: table.name })}</p>
			<p class="mt-1 text-sm text-slate">{kind === 'move' ? t('floor.move_hint', { name: table.name }) : t('floor.join_hint')}</p>
		</div>
		{#if !freeGroups.length}
			<p class="rounded-2xl bg-wash p-6 text-center text-slate">{t('floor.no_free')}</p>
		{:else}
			{#each freeGroups as fg (fg.g.id ?? 'none')}
				<section class="flex flex-col gap-2">
					{#if freeGroups.length > 1 || fg.g.id}<h3 class="eyebrow">{labelOf(fg.g)}</h3>{/if}
					<ul class="grid grid-cols-2 gap-2">
						{#each fg.tables as x (x.id)}
							<li>
								<button
									type="button"
									class="flex min-h-14 w-full flex-col items-start justify-center gap-0.5 rounded-xl bg-paper px-3 py-2 text-left ring-1 ring-success/30 transition hover:bg-success-100/60 active:scale-[0.98] disabled:opacity-50"
									disabled={!!busy}
									onclick={() => (kind === 'move' ? moveTo(x) : joinWith(x))}
								>
									<span class="font-extrabold">{x.name}</span>
									<span class="text-xs font-semibold text-slate">{t('floor.seats_n', { count: formatNumber(x.capacity) })}</span>
								</button>
							</li>
						{/each}
					</ul>
				</section>
			{/each}
		{/if}
		<Button variant="ghost" class="min-h-11" onclick={() => (view = 'main')}>{t('common.back')}</Button>
	{/if}
{/snippet}

<Sheet bind:open title={table?.name ?? ''}>
	{#if table}
		<div class="flex flex-col gap-5">
			<div class="-mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
				<span class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-bold {pill[table.status]}">
					<span class="size-2 rounded-full bg-current {table.status === 'cleaning' ? 'animate-pulse' : ''}" aria-hidden="true"></span>
					{t(`floor.status.${table.status}`)}
				</span>
				{#if minutes !== null}
					<span class="font-semibold text-slate tabular">{sinceText(table.status, minutes)}</span>
				{/if}
				{#if table.status === 'in_use' && table.waiter_name}<span class="text-slate">{t('floor.served_by', { name: table.waiter_name })}</span>{/if}
			</div>
			{#if past && view === 'main'}
				<p class="-mt-2 text-sm text-slate">
					{t('floor.history', {
						parties: formatNumber(past.bills),
						per_day: formatNumber(past.parties_per_day, 1),
						average: rupees(Math.round(past.average_bill_paise / 100) * 100),
						guests: formatNumber(past.guests)
					})}
				</p>
			{/if}

			{#if error}<Notice kind="danger">{error}</Notice>{/if}

			{#if view === 'menu'}
				<div>
					<p class="font-bold">{t('guest.qr.title', { name: table.name })}</p>
					<p class="mt-1 text-sm text-slate">{t('guest.qr.intro')}</p>
				</div>
				{#if menuError}
					<Notice kind="danger">{menuError}</Notice>
					<Button variant="secondary" class="min-h-11" onclick={openMenuQr}>{t('common.retry')}</Button>
				{:else if !menuQr}
					<div class="flex flex-col items-center gap-3 rounded-3xl bg-wash p-10 text-sm text-slate" role="status">
						<span class="size-6 animate-spin rounded-full border-2 border-slate border-r-transparent" aria-hidden="true"></span>
						{t('guest.qr.loading')}
					</div>
				{:else}
					<div class="rounded-3xl bg-wash p-4">{@render qrCard(table.name, false)}</div>
					<div class="flex flex-col gap-1.5">
						<div class="grid grid-cols-2 gap-2">
							<Button class="min-h-12 w-full" onclick={() => window.print()}>
								<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"
									><path d="M5.5 7V3h9v4M5.5 14H4a1.5 1.5 0 0 1-1.5-1.5v-4A1.5 1.5 0 0 1 4 7h12a1.5 1.5 0 0 1 1.5 1.5v4A1.5 1.5 0 0 1 16 14h-1.5" /><path d="M5.5 11.5h9V17h-9z" /></svg
								>
								{t('guest.qr.print')}
							</Button>
							<Button variant="secondary" class="min-h-12 w-full" onclick={copyMenu}>
								{#if copied === 'yes'}
									<svg viewBox="0 0 20 20" class="size-4 text-success" fill="currentColor" aria-hidden="true"><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg>
									{t('guest.qr.copied')}
								{:else}
									<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2" /><path d="M13 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2" /></svg>
									{t('guest.qr.copy')}
								{/if}
							</Button>
						</div>
						<p class="text-sm text-slate">{t('guest.qr.print_hint')}</p>
					</div>
					{#if copied === 'no'}
						<div class="flex flex-col gap-1.5">
							<p class="text-sm text-slate">{t('guest.qr.copy_failed')}</p>
							<input id="menu-qr-link" class="input text-sm" readonly aria-label={t('guest.qr.link_label')} value={menuUrl} onfocus={(e) => e.currentTarget.select()} />
						</div>
					{/if}
					<a
						href={menuUrl}
						target="_blank"
						rel="noopener noreferrer"
						class="inline-flex min-h-11 items-center justify-center gap-1.5 self-center text-sm font-semibold text-ink-2 underline underline-offset-4 hover:text-ink"
					>
						{t('guest.qr.open')}
						<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
							><path d="M8 4H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-3M11 3h6v6M17 3l-8 8" /></svg
						>
					</a>
					<!-- What the printer gets: the card alone (see the print styles at the end). -->
					<div class="contents">
						<div use:toBody class="menu-qr-print hidden justify-center print:flex">{@render qrCard(table.name, true)}</div>
					</div>
				{/if}
				<Button variant="ghost" class="min-h-11" onclick={() => (view = 'main')}>{t('common.back')}</Button>
			{:else if view === 'seated'}
				<Notice kind="success">{t('floor.seated_done', { name: table.name, guests: guestsText(seated) })}</Notice>
				{#if canSell}
					<Button href="/app/sell?table={table.id}&guests={seated}" class="min-h-14 w-full text-base">{kindText('floor.take_order', table.kind)}</Button>
				{/if}
				<Button variant="secondary" class="min-h-12 w-full" onclick={() => (open = false)}>{t('floor.done')}</Button>
			{:else if view === 'override'}
				<Notice kind="warning">{t('floor.override_note')}</Notice>
				{@render seatForm(true)}
				<Button variant="ghost" class="min-h-11" onclick={() => (view = 'main')}>{t('common.back')}</Button>
			{:else if view === 'guests'}
				<div class="flex justify-center rounded-2xl bg-wash py-5"><Seats seats={seatsFor(seatsHere, guests)} tone="info" size="lg" /></div>
				<Stepper bind:value={guests} label={t('floor.how_many')} id="change-guests" />
				<Button class="min-h-14 w-full text-base" loading={busy === 'guests'} onclick={saveGuests}>{t('common.save')}</Button>
				<Button variant="ghost" class="min-h-11" onclick={() => (view = 'main')}>{t('common.back')}</Button>
			{:else if view === 'move' || view === 'join'}
				{@render picker(view)}
			{:else if view === 'left'}
				{#if table.bill}
					<Notice kind="warning">{t('floor.left_bill', { amount: rupees(table.bill.total_paise) })}</Notice>
					{#if canSell}<Button href="/app/sell?order={table.bill.order}" class="min-h-14 w-full text-base">{t('floor.take_payment')}</Button>{/if}
				{/if}
				<Button variant="secondary" class="min-h-12 w-full" loading={busy === 'needs_cleaning'} onclick={() => transition('needs_cleaning')}>{t('floor.left_yes')}</Button>
				<Button variant="ghost" class="min-h-11" onclick={() => (view = 'main')}>{t('common.back')}</Button>
			{:else if view === 'checklist' && cleanup}
				<p class="text-slate">{t('floor.confirm_intro')}</p>
				<ul class="flex flex-col gap-2">
					{#each cleanup.items as item (item.id)}
						<li>
							<label class="flex min-h-12 items-center gap-3 rounded-xl bg-wash p-3 font-semibold"
								><input type="checkbox" class="size-5 accent-ink" bind:checked={ticks[item.id]} />{item.text}</label
							>
						</li>
					{/each}
				</ul>
				<Button class="min-h-14 w-full text-base" disabled={!Object.values(ticks).every(Boolean)} loading={busy === 'checklist'} onclick={confirmClean}>{t('floor.action.ready')}</Button>
				<Button variant="ghost" class="min-h-11" onclick={() => (view = 'main')}>{t('common.back')}</Button>
			{:else if table.status === 'ready'}
				{@render seatForm(false)}
				<Button variant="ghost" class="min-h-11" loading={busy === 'needs_cleaning'} onclick={() => transition('needs_cleaning')}>{t('floor.action.spill')}</Button>
			{:else if waiting}
				{#if table.cleaning_overdue}<Notice kind="danger">{t('floor.overdue')}</Notice>{/if}
				<p class="text-slate">{t('floor.cleaning_intro')}</p>
				{#if table.status === 'needs_cleaning'}
					<Button variant="secondary" class="min-h-14 w-full text-base" loading={busy === 'cleaning'} onclick={() => transition('cleaning')}>{t('floor.action.clean')}</Button>
				{/if}
				<Button class="min-h-14 w-full text-base" loading={busy === 'ready'} onclick={askReady}>{t('floor.action.ready')}</Button>
				{#if canOverride}
					<button type="button" class="min-h-11 text-sm font-semibold text-slate underline underline-offset-4 hover:text-ink" onclick={() => (view = 'override')}>
						{t('floor.override_seat')}
					</button>
				{/if}
			{:else if table.joined_to}
				<!-- pushed together with another table: the party and the bill live there -->
				<Notice kind="info">{t('floor.joined_note', { name: table.joined_to_name })}</Notice>
				{#if usesSeats(table)}<div class="flex justify-center rounded-2xl bg-wash py-5"><Seats seats={table.seats} tone="info" size="lg" /></div>{/if}
				<Button class="min-h-14 w-full text-base" onclick={() => table?.joined_to && onopen(table.joined_to)}>{t('floor.open_main', { name: table.joined_to_name })}</Button>
				<Button variant="secondary" class="min-h-12 w-full" loading={busy === `unjoin-${table.id}`} onclick={() => table && unjoin(table.id)}>
					{t('floor.separate', { name: table.joined_to_name })}
				</Button>
			{:else}
				<!-- in use: the party is here, spilling over onto any table pushed together with this one -->
				{#if usesSeats(table)}
					<div class="flex flex-wrap items-end justify-center gap-x-6 gap-y-4 rounded-2xl bg-wash px-3 py-5">
						{#each [table, ...joinedHere] as x (x.id)}
							<figure class="flex flex-col items-center gap-2">
								<Seats seats={x.seats} tone="info" size="lg" />
								{#if joinedHere.length}<figcaption class="text-xs font-bold text-slate">{x.name}</figcaption>{/if}
							</figure>
						{/each}
					</div>
				{/if}
				<dl class="grid grid-cols-2 gap-2 text-sm">
					<div class="rounded-xl bg-wash px-3 py-2.5">
						<dt class="eyebrow">{t('floor.fact.guests')}</dt>
						<dd class="mt-1 text-lg font-extrabold tabular">{formatNumber(table.guests)}</dd>
					</div>
					<div class="rounded-xl bg-wash px-3 py-2.5">
						<dt class="eyebrow">{t('floor.fact.bill')}</dt>
						<dd class="mt-1 text-lg font-extrabold tabular">
							{#if table.bill}{rupees(table.bill.total_paise)}{#if table.bill.bills > 1}<span class="ml-1 text-xs font-bold text-slate">{t('floor.bills', { count: formatNumber(table.bill.bills) })}</span>{/if}{:else}<span class="text-base font-bold text-slate">{t('floor.no_bill')}</span>{/if}
						</dd>
					</div>
				</dl>
				{#if joinedHere.length}
					<ul class="flex flex-col gap-2">
						{#each joinedHere as j (j.id)}
							<li class="flex items-center justify-between gap-3 rounded-xl bg-info-100 px-3 py-2 text-sm text-info">
								<span class="font-bold">{t('floor.with', { names: j.name })}</span>
								<Button variant="secondary" class="min-h-11" loading={busy === `unjoin-${j.id}`} onclick={() => unjoin(j.id)}>{t('floor.separate_one', { name: j.name })}</Button>
							</li>
						{/each}
					</ul>
				{/if}
				{#if canSell}
					<Button href={sellHref} class="min-h-14 w-full text-base">{table.bill ? kindText('floor.add_items', table.kind) : kindText('floor.take_order', table.kind)}</Button>
				{/if}
				<div class="grid grid-cols-2 gap-2">
					{#if usesSeats(table)}
						<button type="button" class={tile} onclick={() => ((guests = table?.guests || 2), (view = 'guests'))}>
							{@render icon('M7 8.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM2.5 16c0-2.5 2-4.5 4.5-4.5s4.5 2 4.5 4.5M13.5 9.5a2 2 0 1 0 0-4M14.5 11.6c1.8.4 3 2 3 4.1')}
							{t('floor.change_guests')}
						</button>
					{/if}
					<button type="button" class={tile} onclick={() => (view = 'move')}>
						{@render icon('M3 10h12M11 6l4 4-4 4')}
						{t('floor.move')}
					</button>
					{#if usesSeats(table)}
						<button type="button" class={tile} onclick={() => (view = 'join')}>
							{@render icon('M8.5 11.5a3 3 0 0 0 4.2 0l2.6-2.6a3 3 0 0 0-4.2-4.2l-.9.9M11.5 8.5a3 3 0 0 0-4.2 0l-2.6 2.6a3 3 0 0 0 4.2 4.2l.9-.9')}
							{t('floor.join')}
						</button>
					{/if}
					<button
						type="button"
						class={tile}
						disabled={busy === 'needs_cleaning'}
						onclick={() => (table?.bill ? (view = 'left') : transition('needs_cleaning'))}
					>
						{@render icon('M8 4H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3M13 13l3-3-3-3M16 10H8')}
						{kindText('floor.action.finish', table.kind)}
					</button>
				</div>
			{/if}

			{#if view === 'main' && canMenuQr}
				<button type="button" class="{tile} justify-center" onclick={openMenuQr}>
					{@render icon('M3 3h5v5H3zM12 3h5v5h-5zM3 12h5v5H3zM12 12h2v2h-2zM15.5 15.5H17V17h-1.5zM12 17h1M17 12v1.5')}
					{t('guest.qr.action')}
				</button>
			{/if}
		</div>
	{/if}
</Sheet>

<style>
	/* Printing the Menu QR: the card alone, centred on an A4 sheet, instead of the till's 80 mm receipt. */
	@media print {
		:global(body:has(> .menu-qr-print) > :not(.menu-qr-print)) {
			display: none !important;
		}
		:global(.menu-qr-print),
		:global(.menu-qr-print *) {
			visibility: visible !important;
		}
		:global(.menu-qr-print) {
			page: menu-qr;
			padding-top: 20mm;
		}
	}
	@page menu-qr {
		size: A4 portrait;
		margin: 12mm;
	}
</style>
