<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { formatNumber } from '#lib/format.ts';
	import { i18n, t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import AiFeed from './home/AiFeed.svelte';
	import Figures from './home/Figures.svelte';
	import GettingStarted from './home/GettingStarted.svelte';
	import HourCompare from './home/HourCompare.svelte';
	import OpenBills from './home/OpenBills.svelte';
	import PaymentSplit from './home/PaymentSplit.svelte';
	import ReviewsCard from './home/ReviewsCard.svelte';
	import TargetCard from './home/TargetCard.svelte';
	import TopToday from './home/TopToday.svelte';
	import type { Dashboard } from './home/types.ts';

	// Home is the AI's feed of what needs you now, then the day's full sales dashboard.
	type Icon = 'sell' | 'floor' | 'todo' | 'customers' | 'bills';

	const session = $derived(app.session!);
	const locations = $derived(app.outlets);
	const firstName = $derived((app.me?.user.name ?? '').split(' ')[0]);
	const canSales = $derived(app.can('reports.sales.view'));
	const canTasks = $derived(app.can('tasks.items.view') || app.can('tasks.items.view_own'));
	const customersLabel = $derived(navLabel({ key: 'customers', label: 'Customers' }, app.template));

	// The outlet chosen for the whole app on this device (the shell's switcher changes it too): '' is all outlets.
	const location = $derived(app.location);

	let dash = $state<Dashboard | null>(null);
	let dashState = $state<'loading' | 'ready' | 'error'>('loading');
	let dashError = $state('');
	let seq = 0;
	let tasks = $state<{ open: number; overdue: number; cleaning: number } | null>(null);

	const setup = $derived(
		[
			{ href: '/app/settings/locations', label: t('home.setup.locations'), perm: 'business.locations.manage' },
			{ href: '/app/settings/team', label: t('home.setup.team'), perm: 'people.members.manage' },
			{ href: '/app/settings/modules', label: t('home.setup.modules'), perm: 'business.modules.manage' },
			{ href: '/app/settings/devices', label: t('home.setup.devices'), perm: 'business.devices.manage' }
		].filter((s) => app.can(s.perm))
	);

	const actions = $derived(
		(
			[
				{ href: '/app/sell', label: t('home.action.sell'), icon: 'sell', show: app.can('sales.checkout.use') },
				{ href: '/app/floor-board', label: tFirst([`home.action.floor.${app.template}`], t('home.action.floor')), icon: 'floor', show: app.can('resources.status.view') },
				{ href: '/app/todo', label: t('home.action.todo'), icon: 'todo', show: canTasks },
				{ href: '/app/customers', label: customersLabel, icon: 'customers', show: app.can('customers.records.view') },
				// photos or PDFs of the day's bills, filed as stock purchases or expenses
				{
					href: '/app/bills?back=/app',
					label: t('bills.upload'),
					icon: 'bills',
					show: app.can('money.expenses.manage') || app.can('inventory.stock.manage')
				}
			] as { href: string; label: string; icon: Icon; show: boolean }[]
		).filter((a) => a.show)
	);
	// Five actions sit 3 + 2 on tablets and in one row on wide screens; on phones an odd last one spans the row.
	const actionCols = $derived(actions.length > 4 ? 'sm:grid-cols-3 xl:grid-cols-5' : 'sm:grid-cols-4');

	const weekday = $derived(new Intl.DateTimeFormat(i18n.locale, { weekday: 'long' }).format(new Date()));
	const dateLine = $derived(new Intl.DateTimeFormat(i18n.locale, { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date()));

	async function loadDash(loc: string, quiet = false) {
		const mine = ++seq;
		if (!quiet) dashState = dash ? 'ready' : 'loading';
		dashError = '';
		try {
			const { data, error } = await api.GET('/api/home/dashboard/', { params: { query: loc ? { location: loc } : {} } });
			if (mine !== seq) return; // a newer request is on its way
			if (data) {
				dash = data as unknown as Dashboard;
				dashState = 'ready';
			} else {
				dashError = readError(error).message;
				dashState = 'error';
			}
		} catch {
			if (mine === seq) dashState = 'error';
		}
	}

	let reloading = $state(false);
	let shownFor: string | null = null;
	async function showLocation(loc: string) {
		const first = shownFor === null;
		shownFor = loc;
		if (first) return loadDash(loc);
		reloading = true;
		await loadDash(loc, true);
		reloading = false;
	}

	// Loads today's figures, and again (quietly, keeping the old ones on screen) whenever the outlet changes.
	$effect(() => {
		const loc = location;
		if (canSales) untrack(() => showLocation(loc));
	});

	onMount(() => {
		if (canTasks) {
			api.GET('/api/tasks/').then(({ data }) => {
				if (!data) return;
				const open = data.filter((x) => x.status === 'open');
				tasks = {
					open: open.length,
					overdue: open.filter((x) => x.overdue).length,
					cleaning: open.filter((x) => x.kind === 'cleanup').length
				};
			}, () => {});
		}
	});

	const startShown = $derived(!!dash && dash.getting_started.some((s) => !s.done));
</script>

{#snippet chevron()}
	<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
		><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
	>
{/snippet}

{#snippet actionIcon(icon: Icon)}
	<svg viewBox="0 0 24 24" class="size-6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
		{#if icon === 'sell'}
			<path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z" /><path d="M9.5 8h5M9.5 12h5" />
		{:else if icon === 'floor'}
			<rect x="3.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="7" rx="1.5" /><rect
				x="3.5"
				y="13.5"
				width="7"
				height="7"
				rx="1.5"
			/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5" />
		{:else if icon === 'todo'}
			<rect x="3.5" y="3.5" width="17" height="17" rx="3" /><path d="m8 12 3 3 5-6" />
		{:else if icon === 'bills'}
			<path d="M7 3h7l4 4v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z" /><path d="M14 3v4h4" /><path d="M12 17.5v-6M9.5 14l2.5-2.5 2.5 2.5" />
		{:else}
			<circle cx="12" cy="8" r="3.5" /><path d="M5 20c1.2-3.6 3.8-5.5 7-5.5s5.8 1.9 7 5.5" />
		{/if}
	</svg>
{/snippet}

<header class="mb-6 flex flex-wrap items-end justify-between gap-4">
	<div class="min-w-0">
		<p class="eyebrow mb-2">{session.tenant.name}</p>
		<h1 class="text-3xl font-extrabold sm:text-4xl">
			{firstName ? t('home.greeting', { name: firstName }) : t('home.greeting_anon')}
		</h1>
		<p class="mt-2 font-semibold text-slate">{dateLine}</p>
	</div>
	<!-- Phones show the outlet in the top bar (tap it to change); wider screens also get it here. -->
	{#if app.multiOutlet}
		<div class="hidden sm:block sm:w-auto">
			<label class="sr-only" for="home-location">{t('home.location')}</label>
			<select
				id="home-location"
				class="input min-h-11 py-2 text-sm font-semibold sm:min-h-0 sm:w-auto"
				value={location}
				onchange={(e) => app.setLocation((e.currentTarget as HTMLSelectElement).value)}
			>
				{#if app.allOutletsAllowed}<option value="">{t('shell.all_outlets')}</option>{/if}
				{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
			</select>
		</div>
	{/if}
</header>

{#if actions.length}
	<nav class="mb-6 grid grid-cols-2 gap-2 {actionCols}" aria-label={t('home.actions')}>
		{#each actions as action, i (action.href)}
			<a
				href={action.href}
				class="flex items-center gap-3 rounded-xl bg-paper px-4 py-3.5 font-bold ring-1 ring-rule transition hover:ring-rule-2 {i === actions.length - 1 && actions.length % 2
					? 'col-span-2 sm:col-span-1'
					: ''}"
			>
				<span class="text-ink-2">{@render actionIcon(action.icon)}</span>
				<span class="min-w-0 truncate">{action.label}</span>
			</a>
		{/each}
	</nav>
{/if}

<AiFeed {location} />

<ReviewsCard {location} />

{#if canSales}
	<section class="mb-8" aria-labelledby="home-today" aria-busy={dashState === 'loading' || reloading}>
		{#if dashState === 'error'}
			<h2 id="home-today" class="mb-3 text-xl font-extrabold">{t('home.today.title')}</h2>
			<div class="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-paper p-5 ring-1 ring-rule" role="alert">
				<p class="font-semibold text-ink-2">{dashError || t('home.today.error')}</p>
				<Button variant="secondary" onclick={() => loadDash(location)}>{t('common.retry')}</Button>
			</div>
		{:else}
			<div class="flex flex-col gap-4 transition-opacity {reloading ? 'opacity-60' : ''}">
				<div><Figures dash={dashState === 'ready' ? dash : null} {weekday} /></div>

				{#if dash && dashState === 'ready'}
					<TargetCard {dash} {location} onsaved={() => loadDash(location, true)} />

					<div class="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
						<section class="min-w-0 rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="home-hours">
							<h2 id="home-hours" class="mb-3 text-lg font-extrabold">{t('home.hour.title')}</h2>
							<HourCompare today={dash.today.by_hour} normal={dash.normal_by_hour} {weekday} />
						</section>
						<div class="flex min-w-0 flex-col gap-4">
							<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
								<PaymentSplit byMethod={dash.today.by_method} />
							</section>
							<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
								<TopToday items={dash.today.top_items} categories={dash.top_categories} />
							</section>
						</div>
					</div>

					{#if dash.open_orders.length}
						<OpenBills orders={dash.open_orders} />
					{/if}
				{:else}
					<div class="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]" aria-hidden="true">
						<div class="h-72 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
						<div class="flex flex-col gap-4">
							<div class="h-32 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
							<div class="h-36 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
						</div>
					</div>
					<p class="sr-only" role="status">{t('common.loading')}</p>
				{/if}
			</div>
		{/if}
	</section>
{/if}

{#if tasks}
	<a
		href="/app/todo"
		class="mb-8 flex items-center justify-between gap-3 rounded-2xl bg-paper p-5 ring-1 transition hover:ring-rule-2 {tasks.overdue
			? 'ring-danger/40'
			: 'ring-rule'}"
	>
		<span class="min-w-0">
			<span class="eyebrow mb-1 block">{t('home.tasks.title')}</span>
			<span class="block font-bold">
				{tasks.open
					? t('home.tasks.summary', {
							open: formatNumber(tasks.open),
							overdue: formatNumber(tasks.overdue),
							cleaning: formatNumber(tasks.cleaning)
						})
					: t('home.tasks.all_done')}
			</span>
		</span>
		{@render chevron()}
	</a>
{/if}

{#if dash && dashState === 'ready'}
	<GettingStarted steps={dash.getting_started} />
{/if}

<!-- Settings shortcuts for people who don't see the Getting started list (it covers the same ground). -->
{#if setup.length && !startShown && !canSales}
	<section class="mb-8">
		<h2 class="mb-3 text-xl font-extrabold">{t('home.setup')}</h2>
		<ul class="grid gap-2 sm:grid-cols-2">
			{#each setup as item (item.href)}
				<li>
					<a href={item.href} class="flex items-center justify-between rounded-xl bg-paper px-4 py-3.5 font-semibold ring-1 ring-rule transition hover:ring-rule-2">
						{item.label}
						{@render chevron()}
					</a>
				</li>
			{/each}
		</ul>
	</section>
{/if}
