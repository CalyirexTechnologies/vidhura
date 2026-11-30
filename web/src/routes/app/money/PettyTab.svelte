<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatDateTime, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import LoadError from './LoadError.svelte';
	import ExpenseRow from './ExpenseRow.svelte';
	import { MAINS, call, categoryLabel, counterLocation, mainLabel, problem, thisMonth, toPaise, today, type Category, type Expense } from './money.ts';

	// Small cash taken out of the open drawer (milk, auto fare, cleaning). It lowers the cash the drawer should hold.
	let { location: pageLocation, onchange }: { location: string; onchange: () => void } = $props();

	type Shift = components['schemas']['ShiftOut'];
	type Drawer = { state: 'unknown' | 'open' | 'closed'; shift: Shift | null };

	const locations = $derived(app.session?.locations ?? []);
	const canDrawer = $derived(app.can('sales.drawer.manage'));

	let location = $state(untrack(() => pageLocation) || counterLocation((app.session?.locations ?? []).map((l) => l.id)));
	let categories = $state<Category[]>([]);
	let list = $state<Expense[]>([]);
	let loading = $state(true);
	let error = $state('');
	let drawer = $state<Drawer>({ state: 'unknown', shift: null });
	let form = $state({ amount: '', note: '', category: '' });
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let done = $state('');
	let saving = $state(false);
	let seq = 0;

	// The page's location picker wins when someone picks one there.
	$effect(() => {
		if (pageLocation) location = pageLocation;
	});

	const active = $derived(categories.filter((c) => c.is_active !== false));
	const groups = $derived(MAINS.map((main) => ({ main, items: active.filter((c) => c.main === main) })).filter((g) => g.items.length));
	const todays = $derived(list.filter((e) => e.spent_on === today() && e.status !== 'void'));
	const todayTotal = $derived(todays.reduce((s, e) => s + e.amount_paise, 0));
	const figures = $derived((drawer.shift?.figures ?? {}) as { expected_paise?: number; petty_cash_paise?: number });

	async function loadCategories() {
		const res = await call(api.GET('/api/money/categories/'));
		if (!res.data) return;
		categories = res.data;
		if (!form.category) form.category = (active.find((c) => c.main === 'supplies') ?? active[0])?.id ?? '';
	}

	async function load(loc: string) {
		const mine = ++seq;
		if (!loc) {
			loading = false;
			return;
		}
		const jobs = [
			call(api.GET('/api/money/expenses/', { params: { query: { kind: 'petty', month: thisMonth(), location: loc } } })).then((res) => {
				if (mine !== seq) return;
				if (res.data) {
					list = res.data;
					error = '';
				} else error = problem(res);
			})
		];
		if (canDrawer) {
			jobs.push(
				call(api.GET('/api/drawer/current/', { params: { query: { location: loc } } })).then((res) => {
					if (mine !== seq) return;
					drawer = res.data ? { state: 'open', shift: res.data } : res.status === 404 ? { state: 'closed', shift: null } : { state: 'unknown', shift: null };
				})
			);
		}
		await Promise.all(jobs);
		if (mine === seq) loading = false;
	}

	$effect(() => {
		const loc = location;
		untrack(() => load(loc));
	});

	onMount(loadCategories);

	async function save(event: SubmitEvent) {
		event.preventDefault();
		fields = {};
		formError = '';
		done = '';
		const amount = toPaise(form.amount);
		const local: FieldErrors = {};
		if (!amount) local.amount_paise = t('money.err.amount');
		if (!form.note.trim()) local.note = t('money.err.what_for');
		if (!form.category) local.category = t('money.err.category');
		if (Object.keys(local).length) {
			fields = local;
			return;
		}
		saving = true;
		const res = await call(
			api.POST('/api/money/expenses/', {
				body: { location, category: form.category, kind: 'petty', spent_on: today(), amount_paise: amount, gst_paise: 0, paid_by: 'cash', note: form.note.trim() }
			})
		);
		saving = false;
		if (!res.data) {
			if (!res.status) {
				formError = t('money.offline');
				return;
			}
			const parsed = readError(res.error);
			const { amount_paise, note, category, ...rest } = parsed.fields;
			fields = Object.fromEntries(Object.entries({ amount_paise, note, category }).filter(([, v]) => v)) as FieldErrors;
			formError = [parsed.message, ...Object.entries(rest).filter(([k]) => k !== 'code').map(([, v]) => v)].filter(Boolean).join(' ');
			if (!formError && !Object.keys(fields).length) formError = t('common.error');
			if (rest.kind) drawer = { state: 'closed', shift: null };
			return;
		}
		done = t('money.petty.saved', { amount: rupees(res.data.amount_paise) });
		form = { amount: '', note: '', category: form.category };
		load(location);
		onchange();
	}
