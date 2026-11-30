<script lang="ts">
	// Kitchen display: tickets (KOT) sent from the bill screen move New -> Preparing -> Ready -> Served.
	// Refreshes every 5 seconds and beeps when a new ticket arrives (once someone has tapped the screen, as browsers
	// only allow sound after a tap).
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { modeLabel } from '#lib/receipt/modes.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	type Ticket = components['schemas']['TicketOut'];
	type Stage = 'new' | 'preparing' | 'ready';
	type Extras = { modifiers?: { name: string }[]; combo?: { name: string; qty: string | number; choice?: string }[] };
	/**
	 * One ticket line; a negative quantity is a cancellation of something sent earlier, with the reason the server
	 * kept for it ("Out of stock").
	 */
	type Row = { key: string; name: string; qty: number | string; note?: string; extras?: Extras; cancel_reason?: string };
	type Variant = 'primary' | 'accent';

	const STAGES: Stage[] = ['new', 'preparing', 'ready'];
	// The app's buttons: start = accent, ready = primary, served = primary in the success colour.
	const NEXT: Record<Stage, { label: string; variant: Variant; extra: string }> = {
		new: { label: 'kitchen.action.start', variant: 'accent', extra: '' },
		preparing: { label: 'kitchen.action.ready', variant: 'primary', extra: '' },
		ready: { label: 'kitchen.action.served', variant: 'primary', extra: '!bg-success hover:!opacity-90' }
	};
	const PREV: Record<Stage, Stage | null> = { new: null, preparing: 'new', ready: 'preparing' };
	// Same chip tones as the rest of the app (Attendance, Orders).
	const STAGE_CHIP: Record<Stage, string> = {
		new: 'bg-accent-100 text-accent-txt ring-accent-200',
		preparing: 'bg-warning-100 text-warning ring-warning/30',
		ready: 'bg-success-100 text-success ring-success/30'
	};
	// The server sends the reason in words; show it in the screen's language when we know it.
	const CANCEL_CODES: Record<string, string> = {
		'Customer changed their mind': 'changed_mind',
		'Out of stock': 'out_of_stock',
		'Punched in by mistake': 'punched_wrong',
		'Took too long': 'took_too_long'
	};
	const cancelText = (reason: string) => (CANCEL_CODES[reason] ? t(`cancel.${CANCEL_CODES[reason]}`) : reason);
	const LOCATION_KEY = 'eq.kitchen.location';
	const SOUND_KEY = 'eq.kitchen.sound';
	const POLL_MS = 5000;
	// The server reads this on every ticket call; the schema only lists it for the list call.
	const SERVED_TOO = { include_served: '1' } as unknown as never;

	const allowed = $derived(app.can('tables.kitchen.use') || app.can('sales.checkout.use'));
	const title = $derived(
		navLabel(app.session?.nav.flatMap((g) => g.items).find((i) => i.key === 'kitchen') ?? { key: 'kitchen', label: t('nav.kitchen') }, app.template)
	);

	// ---- location ------------------------------------------------------------------------------------------------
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
		return list.find((l) => l.id === saved)?.id ?? list[0]?.id ?? '';
	}

	function chooseLocation(id: string) {
		if (id === locationId) return;
		locationId = id;
		try {
			localStorage.setItem(LOCATION_KEY, id);
		} catch {
			// per-device convenience only
		}
		tickets = [];
		loaded = false;
		seen = new Set();
		primed = false;
		load();
	}

	// ---- tickets ---------------------------------------------------------------------------------------------------
	let tickets = $state<Ticket[]>([]);
	let loaded = $state(false);
	let failure = $state('');
	let offline = $state(false);
	let updatedAt = $state<number | null>(null);
	let now = $state(Date.now());
	let announce = $state('');
	let tab = $state<Stage>('new');
	let skew = 0; // server clock minus this device's clock
	let seen = new Set<string>();
	let primed = false; // the first load of a location never beeps for tickets already waiting
	let inFlight = false;
	let edits = 0; // a refresh that started before a tap must not undo it on screen

	const byStage = $derived(Object.fromEntries(STAGES.map((s) => [s, tickets.filter((tk) => (tk.status ?? 'new') === s)])) as Record<Stage, Ticket[]>);

	async function load() {
		const loc = locationId;
		if (!loc || inFlight || !allowed) return;
		inFlight = true;
		const version = edits;
		try {
			const { data, error, response } = await api.GET('/api/kitchen/tickets/', { params: { query: { location: loc } } });
			if (loc !== locationId || version !== edits) return;
			if (!response.ok || !data) {
				failure = response.status === 403 ? t('kitchen.no_permission') : readError(error).message || t('common.error');
				return;
			}
			failure = '';
			offline = false;
			const date = Date.parse(response.headers.get('Date') ?? '');
			if (!Number.isNaN(date)) skew = date - Date.now();
			const fresh = data.filter((tk) => !seen.has(tk.id) && (tk.status ?? 'new') === 'new');
			for (const tk of data) seen.add(tk.id);
			if (primed && fresh.length) {
				beep();
				announce = fresh
					.map((tk) => (tk.token ? t('kitchen.new_ticket_token', { number: tk.number, token: tk.token }) : t('kitchen.new_ticket', { number: tk.number })))
					.join('. ');
			}
			primed = true;
			tickets = data;
			loaded = true;
			updatedAt = Date.now();
		} catch {
			if (loc === locationId) offline = true;
		} finally {
			inFlight = false;
			if (loc !== locationId) load();
		}
	}

	// ---- moving tickets ------------------------------------------------------------------------------------------
	let pending = $state<string | null>(null);
	let actionError = $state('');
	let undo = $state<Ticket | null>(null);
	let undoTimer: ReturnType<typeof setTimeout> | undefined;

	function place(tk: Ticket) {
		edits++;
		seen.add(tk.id);
		const rest = tickets.filter((x) => x.id !== tk.id);
		tickets = tk.status === 'served' ? rest : [...rest, tk].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
		if (tk.status !== 'served') served = served.filter((x) => x.id !== tk.id);
	}

	async function move(tk: Ticket, back = false) {
		if (pending) return;
		pending = tk.id;
		actionError = '';
		const path = { id: tk.id };
		try {
			// Served tickets are hidden unless asked for, so bringing one back has to ask for them too.
			const { data, error, response } = back
				? await api.POST('/api/kitchen/tickets/{id}/back/', { params: { path, query: SERVED_TOO } })
				: await api.POST('/api/kitchen/tickets/{id}/advance/', { params: { path } });
			if (!response.ok || !data) {
				actionError = readError(error).message || t('common.error');
				return;
			}
			place(data);
			if (data.status === 'served') {
				undo = data;
				clearTimeout(undoTimer);
				undoTimer = setTimeout(() => (undo = null), 8000);
			} else if (undo?.id === data.id) {
				undo = null;
			}
		} catch {
			actionError = t('kitchen.offline');
		} finally {
			pending = null;
		}
	}

	// ---- served recently (to bring one back) ---------------------------------------------------------------------
	let servedOpen = $state(false);
	let served = $state<Ticket[]>([]);
	let servedLoading = $state(false);

	async function openServed() {
		servedOpen = true;
		servedLoading = true;
		try {
			const { data } = await api.GET('/api/kitchen/tickets/', { params: { query: { location: locationId, include_served: true } } });
			const at = (tk: Ticket) => Date.parse(tk.served_at ?? tk.created_at);
			served = (data ?? [])
				.filter((tk) => tk.status === 'served')
				.sort((a, b) => at(b) - at(a))
				.slice(0, 40);
		} catch {
			served = [];
		} finally {
			servedLoading = false;
		}
	}

	// ---- sound -----------------------------------------------------------------------------------------------------
	let soundOn = $state(readSound());
	let unlocked = $state(false);
	let audio: AudioContext | null = null;

	function readSound(): boolean {
		try {
			return localStorage.getItem(SOUND_KEY) !== '0';
		} catch {
			return true;
		}
	}

	/** Browsers only allow sound after a tap or key press; the first one on this screen turns it on. */
	function unlock() {
		try {
			if (!audio) {
				const Context = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
				if (!Context) return;
				audio = new Context();
				audio.onstatechange = () => (unlocked = audio?.state === 'running');
			}
			if (audio.state === 'running') unlocked = true;
			else audio.resume().catch(() => {});
		} catch {
			audio = null;
		}
	}

	/** Two short rising tones. */
	function beep() {
		const ctx = audio;
		if (!soundOn || !ctx || ctx.state !== 'running') return;
		const start = ctx.currentTime + 0.02;
		for (const [at, hz] of [
			[0, 880],
			[0.2, 1320]
		]) {
			const osc = ctx.createOscillator();
			const gain = ctx.createGain();
			osc.type = 'sine';
			osc.frequency.value = hz;
			gain.gain.setValueAtTime(0.0001, start + at);
			gain.gain.exponentialRampToValueAtTime(0.35, start + at + 0.02);
			gain.gain.exponentialRampToValueAtTime(0.0001, start + at + 0.18);
			osc.connect(gain).connect(ctx.destination);
			osc.start(start + at);
			osc.stop(start + at + 0.2);
		}
	}

	function toggleSound() {
		soundOn = !soundOn;
		try {
			localStorage.setItem(SOUND_KEY, soundOn ? '1' : '0');
		} catch {
			// per-device convenience only
		}
		if (!soundOn) return;
		unlock();
		audio
			?.resume()
			.then(beep)
			.catch(() => {});
	}

	// ---- full screen -----------------------------------------------------------------------------------------------
	let boardEl = $state<HTMLElement | null>(null);
	let full = $state(false);
	const canFull = typeof document !== 'undefined' && !!document.fullscreenEnabled;

	function toggleFull() {
		if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
		else boardEl?.requestFullscreen().catch(() => {});
	}

	onMount(() => {
		load();
		const poll = setInterval(() => {
			if (!document.hidden) load();
		}, POLL_MS);
		const clock = setInterval(() => (now = Date.now()), POLL_MS);
		const onVisible = () => {
			if (!document.hidden) {
				now = Date.now();
				load();
			}
		};
		const onFull = () => (full = !!document.fullscreenElement);
		document.addEventListener('visibilitychange', onVisible);
		document.addEventListener('fullscreenchange', onFull);
		return () => {
			clearInterval(poll);
			clearInterval(clock);
			clearTimeout(undoTimer);
			document.removeEventListener('visibilitychange', onVisible);
			document.removeEventListener('fullscreenchange', onFull);
			audio?.close().catch(() => {});
		};
	});

	// ---- display helpers -------------------------------------------------------------------------------------------
	const rows = (tk: Ticket): Row[] => (Array.isArray(tk.lines) ? (tk.lines as Row[]) : []);
	const ageOf = (tk: Ticket) => Math.max(0, Math.floor((now + skew - Date.parse(tk.created_at)) / 60_000));
	function ageText(minutes: number): string {
		if (minutes < 1) return t('kitchen.just_now');
		if (minutes < 60) return t('kitchen.minutes', { n: formatNumber(minutes) });
		return t('kitchen.hours', { h: formatNumber(Math.floor(minutes / 60)), m: formatNumber(minutes % 60) });
	}
	const ageStyle = (minutes: number) =>
		minutes >= 15 ? 'bg-danger-100 text-danger ring-danger/30' : minutes >= 10 ? 'bg-warning-100 text-warning ring-warning/30' : 'bg-wash text-ink-2 ring-rule';
	const timeOf = (iso: string | null | undefined) => (iso ? new Intl.DateTimeFormat(i18n.locale, { timeStyle: 'short' }).format(new Date(iso)) : '');

	function where(tk: Ticket): string {
		const parts = [tk.resource_name, tk.customer_name].filter(Boolean);
		if (parts.length) return parts.join(' · ');
		if (tk.bill) return t('kitchen.bill', { bill: tk.bill });
		// Takeaway or delivery already says where it goes (the chip above); "Counter" only for counter orders.
		return !tk.mode || tk.mode === 'counter' ? t('kitchen.counter') : '';
	}

	/** Takeaway and delivery stand out: they leave in a bag, not on a plate. */
	const MODE_STYLE: Record<string, string> = {
		takeaway: 'bg-warning-100 text-warning',
		delivery: 'bg-info-100 text-info',
		dine_in: 'bg-success-100 text-success',
		on_site: 'bg-info-100 text-info'
	};
	const modeStyle = (mode: string) => MODE_STYLE[mode] ?? 'bg-surface text-ink-2';
	// Header controls: the app's secondary button look, with a pressed state for toggles.
	const control = (on: boolean) =>
		`inline-flex min-h-10 items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-bold whitespace-nowrap transition ${
			on ? 'bg-ink text-paper hover:bg-ink-2' : 'bg-paper text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2)] hover:bg-accent-100'
		}`;

	/** The server's line name carries the add-ons ("Filter coffee + Oat milk"); show them on their own, smaller. */
	function split(row: Row): { name: string; addOns: string } {
		const names = (row.extras?.modifiers ?? []).map((m) => m.name);
		if (!names.length) return { name: row.name, addOns: '' };
		const suffix = ` + ${names.join(', ')}`;
		return { name: row.name.endsWith(suffix) ? row.name.slice(0, -suffix.length) : row.name, addOns: names.join(', ') };
	}

