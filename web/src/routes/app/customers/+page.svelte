<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import CustomerFields from './CustomerFields.svelte';
	import CustomerSheet from './CustomerSheet.svelte';
	import TemplatesSheet from './TemplatesSheet.svelte';
	import {
		FLAG_STYLE,
		OLD_DEBT_DAYS,
		SEGMENTS,
		SEGMENT_STYLE,
		blankDraft,
		customerWord,
		owedFor,
		phoneText,
		since,
		toPaise,
		udhaarOf,
		type CustomerSort,
		type Draft
	} from './shared.ts';

	type Customer = components['schemas']['Customer'];

	let customers = $state<Customer[]>([]);
	let loading = $state(true);
	let loadError = $state('');
	let q = $state('');
	let filter = $state(''); // a segment, 'birthday_week', 'owes', or '' for everyone
	let sort = $state<CustomerSort>('recent');
	/** What one loyalty point is worth, to show points in rupees (null until known, or when not allowed). */
	let pointValue = $state<number | null>(null);
	let seq = 0;

	let sheetOpen = $state(false);
	let currentId = $state<string | null>(null);
	let currentTitle = $state('');

	let addOpen = $state(false);
	let draft = $state<Draft>(blankDraft());
	let fields = $state<FieldErrors>({});
	let addError = $state('');
	let busy = $state(false);
	let notice = $state('');
	/** The customer is already saved: who, so the form can offer to open them instead. */
	let existing = $state<{ id: string; name: string; phone: string } | null>(null);
	let templatesOpen = $state(false);

	const canView = $derived(app.can('customers.records.view'));
	const canManage = $derived(app.can('customers.records.manage'));
	const title = $derived(customerWord(true));
	const chips = $derived([
		{ key: '', label: t('customers.filter.all') },
		...SEGMENTS.map((s) => ({ key: s, label: t(`customers.segment.${s}`) })),
		{ key: 'birthday_week', label: t('customers.filter.birthday') },
		{ key: 'owes', label: t('customers.filter.owes') }
	]);
	const shown = $derived.by(() => {
		const list = filter === 'owes' ? customers.filter((c) => c.udhaar_paise > 0) : customers;
		if (sort === 'recent') return list;
		// Most owed (or owed longest) first; people who owe nothing keep their usual order after them.
		const key = (c: Customer) => {
			const u = udhaarOf(c);
			return u.balance_paise > 0 ? (sort === 'most_owed' ? u.balance_paise : u.days_owed * 1e12 + u.balance_paise) : -1;
		};
		return [...list].sort((a, b) => key(b) - key(a));
	});
	const SORTS: CustomerSort[] = ['recent', 'most_owed', 'oldest_debt'];
	const owedTotal = $derived(shown.reduce((s, c) => s + Math.max(0, c.udhaar_paise), 0));

	async function load(query: string, f: string) {
		const mine = ++seq;
		loading = true;
		// "Owes udhaar" is filtered here; segments and "birthday this week" are filtered by the server.
		const segment = f && f !== 'owes' ? f : undefined;
		try {
			const { data, error } = await api.GET('/api/customers/', { params: { query: { q: query || undefined, segment } } });
			if (mine !== seq) return;
			loadError = error ? readError(error).message || t('common.error') : '';
			if (data) customers = data;
		} catch {
			if (mine === seq) loadError = t('common.error');
		}
		if (mine === seq) loading = false;
	}

	$effect(() => {
		if (!canView) return;
		const query = q.trim();
		const f = filter;
		const timer = setTimeout(() => load(query, f), query ? 250 : 0);
		return () => clearTimeout(timer);
	});

	function openCustomer(c: Customer) {
		currentId = c.id;
		currentTitle = c.name || phoneText(c.phone);
		sheetOpen = true;
	}

	function startAdd() {
		draft = blankDraft();
		fields = {};
		addError = '';
		existing = null;
		addOpen = true;
	}

	function openExisting() {
		if (!existing) return;
		addOpen = false;
		currentId = existing.id;
		currentTitle = existing.name || phoneText(existing.phone);
		sheetOpen = true;
	}

	async function add(event: SubmitEvent) {
		event.preventDefault();
		if (!draft.birthday_day !== !draft.birthday_month) {
			fields = { birthday_day: t('customers.birthday_both') };
			return;
		}
		busy = true;
		const { data, error } = await api.POST('/api/customers/', {
			body: {
				phone: draft.phone.trim(),
				name: draft.name.trim(),
				email: draft.email.trim(),
				birthday_day: draft.birthday_day || null,
				birthday_month: draft.birthday_month || null,
				marketing_opt_in: draft.marketing_opt_in,
				notes: draft.notes,
				credit_limit_paise: toPaise(draft.credit_limit),
				other_phones: draft.other_phones.filter((p) => p.phone.trim()).map((p) => ({ phone: p.phone.trim(), label: p.label })),
				// The outlet this device works in; the server picks the only outlet when there is one.
				...(app.outlet ? { location: app.outlet.id } : {})
			}
		});
		busy = false;
		existing = null;
		if (error || !data) {
			const found = (error as { existing?: { id: string; name: string; phone: string } } | undefined)?.existing;
			if (found) existing = found;
			const parsed = readError({ ...(error as object), existing: undefined });
			fields = parsed.fields;
			addError = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		addOpen = false;
		notice = t('customers.added', { name: data.name || phoneText(data.phone) });
		setTimeout(() => (notice = ''), 4000);
		await load(q.trim(), filter);
	}

	const reload = () => load(q.trim(), filter);

	$effect(() => {
		if (!canView || pointValue !== null) return;
		api.GET('/api/loyalty/program/')
			.then(({ data }) => {
				const value = (data as { point_value_paise?: number } | undefined)?.point_value_paise;
				if (typeof value === 'number') pointValue = value;
			})
			.catch(() => {});
	});

	const pointsText = (points: number) =>
		pointValue ? t('customers.points_worth', { points: formatNumber(points), amount: rupees(points * pointValue) }) : t('customers.points', { points: formatNumber(points) });
</script>

<PageHeader eyebrow={app.session?.tenant.name} {title} intro={t('customers.intro', { customers: title.toLowerCase() })}>
	{#snippet actions()}
		{#if canManage}<Button variant="secondary" onclick={() => (templatesOpen = true)}>{t('msg.templates')}</Button>{/if}
		{#if canManage}<Button onclick={startAdd}>{t('customers.add', { customer: customerWord(false).toLowerCase() })}</Button>{/if}
	{/snippet}
</PageHeader>

{#if !canView}
	<Notice kind="warning">{t('customers.no_access')}</Notice>
{:else}
	{#if notice}<div class="mb-4"><Notice kind="success">{notice}</Notice></div>{/if}

	<div class="mb-4 flex flex-col gap-3">
		<div class="relative max-w-md">
			<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate" fill="currentColor" aria-hidden="true"><path d="M8.5 3a5.5 5.5 0 1 0 3.3 9.9l3.65 3.65a.75.75 0 1 0 1.06-1.06l-3.65-3.65A5.5 5.5 0 0 0 8.5 3Zm-4 5.5a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z" /></svg>
			<input type="search" class="input pl-9" placeholder={t('customers.search')} aria-label={t('customers.search')} bind:value={q} />
		</div>
		<div class="flex flex-wrap items-center gap-1.5" role="group" aria-label={t('customers.filter')}>
			{#each chips as chip (chip.key)}
				<button
					type="button"
					aria-pressed={filter === chip.key}
					onclick={() => (filter = chip.key)}
					class="rounded-full px-3 py-1.5 text-sm font-bold ring-1 {filter === chip.key ? 'bg-ink text-paper ring-ink' : 'bg-paper text-ink-2 ring-rule-2 hover:bg-surface'}"
				>{chip.label}</button>
			{/each}
			<label class="ml-auto flex items-center gap-2 text-sm font-semibold text-slate max-sm:w-full max-sm:pt-1">
				{t('customers.sort')}
				<select class="input w-auto py-1.5 text-sm font-bold text-ink max-sm:flex-1" bind:value={sort}>
					{#each SORTS as s (s)}<option value={s}>{t(`customers.sort.${s}`)}</option>{/each}
				</select>
			</label>
		</div>
	</div>

	{#if loadError}
		<div class="mb-4 flex flex-wrap items-center gap-3">
			<Notice kind="danger">{loadError}</Notice>
			<Button variant="secondary" onclick={reload}>{t('common.retry')}</Button>
		</div>
	{/if}

	{#if loading && !customers.length && !loadError}
		<p class="text-slate">{t('common.loading')}</p>
	{:else if !loadError}
		<p class="mb-2 text-sm text-slate" aria-live="polite">
			{t('customers.count', { count: formatNumber(shown.length), customers: title.toLowerCase() })}
			{#if owedTotal > 0}· <span class="font-semibold text-warning">{t('customers.owed_total', { amount: rupees(owedTotal) })}</span>{/if}
		</p>

		{#if !shown.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">
				{q.trim() || filter ? t('customers.none_match') : t('customers.empty', { customers: title.toLowerCase() })}
			</p>
		{:else}
			<div class="overflow-hidden rounded-2xl bg-paper ring-1 ring-rule transition-opacity {loading ? 'opacity-60' : ''}" aria-busy={loading}>
				<div class="hidden grid-cols-[minmax(0,1fr)_5rem_7rem_8rem_7rem] gap-x-4 border-b border-rule px-4 py-2 text-sm font-semibold text-slate md:grid">
					<span>{t('customers.name')}</span>
					<span class="text-right">{t('customers.visits')}</span>
					<span class="text-right">{t('customers.spend')}</span>
					<span class="text-right">{t('customers.last_visit')}</span>
					<span class="text-right">{t('customers.udhaar')}</span>
				</div>
				<ul class="divide-y divide-rule">
					{#each shown as c (c.id)}
						{@const u = udhaarOf(c)}
						<li>
							<button
								type="button"
								onclick={() => openCustomer(c)}
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-0.5 px-4 py-3 text-left transition hover:bg-wash md:grid-cols-[minmax(0,1fr)_5rem_7rem_8rem_7rem]"
							>
								<span class="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
									<span class="truncate font-bold">{c.name || phoneText(c.phone)}</span>
									<span class="rounded px-1.5 py-0.5 text-xs font-bold {SEGMENT_STYLE[c.segment] ?? 'bg-surface'}">{tFirst([`customers.segment.${c.segment}`], c.segment)}</span>
									{#each c.flags as flag (flag)}
										<span class="rounded px-1.5 py-0.5 text-xs font-bold {FLAG_STYLE[flag] ?? 'bg-surface'}">{tFirst([`customers.flag.${flag}`], flag)}</span>
									{/each}
									{#if u.over_limit}
										<span class="rounded bg-danger-100 px-1.5 py-0.5 text-xs font-bold text-danger">{t('customers.over_limit')}</span>
									{/if}
									{#if c.loyalty_points > 0}
										<span class="inline-flex items-center gap-1 rounded bg-accent-100 px-1.5 py-0.5 text-xs font-bold text-accent-txt" title={pointsText(c.loyalty_points)}>
											<svg viewBox="0 0 20 20" class="size-3" fill="currentColor" aria-hidden="true"><path d="M10 1.5l2.47 5.3 5.78.6-4.33 3.9 1.23 5.7L10 14.1l-5.15 2.9 1.23-5.7L1.75 7.4l5.78-.6L10 1.5Z" /></svg>
											<span class="tabular">{formatNumber(c.loyalty_points)}</span>
											<span class="sr-only">{pointsText(c.loyalty_points)}</span>
										</span>
									{/if}
								</span>
								<span class="text-right md:order-last">
									{#if c.udhaar_paise > 0}
										<span class="block font-extrabold text-warning tabular">{rupees(c.udhaar_paise)}</span>
										<span class="block text-xs whitespace-nowrap {u.days_owed > OLD_DEBT_DAYS ? 'font-bold text-warning' : 'text-slate'}">
											<span class="md:hidden">{`${t('customers.owes_short')} `}</span>{owedFor(u.days_owed)}
										</span>
									{:else}
										<span class="hidden text-slate md:inline">—</span>
									{/if}
								</span>
								<span class="col-span-2 text-sm text-slate md:hidden">
									{t('customers.visits_n', { count: formatNumber(c.visits) })} · {rupees(c.spend_paise)} · {since(c.last_visit_at)}
								</span>
								<span class="hidden text-right tabular md:block">{formatNumber(c.visits)}</span>
								<span class="hidden text-right tabular md:block">{rupees(c.spend_paise)}</span>
								<span class="hidden text-right text-sm text-slate md:block">{since(c.last_visit_at)}</span>
							</button>
						</li>
					{/each}
				</ul>
			</div>
		{/if}
	{/if}
{/if}

<CustomerSheet bind:open={sheetOpen} id={currentId} title={currentTitle} onchanged={reload} />
<TemplatesSheet bind:open={templatesOpen} />

<Sheet bind:open={addOpen} title={t('customers.add', { customer: customerWord(false).toLowerCase() })}>
	<form class="flex flex-col gap-4" onsubmit={add}>
		{#if addError}<Notice kind="danger">{addError}</Notice>{/if}
		{#if existing}
			<Button variant="secondary" class="self-start" onclick={openExisting}>{t('customers.duplicate_open')}: {existing.name || phoneText(existing.phone)}</Button>
		{/if}
		<CustomerFields bind:draft {fields} id="add" withPhone />
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (addOpen = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{t('common.add')}</Button>
		</div>
	</form>
</Sheet>