</script>

<div class="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
	<section class="flex flex-col gap-4">
		<div class="rounded-2xl bg-paper p-4 ring-1 ring-rule">
			<h2 class="text-lg font-extrabold">{t('money.petty.title')}</h2>
			<p class="mt-1 text-sm text-slate">{t('money.petty.intro')}</p>
		</div>

		{#if canDrawer && drawer.state === 'closed'}
			<Notice kind="warning">
				{t('money.petty.drawer_closed')}
				<a href="/app/sell" class="ml-1 font-bold underline underline-offset-2">{t('money.petty.open_drawer')}</a>
			</Notice>
		{:else if canDrawer && drawer.state === 'open' && drawer.shift}
			<Notice kind="success">
				{t('money.petty.drawer_open', { time: formatDateTime(drawer.shift.created_at) })}
				{#if figures.expected_paise !== undefined}
					<span class="block">{t('money.petty.expected', { amount: rupees(figures.expected_paise) })}</span>
				{/if}
			</Notice>
		{/if}

		<form class="flex flex-col gap-4 rounded-2xl bg-paper p-4 ring-1 ring-rule" onsubmit={save} novalidate>
			{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
			{#if done}<Notice kind="success">{done}</Notice>{/if}
			{#if locations.length > 1}
				<Field id="petty-location" label={t('money.petty.which_drawer')}>
					<select id="petty-location" class="input" bind:value={location}>
						{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
					</select>
				</Field>
			{/if}
			<Field id="petty-amount" label={t('money.petty.amount')} error={fields.amount_paise}>
				<input id="petty-amount" class="input text-lg font-bold tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={form.amount} aria-invalid={!!fields.amount_paise} />
			</Field>
			<Field id="petty-note" label={t('money.petty.what_for')} error={fields.note}>
				<input id="petty-note" class="input" maxlength="300" placeholder={t('money.petty.what_for_hint')} bind:value={form.note} aria-invalid={!!fields.note} />
			</Field>
			<Field id="petty-category" label={t('money.f.category')} error={fields.category}>
				<select id="petty-category" class="input" bind:value={form.category} aria-invalid={!!fields.category}>
					{#each groups as g (g.main)}
						<optgroup label={mainLabel(g.main)}>
							{#each g.items as c (c.id)}<option value={c.id}>{categoryLabel(c.name, c.main)}</option>{/each}
						</optgroup>
					{/each}
				</select>
			</Field>
			<Button type="submit" loading={saving} disabled={!location}>{t('money.petty.take')}</Button>
		</form>
	</section>

	<section aria-labelledby="petty-today">
		<div class="mb-2 flex items-baseline justify-between gap-3 px-1">
			<h2 id="petty-today" class="eyebrow">{t('money.petty.today')}</h2>
			{#if todayTotal}<span class="text-sm font-bold tabular">{rupees(todayTotal)}</span>{/if}
		</div>
		{#if error}<div class="mb-3"><LoadError message={error} onretry={() => load(location)} /></div>{/if}
		{#if loading}
			<div class="h-20 animate-pulse rounded-2xl bg-paper ring-1 ring-rule" aria-busy="true" aria-label={t('common.loading')}></div>
		{:else if error && !list.length}
			<!-- the error above says what went wrong -->
		{:else if !todays.length}
			<p class="rounded-2xl bg-paper p-6 text-center text-slate ring-1 ring-rule">{t('money.petty.none_today')}</p>
		{:else}
			<ul class="divide-y divide-rule rounded-2xl bg-paper ring-1 ring-rule">
				{#each todays as e (e.id)}<ExpenseRow expense={e} showPerson hideKind />{/each}
			</ul>
		{/if}
	</section>
</div>