</script>

<svelte:window onpointerdown={unlock} onpointerup={unlock} onkeydown={unlock} />

{#snippet card(tk: Ticket, stage: Stage)}
	{@const minutes = ageOf(tk)}
	{@const prev = PREV[stage]}
	<li class="overflow-hidden rounded-2xl bg-paper ring-1 ring-rule">
		<div class="flex items-center justify-between gap-3 border-b border-rule px-4 py-3">
			<h3 class="text-2xl font-extrabold tabular">{t('kitchen.kot', { number: tk.number })}</h3>
			<p class="rounded-full px-3 py-1 text-base font-extrabold whitespace-nowrap tabular ring-1 {ageStyle(minutes)}">
				<span class="sr-only">{t('kitchen.age_label', { age: ageText(minutes) })}</span><span aria-hidden="true">{ageText(minutes)}</span>
			</p>
		</div>
		<div class="flex items-start justify-between gap-3 px-4 pt-3">
			<div class="min-w-0">
				{#if tk.mode}
					<p class="mb-1.5 inline-block rounded-full px-2.5 py-0.5 text-sm font-bold {modeStyle(tk.mode)}">{modeLabel(tk.mode)}</p>
				{/if}
				{#if where(tk)}<p class="text-lg leading-snug font-extrabold break-words">{where(tk)}</p>{/if}
				<p class="text-sm text-slate tabular">{t('kitchen.sent_at', { time: timeOf(tk.created_at) })}</p>
			</div>
			{#if tk.token}
				<p class="shrink-0 rounded-xl bg-paper px-3 py-1.5 text-center text-ink ring-2 ring-ink">
					<span class="block text-xs font-bold tracking-widest uppercase">{t('kitchen.token_label')}</span>
					<span class="block text-4xl leading-none font-extrabold tabular">{tk.token}</span>
				</p>
			{/if}
		</div>
		<ul class="flex flex-col gap-2 px-4 py-3">
			{#each rows(tk) as row (row.key)}
				{@const qty = Number(row.qty)}
				{@const cancelled = qty < 0}
				{@const parts = split(row)}
				<li class={cancelled ? '-mx-2 rounded-xl bg-danger-100 px-2 py-1.5 text-danger' : ''}>
					<p class="flex items-start gap-2 text-xl leading-snug font-bold">
						<span class="min-w-9 shrink-0 tabular">{formatNumber(Math.abs(qty), 3)} ×</span>
						<span class="min-w-0 break-words {cancelled ? 'line-through decoration-2' : ''}">{parts.name}</span>
						{#if cancelled}
							<span class="mt-0.5 ml-auto shrink-0 rounded-full bg-danger px-2 py-0.5 text-xs font-extrabold tracking-wide text-paper uppercase">{t('kitchen.cancel')}</span>
						{/if}
					</p>
					{#if cancelled && row.cancel_reason}<p class="pl-11 text-base font-bold">{t('kitchen.cancel_why', { reason: cancelText(row.cancel_reason) })}</p>{/if}
					{#if parts.addOns}<p class="pl-11 text-base font-semibold {cancelled ? 'line-through' : 'text-ink-2'}">+ {parts.addOns}</p>{/if}
					{#each row.extras?.combo ?? [] as part, i (i)}
						<p class="pl-11 text-base {cancelled ? 'line-through' : 'text-ink-2'}">
							{#if part.choice}<span class="font-semibold">{part.choice}:</span> {part.name}{:else}{formatNumber(part.qty, 3)} × {part.name}{/if}
						</p>
					{/each}
					{#if row.note}<p class="pl-11 text-base font-bold {cancelled ? '' : 'text-warning'}">{t('kitchen.note', { note: row.note })}</p>{/if}
				</li>
			{/each}
		</ul>
		<div class="flex gap-2 border-t border-rule p-3">
			{#if prev}
				<Button variant="secondary" class="min-h-12" disabled={!!pending} onclick={() => move(tk, true)}>
					<span aria-hidden="true">{t('kitchen.action.back')}</span><span class="sr-only">{t('kitchen.back_to', { number: tk.number, column: t(`kitchen.col.${prev}`) })}</span>
				</Button>
			{/if}
			<Button variant={NEXT[stage].variant} class="min-h-12 flex-1 text-lg {NEXT[stage].extra}" disabled={!!pending} loading={pending === tk.id} onclick={() => move(tk)}>
				{t(NEXT[stage].label)}
			</Button>
		</div>
	</li>
{/snippet}

{#if !allowed}
	<Notice kind="warning">{t('kitchen.no_permission')}</Notice>
{:else if !locationId}
	<Notice kind="warning">{t('kitchen.no_location')}</Notice>
{:else}
	<section
		bind:this={boardEl}
		class="flex flex-col gap-4 [&:fullscreen]:overflow-y-auto [&:fullscreen]:bg-wash [&:fullscreen]:p-6 [&:fullscreen]:text-[1.0625rem]"
		aria-labelledby="kitchen-title"
	>
		<header class="flex flex-wrap items-end justify-between gap-4">
			<div class="max-w-2xl min-w-0">
				<p class="eyebrow mb-2 truncate">{app.session?.tenant.name}{locations.length > 1 && locationName ? ` · ${locationName}` : ''}</p>
				<h1 id="kitchen-title" class="text-3xl font-extrabold sm:text-4xl">{title}</h1>
			</div>
			<div class="flex flex-wrap items-center gap-2">
				{#if locations.length > 1}
					<label class="sr-only" for="kitchen-location">{t('kitchen.location')}</label>
					<select id="kitchen-location" class="input min-h-10 w-auto max-w-[12rem] py-2 text-sm font-bold" value={locationId} onchange={(e) => chooseLocation(e.currentTarget.value)}>
						{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
					</select>
				{/if}
				<button type="button" class={control(false)} aria-pressed={soundOn} onclick={toggleSound}>
					<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true">
						{#if soundOn}
							<path
								d="M10.5 3.75a.75.75 0 0 0-1.26-.55L5.6 6.5H3.75A1.75 1.75 0 0 0 2 8.25v3.5c0 .97.78 1.75 1.75 1.75H5.6l3.64 3.3a.75.75 0 0 0 1.26-.55V3.75ZM13.7 6.1a.75.75 0 0 1 1.06 0 5.5 5.5 0 0 1 0 7.8.75.75 0 1 1-1.06-1.06 4 4 0 0 0 0-5.68.75.75 0 0 1 0-1.06Z"
							/>
						{:else}
							<path
								d="M10.5 3.75a.75.75 0 0 0-1.26-.55L5.6 6.5H3.75A1.75 1.75 0 0 0 2 8.25v3.5c0 .97.78 1.75 1.75 1.75H5.6l3.64 3.3a.75.75 0 0 0 1.26-.55V3.75ZM13.28 7.22a.75.75 0 1 0-1.06 1.06L13.94 10l-1.72 1.72a.75.75 0 1 0 1.06 1.06L15 11.06l1.72 1.72a.75.75 0 1 0 1.06-1.06L16.06 10l1.72-1.72a.75.75 0 0 0-1.06-1.06L15 8.94l-1.72-1.72Z"
							/>
						{/if}
					</svg>
					{soundOn ? t('kitchen.sound_on') : t('kitchen.sound_off')}
				</button>
				<Button variant="secondary" onclick={openServed}>{t('kitchen.served_button')}</Button>
				{#if canFull}
					<button type="button" class={control(full)} aria-pressed={full} onclick={toggleFull}>{full ? t('kitchen.exit_full_screen') : t('kitchen.full_screen')}</button>
				{/if}
			</div>
		</header>

		{#if soundOn && !unlocked}<p class="text-sm text-slate">{t('kitchen.sound_hint')}</p>{/if}
		{#if failure}<Notice kind="danger">{failure}</Notice>{/if}
		{#if actionError}<Notice kind="danger">{actionError}</Notice>{/if}
		{#if offline}<Notice kind="warning">{t('kitchen.offline')}</Notice>{/if}
		<p class="sr-only" aria-live="assertive">{announce}</p>

		<!-- phones: one stage at a time -->
		<div class="grid grid-cols-3 gap-1 rounded-xl bg-surface p-1 md:hidden" role="tablist" aria-label={t('kitchen.columns')}>
			{#each STAGES as s (s)}
				<button
					type="button"
					role="tab"
					aria-selected={tab === s}
					aria-controls="kitchen-{s}"
					class="flex min-h-11 items-center justify-center gap-1.5 rounded-lg px-2 text-sm font-bold transition {tab === s ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
					onclick={() => (tab = s)}
				>
					{t(`kitchen.col.${s}`)}
					<span class="grid min-w-6 place-items-center rounded-full px-1.5 text-xs tabular ring-1 {STAGE_CHIP[s]}">{byStage[s].length}</span>
				</button>
			{/each}
		</div>

		<div class="grid flex-1 items-start gap-4 md:grid-cols-3">
			{#each STAGES as s (s)}
				<section id="kitchen-{s}" class="{tab === s ? 'flex' : 'hidden'} min-w-0 flex-col gap-3 md:flex" aria-labelledby="kitchen-col-{s}">
					<h2 id="kitchen-col-{s}" class="sr-only md:not-sr-only">
						<span class="inline-flex min-h-11 items-center gap-2 rounded-full px-4 py-1.5 text-sm font-bold ring-1 {STAGE_CHIP[s]}">
							<span class="text-lg leading-none tabular">{formatNumber(byStage[s].length)}</span>
							<span>{t(`kitchen.col.${s}`)}</span>
						</span>
					</h2>
					{#if !loaded && !failure}
						<div class="h-40 animate-pulse rounded-2xl bg-surface" aria-hidden="true"></div>
					{:else if !byStage[s].length}
						<p class="rounded-2xl bg-paper px-4 py-8 text-center text-slate ring-1 ring-rule">{t(`kitchen.empty.${s}`)}</p>
					{:else}
						<ul class="flex flex-col gap-3">
							{#each byStage[s] as tk (tk.id)}{@render card(tk, s)}{/each}
						</ul>
					{/if}
				</section>
			{/each}
		</div>

		{#if updatedAt && !offline}
			<p class="text-xs text-slate">{t('kitchen.updated', { time: new Intl.DateTimeFormat(i18n.locale, { timeStyle: 'medium' }).format(updatedAt) })}</p>
		{/if}

		{#if undo}
			<div class="fixed inset-x-4 bottom-4 z-30 mx-auto flex max-w-md items-center justify-between gap-3 rounded-2xl bg-paper px-4 py-3 text-ink shadow-lg ring-1 ring-rule" role="status">
				<span class="font-bold">{t('kitchen.served_toast', { number: undo.number })}</span>
				<Button variant="ghost" disabled={!!pending} onclick={() => undo && move(undo, true)}>{t('kitchen.undo')}</Button>
			</div>
		{/if}

		<!-- inside the board so it shows in full screen too -->
		<Sheet bind:open={servedOpen} title={t('kitchen.served_title')}>
			<div class="flex flex-col gap-3">
				<p class="text-sm text-slate">{t('kitchen.served_intro')}</p>
				{#if servedLoading && !served.length}
					<p class="text-slate">{t('common.loading')}</p>
				{:else if !served.length}
					<p class="rounded-2xl bg-wash p-6 text-center text-slate">{t('kitchen.served_empty')}</p>
				{:else}
					<ul class="flex flex-col gap-2">
						{#each served as tk (tk.id)}
							<li class="flex items-center justify-between gap-3 rounded-xl bg-wash p-3">
								<span class="min-w-0">
									<span class="block font-extrabold">
										{t('kitchen.kot', { number: tk.number })}{tk.token ? ` · ${t('kitchen.token', { token: tk.token })}` : ''} ·
										<span class="font-semibold">{[tk.mode && tk.mode !== 'counter' ? modeLabel(tk.mode) : '', where(tk)].filter(Boolean).join(' · ')}</span>
									</span>
									<span class="block truncate text-sm text-slate">
										{t('kitchen.served_at', { time: timeOf(tk.served_at ?? tk.created_at) })} · {rows(tk)
											.map((r) => `${formatNumber(Number(r.qty), 3)} × ${split(r).name}`)
											.join(', ')}
									</span>
								</span>
								<Button variant="secondary" class="shrink-0" disabled={!!pending} onclick={() => move(tk, true)}>{t('kitchen.bring_back')}</Button>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
		</Sheet>
	</section>
{/if}
