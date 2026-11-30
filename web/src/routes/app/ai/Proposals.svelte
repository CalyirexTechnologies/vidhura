<script lang="ts">
	import { onMount } from 'svelte';
	import type { Proposal } from '#lib/ai/shared.ts';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { formatDateTime, formatNumber, percent, rupees } from '#lib/format.ts';
	import { has, i18n, t } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	// Open proposals are shared with the chat: an answer can bring new ones.
	let { open = $bindable([]) }: { open?: Proposal[] } = $props();

	type Action = 'apply' | 'undo' | 'dismiss';
	type Row = { key: string; label: string; value: string };

	let applied = $state<Proposal[]>([]);
	let loading = $state(true);
	let loadError = $state('');
	let finding = $state(false);
	let foundNothing = $state(false);
	let busy = $state<string | null>(null);
	let errors = $state<Record<string, string>>({});
	let expanded = $state<Record<string, boolean>>({});
	let done = $state('');
	let confirm = $state<{ action: 'apply' | 'undo'; proposal: Proposal } | null>(null);
	let confirmOpen = $state(false);

	const canApprove = $derived(app.can('ai.proposals.approve'));
	const customersWord = $derived(navLabel({ key: 'customers', label: 'Customers' }, app.template).toLocaleLowerCase(i18n.locale));
	const recent = $derived(
		[...applied].sort((a, b) => (b.decided_at ?? b.created_at).localeCompare(a.decided_at ?? a.created_at)).slice(0, 6)
	);

	const fields = (p: Proposal) => (p.evidence && typeof p.evidence === 'object' ? (p.evidence as Record<string, unknown>) : {});
	const payload = (p: Proposal) => (p.payload && typeof p.payload === 'object' ? (p.payload as Record<string, unknown>) : {});
	const assumption = (p: Proposal) => {
		const a = fields(p).assumption;
		return typeof a === 'string' ? a : '';
	};
	const audience = (p: Proposal) => Number(fields(p).audience ?? (payload(p).customer_ids as unknown[] | undefined)?.length ?? 0);
	const offerCode = (p: Proposal) => String(payload(p).offer_code ?? '');
	const offerMessage = (p: Proposal) => String(payload(p).message ?? '');
	const roundRupees = (paise: number) => rupees(Math.round(paise / 100) * 100);
	const dateOnly = (iso: string) => new Intl.DateTimeFormat(i18n.locale, { dateStyle: 'medium' }).format(new Date(`${iso}T00:00:00`));

	function humanize(key: string): string {
		const words = key.replace(/_(paise|pct)$/, '').replace(/_/g, ' ');
		return words.charAt(0).toUpperCase() + words.slice(1);
	}

	function formatValue(key: string, value: unknown): string {
		if (value === null || value === undefined) return '—';
		if (typeof value === 'number') {
			if (key.endsWith('_paise')) return rupees(value);
			if (key.endsWith('_pct')) return percent(value);
			if (key.endsWith('_rate') && value <= 1) return percent(value * 100);
			return formatNumber(value, 2);
		}
		if (typeof value === 'boolean') return value ? t('common.yes') : t('common.no');
		if (typeof value === 'string') return value;
		if (Array.isArray(value)) return formatNumber(value.length);
		if (typeof value === 'object') {
			const o = value as Record<string, unknown>;
			if (typeof o.old_paise === 'number' && typeof o.new_paise === 'number') {
				return t('ai.ev.cost_change_value', {
					old: rupees(o.old_paise),
					new: rupees(o.new_paise),
					date: typeof o.on === 'string' ? dateOnly(o.on) : ''
				}).trim();
			}
			return Object.entries(o)
				.map(([k, v]) => `${humanize(k)}: ${formatValue(k, v)}`)
				.join(' · ');
		}
		return String(value);
	}

	// Reading order for the keys the server sends today; anything new follows in its own order.
	const ORDER = [
		'current_price_paise',
		'proposed_price_paise',
		'unit_cost_paise',
		'cost_change',
		'current_margin_pct',
		'margin_after_pct',
		'target_margin_pct',
		'units_last_30_days',
		'audience',
		'average_bill_paise',
		'offer_pct',
		'valid_days',
		'assumed_return_rate'
	];
	const rank = (key: string) => (ORDER.includes(key) ? ORDER.indexOf(key) : ORDER.length);

	/** The numbers behind a proposal as readable rows; the assumption is shown on its own, always visible. */
	function rows(p: Proposal): Row[] {
		return Object.entries(fields(p))
			.filter(([key]) => key !== 'assumption')
			.sort(([a], [b]) => rank(a) - rank(b))
			.map(([key, value]) => ({
				key,
				label: has(`ai.ev.${key}`) ? t(`ai.ev.${key}`) : humanize(key),
				value: formatValue(key, value)
			}));
	}

	async function load() {
		loadError = '';
		try {
			const [o, a] = await Promise.all([
				api.GET('/api/ai/proposals/', { params: { query: { status: 'open' } } }),
				api.GET('/api/ai/proposals/', { params: { query: { status: 'applied' } } })
			]);
			if (o.data) open = o.data;
			else loadError = readError(o.error).message || t('ai.prop.load_error');
			if (a.data) applied = a.data;
		} catch {
			loadError = t('ai.err.network');
		}
		loading = false;
	}

	async function find() {
		finding = true;
		foundNothing = false;
		loadError = '';
		done = '';
		const before = new Set(open.map((p) => p.id));
		try {
			const { data, error } = await api.POST('/api/ai/proposals/refresh/');
			if (data) {
				open = data;
				foundNothing = !data.some((p) => !before.has(p.id));
			} else loadError = readError(error).message || t('ai.prop.load_error');
		} catch {
			loadError = t('ai.err.network');
		}
		finding = false;
	}

	async function act(action: Action, p: Proposal): Promise<boolean> {
		busy = p.id;
		errors[p.id] = '';
		done = '';
		let ok = false;
		try {
			const options = { params: { path: { id: p.id } } };
			const { data, error } =
				action === 'apply'
					? await api.POST('/api/ai/proposals/{id}/apply/', options)
					: action === 'undo'
						? await api.POST('/api/ai/proposals/{id}/undo/', options)
						: await api.POST('/api/ai/proposals/{id}/dismiss/', options);
			if (data) {
				ok = true;
				if (action === 'apply') {
					open = open.filter((x) => x.id !== p.id);
					applied = [data, ...applied.filter((x) => x.id !== p.id)];
					done = t(p.kind === 'win_back' ? 'ai.prop.done_win_back' : 'ai.prop.done_price', { title: p.title });
				} else if (action === 'undo') {
					applied = applied.filter((x) => x.id !== p.id);
					done = t('ai.prop.undone', { title: p.title });
				} else {
					open = open.filter((x) => x.id !== p.id);
					done = t('ai.prop.dismissed', { title: p.title });
				}
			} else {
				// e.g. "Masala chai's price changed since this was proposed. Refresh proposals."
				errors[p.id] = readError(error).message || t('common.error');
			}
		} catch {
			errors[p.id] = t('ai.err.network');
		}
		busy = null;
		return ok;
	}

	// Win-back sends real WhatsApp messages, so it asks first; a price change applies with one tap.
	function apply(p: Proposal) {
		if (p.kind === 'win_back') {
			errors[p.id] = '';
			confirm = { action: 'apply', proposal: p };
			confirmOpen = true;
		} else act('apply', p);
	}

	function undo(p: Proposal) {
		if (p.kind === 'win_back') {
			errors[p.id] = '';
			confirm = { action: 'undo', proposal: p };
			confirmOpen = true;
		} else act('undo', p);
	}

	async function confirmed() {
		if (!confirm) return;
		if (await act(confirm.action, confirm.proposal)) confirmOpen = false;
	}

	onMount(load);
</script>

<section id="proposals" class="scroll-mt-24 rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6" aria-labelledby="proposals-title">
	<div class="mb-1 flex flex-wrap items-center justify-between gap-3">
		<h2 id="proposals-title" class="text-xl font-extrabold">
			{t('ai.prop.title')}{#if open.length}<span class="sr-only">: </span><span class="ml-2 rounded-full bg-accent px-2 py-0.5 align-middle text-sm text-paper tabular">{formatNumber(open.length)}</span>{/if}
		</h2>
		<Button variant="secondary" loading={finding} onclick={find}>{t('ai.prop.find')}</Button>
	</div>
	<p class="mb-4 text-sm text-slate">{t('ai.prop.intro')}</p>

	<div class="flex flex-col gap-3">
		{#if done}<Notice kind="success">{done}</Notice>{/if}
		{#if loadError}<Notice kind="danger">{loadError}</Notice>{/if}

		{#if loading}
			<p class="text-slate">{t('common.loading')}</p>
		{:else if !open.length}
			<p class="rounded-xl bg-wash p-4 text-center text-sm text-slate">{foundNothing ? t('ai.prop.none_found') : t('ai.prop.empty')}</p>
		{:else}
			{#if foundNothing}<p class="text-sm text-slate">{t('ai.prop.none_found')}</p>{/if}
			<ul class="flex flex-col gap-3">
				{#each open as p (p.id)}
					{@const why = expanded[p.id] ?? false}
					{@const assumes = assumption(p)}
					<li class="rounded-2xl bg-paper p-4 ring-1 ring-accent-200">
						<p class="eyebrow mb-1 !text-accent-txt">{t(`ai.prop.kind.${p.kind}`)}</p>
						<h3 class="leading-snug font-extrabold">{p.title}</h3>
						<p class="mt-1 text-sm text-ink-2">{p.summary}</p>
						{#if p.impact_paise}
							<p class="mt-2 text-lg font-extrabold text-accent-txt tabular">{t('ai.prop.impact', { amount: roundRupees(p.impact_paise) })}</p>
						{/if}
						{#if assumes}
							<p class="mt-2 rounded-lg bg-accent-100 px-3 py-2 text-sm text-ink-2">
								<span class="font-bold text-accent-txt">{t('ai.prop.assumes')}:</span>
								{assumes}
							</p>
						{/if}

						<button
							class="mt-2 inline-flex items-center gap-1 rounded-md py-1 text-sm font-bold text-ink-2 hover:text-ink"
							aria-expanded={why}
							aria-controls="why-{p.id}"
							onclick={() => (expanded[p.id] = !why)}
						>
							<svg viewBox="0 0 20 20" class="size-4 transition {why ? 'rotate-90' : ''}" fill="currentColor" aria-hidden="true"
								><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
							>
							{why ? t('ai.prop.hide_why') : t('ai.prop.why')}
						</button>
						{#if why}
							<dl id="why-{p.id}" class="mt-1 divide-y divide-rule rounded-lg bg-wash px-3 text-sm">
								{#each rows(p) as row (row.key)}
									<div class="flex items-baseline justify-between gap-3 py-2">
										<dt class="text-slate">{row.label}</dt>
										<dd class="text-right font-semibold tabular">{row.value}</dd>
									</div>
								{/each}
							</dl>
						{/if}

						{#if errors[p.id]}<div class="mt-3"><Notice kind="danger">{errors[p.id]}</Notice></div>{/if}

						{#if canApprove}
							<div class="mt-3 flex flex-wrap items-center gap-2">
								<Button loading={busy === p.id && !confirmOpen} disabled={busy !== null} onclick={() => apply(p)}>{t('ai.prop.apply')}</Button>
								<Button variant="ghost" disabled={busy !== null} onclick={() => act('dismiss', p)}>{t('ai.prop.dismiss')}</Button>
							</div>
						{/if}
						{#if p.expires_at}<p class="mt-2 text-xs text-slate">{t('ai.prop.expires', { date: formatDateTime(p.expires_at) })}</p>{/if}
					</li>
				{/each}
			</ul>
			{#if !canApprove}<p class="text-sm text-slate">{t('ai.prop.ask_owner')}</p>{/if}
		{/if}
	</div>

	{#if recent.length}
		<h3 class="eyebrow mt-6 mb-2">{t('ai.prop.applied_title')}</h3>
		<ul class="flex flex-col gap-2">
			{#each recent as p (p.id)}
				<li class="rounded-xl bg-wash p-4">
					<div class="flex flex-wrap items-start justify-between gap-3">
						<div class="min-w-0 flex-1">
							<p class="leading-snug font-bold">{p.title}</p>
							<p class="mt-0.5 text-sm text-slate">
								{t('ai.prop.applied_on', { time: formatDateTime(p.decided_at ?? p.created_at) })}{#if p.impact_paise}
									· <span class="tabular">{t('ai.prop.impact', { amount: roundRupees(p.impact_paise) })}</span>{/if}
							</p>
						</div>
						{#if canApprove}
							<Button variant="secondary" loading={busy === p.id && !confirmOpen} disabled={busy !== null} onclick={() => undo(p)}>{t('ai.prop.undo')}</Button>
						{/if}
					</div>
					{#if p.kind === 'win_back'}<p class="mt-2 text-sm text-ink-2">{t('ai.prop.win_back_undo_note')}</p>{/if}
					{#if errors[p.id]}<div class="mt-3"><Notice kind="danger">{errors[p.id]}</Notice></div>{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>

<Sheet bind:open={confirmOpen} title={confirm?.action === 'undo' ? t('ai.prop.confirm_undo_title') : t('ai.prop.confirm_send_title')}>
	{#if confirm}
		{@const p = confirm.proposal}
		<div class="flex flex-col gap-4">
			{#if confirm.action === 'apply'}
				<p class="text-lg font-bold">{t('ai.prop.confirm_send', { count: formatNumber(audience(p)), customers: customersWord })}</p>
				{#if offerMessage(p)}
					<div>
						<p class="eyebrow mb-1">{t('ai.prop.message')}</p>
						<p class="rounded-xl bg-wash p-3 text-sm whitespace-pre-line">{offerMessage(p)}</p>
					</div>
				{/if}
				{#if assumption(p)}
					<p class="rounded-lg bg-accent-100 px-3 py-2 text-sm text-ink-2">
						<span class="font-bold text-accent-txt">{t('ai.prop.assumes')}:</span>
						{assumption(p)}
					</p>
				{/if}
			{:else}
				<p class="font-semibold">{t('ai.prop.win_back_undo_note')}</p>
			{/if}
			{#if offerCode(p)}
				<p class="text-sm text-ink-2">{t('ai.prop.offer_code')}: <span class="font-bold tracking-wide text-ink">{offerCode(p)}</span></p>
			{/if}
			{#if errors[p.id]}<Notice kind="danger">{errors[p.id]}</Notice>{/if}
			<div class="flex justify-end gap-2">
				<Button variant="ghost" onclick={() => (confirmOpen = false)}>{t('common.cancel')}</Button>
				<Button loading={busy === p.id} onclick={confirmed}>{confirm.action === 'apply' ? t('ai.prop.send') : t('ai.prop.withdraw')}</Button>
			</div>
		</div>
	{/if}
</Sheet>
