<script lang="ts">
	// Ads: the business's own promotions and local partner brands, shown to customers on the customer screen, at the
	// bottom of the printed bill and on the bill sent by WhatsApp or email. Partners pay; the owner approves every ad.
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { navLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import AdSheet from './AdSheet.svelte';
	import AdTile from './AdTile.svelte';
	import { briefOf, categoryLabel, payLabel, roundRupees, run, sayProblem, SLOTS, slotLabel, slotsOf, type Ad, type Kind, type Overview } from './ads.ts';
	import Previews from './Previews.svelte';
	import SettingsCard from './SettingsCard.svelte';

	const DESIGN = 'receipt_ads.receipts.design';
	const ACCEPT = 'receipt_ads.advertisers.accept';
	const canDesign = $derived(app.can(DESIGN));
	const canAccept = $derived(app.can(ACCEPT));
	const canRead = $derived(canDesign || canAccept);
	const navItems = $derived(app.session?.nav.flatMap((g) => g.items) ?? []);
	const screenItem = $derived(navItems.find((i) => i.key === 'display'));
	const title = $derived(navLabel(navItems.find((i) => i.key === 'ads') ?? { key: 'ads', label: t('nav.ads') }, app.template));
	const business = $derived(app.session?.tenant.name ?? '');

	// ---- loading -------------------------------------------------------------------------------------------------
	let overview = $state<Overview | null>(null);
	let ads = $state<Ad[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');

	async function load() {
		if (!canRead) return;
		status = overview ? status : 'loading';
		const [o, list] = await Promise.all([run(api.GET('/api/ads/')), run(api.GET('/api/ads/items/'))]);
		if (!o.data || !list.data) {
			problem = sayProblem(o.problem ?? list.problem);
			status = overview ? 'ready' : 'error';
			return;
		}
		overview = o.data as unknown as Overview;
		ads = list.data;
		problem = '';
		status = 'ready';
	}

	/** The numbers at the top change with every status change; fetch them again quietly. */
	async function refreshNumbers() {
		const o = await run(api.GET('/api/ads/'));
		if (o.data) overview = o.data as unknown as Overview;
	}

	onMount(load);

	const settings = $derived(overview?.settings ?? null);
	const pending = $derived(ads.filter((a) => a.status === 'pending'));
	const own = $derived(ads.filter((a) => a.kind !== 'partner' && a.status !== 'pending' && a.status !== 'rejected'));
	const partners = $derived(ads.filter((a) => a.kind === 'partner' && (a.status === 'live' || a.status === 'paused')));
	const declined = $derived(ads.filter((a) => a.status === 'rejected'));
	const hasPartners = $derived(ads.some((a) => a.kind === 'partner' && a.status !== 'pending'));

	// ---- toast ---------------------------------------------------------------------------------------------------
	let toast = $state('');
	let toastTimer: ReturnType<typeof setTimeout> | undefined;
	function say(text: string) {
		toast = text;
		clearTimeout(toastTimer);
		toastTimer = setTimeout(() => (toast = ''), 3500);
	}

	function put(ad: Ad) {
		ads = ads.some((a) => a.id === ad.id) ? ads.map((a) => (a.id === ad.id ? ad : a)) : [ad, ...ads];
		refreshNumbers();
	}

	// ---- add and edit ----------------------------------------------------------------------------------------------
	let sheetOpen = $state(false);
	let editing = $state<Ad | null>(null);
	let newKind = $state<Kind>('own');

	function add(kind: Kind) {
		editing = null;
		newKind = kind;
		sheetOpen = true;
	}

	function edit(ad: Ad) {
		editing = ad;
		sheetOpen = true;
	}

	function saved(ad: Ad) {
		const isNew = !ads.some((a) => a.id === ad.id);
		put(ad);
		if (isNew) say(ad.status === 'pending' ? t('ads.toast.added_pending') : t('ads.toast.added'));
		else say(t('ads.toast.saved'));
	}

	function deleted(id: string) {
		ads = ads.filter((a) => a.id !== id);
		refreshNumbers();
		say(t('ads.toast.deleted'));
	}

	// ---- pause and resume ------------------------------------------------------------------------------------------
	let toggling = $state<string | null>(null);
	let actionProblem = $state('');

	async function toggle(ad: Ad) {
		if (toggling) return;
		toggling = ad.id;
		actionProblem = '';
		const next = ad.status === 'live' ? 'paused' : 'live';
		const res = await run(api.PATCH('/api/ads/items/{id}/', { params: { path: { id: ad.id } }, body: { status: next } }));
		toggling = null;
		if (!res.data) {
			actionProblem = sayProblem(res.problem);
			return;
		}
		put(res.data);
		say(next === 'paused' ? t('ads.toast.paused', { title: ad.title }) : t('ads.toast.resumed', { title: ad.title }));
	}

	// ---- approve and decline ---------------------------------------------------------------------------------------
	let deciding = $state<string | null>(null);
	let askDecline = $state<string | null>(null);

	async function decide(ad: Ad, approve: boolean) {
		if (deciding) return;
		deciding = ad.id;
		actionProblem = '';
		const res = await run(api.POST('/api/ads/items/{id}/decide/', { params: { path: { id: ad.id } }, body: { approve } }));
		deciding = null;
		askDecline = null;
		if (!res.data) {
			actionProblem = sayProblem(res.problem);
			return;
		}
		put(res.data);
		say(approve ? t('ads.toast.approved', { advertiser: ad.advertiser || ad.title }) : t('ads.toast.declined', { advertiser: ad.advertiser || ad.title }));
	}

	// ---- the numbers at the top --------------------------------------------------------------------------------------
	const SLOT_ICON: Record<string, string> = {
		customer_screen: 'M3.5 5.75c0-.69.56-1.25 1.25-1.25h14.5c.69 0 1.25.56 1.25 1.25v9.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-9.5ZM9 19.5h6M12 16.5v3',
		receipt: 'M6.5 3.5h11v17l-2.75-1.5L12 20.5l-2.75-1.5L6.5 20.5v-17ZM9.5 8h5M9.5 11.5h5M9.5 15h3',
		ebill: 'M7.75 3.5h8.5c.69 0 1.25.56 1.25 1.25v14.5c0 .69-.56 1.25-1.25 1.25h-8.5c-.69 0-1.25-.56-1.25-1.25V4.75c0-.69.56-1.25 1.25-1.25ZM10.5 17.5h3'
	};
</script>

<PageHeader eyebrow={business} {title} intro={t('ads.intro')}>
	{#snippet actions()}
		{#if screenItem && app.can('sales.checkout.use')}
			<Button variant="secondary" class="min-h-11" href={screenItem.href}>{t('ads.open_screen')}</Button>
		{/if}
		{#if canDesign && status === 'ready'}
			<Button class="min-h-11" onclick={() => add('own')}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M10.75 4.75a.75.75 0 0 0-1.5 0v4.5h-4.5a.75.75 0 0 0 0 1.5h4.5v4.5a.75.75 0 0 0 1.5 0v-4.5h4.5a.75.75 0 0 0 0-1.5h-4.5v-4.5Z" /></svg>
				{t('ads.add')}
			</Button>
		{/if}
	{/snippet}
</PageHeader>

{#if !app.session}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !canRead}
	<Notice kind="warning">{t('ads.no_access')}</Notice>
{:else if status === 'loading'}
	<div class="flex flex-col gap-4" aria-hidden="true">
		<div class="h-52 animate-pulse rounded-3xl bg-paper ring-1 ring-rule"></div>
		<div class="grid gap-4 md:grid-cols-2">
			<div class="h-96 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
			<div class="h-96 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
		</div>
	</div>
	<p class="sr-only" role="status">{t('common.loading')}</p>
{:else if status === 'error' || !overview}
	<div class="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-paper p-5 ring-1 ring-rule" role="alert">
		<p class="min-w-0 font-semibold text-danger">{problem || t('common.error')}</p>
		<Button variant="secondary" class="min-h-11" onclick={load}>{t('common.retry')}</Button>
	</div>
{:else}
	<div class="flex flex-col gap-8">
		{#if settings && !settings.enabled}
			<Notice kind="warning">{t('ads.off_notice')}</Notice>
		{/if}
		{#if problem}<Notice kind="danger">{problem}</Notice>{/if}

		<!-- This month: what partners paid, and where customers saw the ads. -->
		<section class="overflow-hidden rounded-3xl bg-accent text-on-dark shadow-md" aria-labelledby="ads-earned">
			<div class="grid gap-6 p-5 sm:p-7 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] lg:items-end">
				<div class="min-w-0">
					<h2 id="ads-earned" class="eyebrow !text-on-dark-2">{t('ads.hero.eyebrow')}</h2>
					<p class="mt-2 text-5xl leading-none font-extrabold tabular sm:text-6xl">{roundRupees(overview.earned_month_paise)}</p>
					<p class="mt-2 text-lg font-semibold text-on-dark-2">{t('ads.hero.from_partners')}</p>
					<p class="mt-4 flex flex-wrap gap-2 text-sm font-bold">
						<span class="inline-flex min-h-8 items-center gap-1.5 rounded-full bg-paper/15 px-3 ring-1 ring-white/25">
							<span class="size-1.5 rounded-full bg-paper" aria-hidden="true"></span>
							{t('ads.hero.live', { n: formatNumber(overview.live) })}
						</span>
						{#if overview.pending}
							<a href="#ads-waiting" class="inline-flex min-h-8 items-center rounded-full bg-paper px-3 text-accent-txt transition hover:bg-accent-100">
								{t('ads.hero.waiting', { n: formatNumber(overview.pending) })}
							</a>
						{/if}
					</p>
				</div>
				<div class="min-w-0">
					<p class="mb-2 text-sm font-semibold text-on-dark-2">{t('ads.hero.views', { n: formatNumber(overview.views_month) })}</p>
					<ul class="grid grid-cols-3 gap-2">
						{#each SLOTS as s (s)}
							<li class="flex min-w-0 flex-col gap-1 rounded-2xl bg-paper/12 p-3 ring-1 ring-white/20">
								<svg viewBox="0 0 24 24" class="size-5 text-on-dark-2" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
									><path d={SLOT_ICON[s]} /></svg
								>
								<span class="text-xl leading-tight font-extrabold tabular sm:text-2xl">{formatNumber(overview.views_by_slot?.[s] ?? 0)}</span>
								<span class="text-xs leading-snug font-semibold text-on-dark-2 sm:text-sm">{t(`ads.hero.slot.${s}`)}</span>
							</li>
						{/each}
					</ul>
				</div>
			</div>
		</section>

		{#if actionProblem}<Notice kind="danger">{actionProblem}</Notice>{/if}

		{#if pending.length}
			<section id="ads-waiting" class="scroll-mt-24" aria-labelledby="ads-waiting-title">
				<div class="mb-4">
					<h2 id="ads-waiting-title" class="text-2xl font-bold">{t('ads.waiting.title')}</h2>
					<p class="text-slate">{canAccept ? t('ads.waiting.intro') : t('ads.waiting.intro_staff')}</p>
				</div>
				<ul class="grid gap-4 md:grid-cols-2">
					{#each pending as ad (ad.id)}
						{@const slots = slotsOf(ad)}
						<li class="flex h-full min-w-0 flex-col overflow-hidden rounded-2xl bg-paper ring-2 ring-warning/30">
							<Previews ad={briefOf(ad)} {slots} {business} />
							<div class="flex flex-1 flex-col gap-3 p-4">
								<div class="min-w-0">
									<p class="truncate text-sm font-semibold text-slate">{ad.advertiser || t('ads.label.partner_plain')}</p>
									<h3 class="line-clamp-2 text-lg leading-snug font-bold break-words">{ad.title}</h3>
								</div>
								<dl class="mt-auto grid grid-cols-2 gap-2 rounded-xl bg-warning-100/60 p-3 text-sm">
									<div class="min-w-0">
										<dt class="text-xs font-semibold text-slate">{t('ads.waiting.offers')}</dt>
										<dd class="font-extrabold text-pretty">{payLabel(ad.pay, ad.rate_paise)}</dd>
									</div>
									<div class="min-w-0">
										<dt class="text-xs font-semibold text-slate">{t('ads.waiting.where')}</dt>
										<dd class="font-bold text-pretty">{slots.map(slotLabel).join(', ')}</dd>
									</div>
									<div class="min-w-0">
										<dt class="text-xs font-semibold text-slate">{t('ads.f.category')}</dt>
										<dd class="font-bold">{categoryLabel(ad.category ?? 'other')}</dd>
									</div>
									{#if ad.advertiser_contact}
										<div class="min-w-0">
											<dt class="text-xs font-semibold text-slate">{t('ads.f.contact')}</dt>
											<dd class="truncate font-bold">{ad.advertiser_contact}</dd>
										</div>
									{/if}
								</dl>
							</div>
							{#if canAccept}
								<div class="border-t border-rule p-3">
									{#if askDecline === ad.id}
										<div class="flex flex-col gap-2" role="alert">
											<p class="text-sm font-semibold text-ink-2">{t('ads.waiting.decline_confirm', { advertiser: ad.advertiser || ad.title })}</p>
											<div class="flex gap-2">
												<Button variant="danger" class="min-h-11 flex-1" loading={deciding === ad.id} onclick={() => decide(ad, false)}>{t('ads.waiting.decline_yes')}</Button>
												<Button variant="ghost" class="min-h-11 flex-1" onclick={() => (askDecline = null)}>{t('ads.waiting.keep')}</Button>
											</div>
										</div>
									{:else}
										<div class="flex gap-2">
											<Button class="min-h-11 flex-1" loading={deciding === ad.id} disabled={!!deciding} onclick={() => decide(ad, true)}>{t('ads.waiting.approve')}</Button>
											<Button variant="secondary" class="min-h-11 flex-1" disabled={!!deciding} onclick={() => (askDecline = ad.id)}>{t('ads.waiting.decline')}</Button>
										</div>
									{/if}
								</div>
							{/if}
						</li>
					{/each}
				</ul>
			</section>
		{/if}

		<section aria-labelledby="ads-own">
			<div class="mb-4 flex flex-wrap items-end justify-between gap-3">
				<div class="min-w-0">
					<h2 id="ads-own" class="text-2xl font-bold">{t('ads.own.title')}</h2>
					<p class="text-slate">{t('ads.own.intro')}</p>
				</div>
				{#if canDesign && own.length}<Button variant="secondary" class="min-h-11" onclick={() => add('own')}>{t('ads.own.add')}</Button>{/if}
			</div>
			{#if own.length}
				<ul class="grid gap-4 md:grid-cols-2">
					{#each own as ad (ad.id)}
						<AdTile {ad} {settings} {business} canEdit={canDesign} busy={toggling === ad.id} onedit={() => edit(ad)} ontoggle={() => toggle(ad)} />
					{/each}
				</ul>
			{:else}
				<div class="flex flex-col items-start gap-3 rounded-2xl border border-dashed border-rule-2 bg-paper/60 p-6">
					<p class="max-w-xl text-ink-2">{t('ads.own.empty')}</p>
					{#if canDesign}<Button class="min-h-11" onclick={() => add('own')}>{t('ads.own.add')}</Button>{/if}
				</div>
			{/if}
		</section>

		<section aria-labelledby="ads-partners">
			<div class="mb-4 flex flex-wrap items-end justify-between gap-3">
				<div class="min-w-0">
					<h2 id="ads-partners" class="text-2xl font-bold">{t('ads.partners.title')}</h2>
					<p class="text-slate">{t('ads.partners.intro')}</p>
				</div>
				{#if canDesign && partners.length}<Button variant="secondary" class="min-h-11" onclick={() => add('partner')}>{t('ads.partners.add')}</Button>{/if}
			</div>
			{#if settings && settings.enabled && !settings.partners && hasPartners}
				<div class="mb-4"><Notice kind="info">{t('ads.partners.off_notice')}</Notice></div>
			{/if}
			{#if partners.length}
				<ul class="grid gap-4 md:grid-cols-2">
					{#each partners as ad (ad.id)}
						<AdTile {ad} {settings} {business} canEdit={canDesign} busy={toggling === ad.id} onedit={() => edit(ad)} ontoggle={() => toggle(ad)} />
					{/each}
				</ul>
			{:else}
				<div class="flex flex-col items-start gap-3 rounded-2xl border border-dashed border-rule-2 bg-paper/60 p-6">
					<p class="max-w-xl text-ink-2">{t('ads.partners.empty')}</p>
					{#if canDesign}<Button class="min-h-11" onclick={() => add('partner')}>{t('ads.partners.add')}</Button>{/if}
				</div>
			{/if}

			{#if declined.length}
				<details class="group mt-4 rounded-2xl bg-paper ring-1 ring-rule">
					<summary class="flex min-h-12 cursor-pointer list-none items-center justify-between gap-3 px-4 font-semibold text-ink-2 [&::-webkit-details-marker]:hidden">
						{t('ads.declined.title', { n: formatNumber(declined.length) })}
						<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate transition group-open:rotate-180" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 8 4 4 4-4" /></svg>
					</summary>
					<ul class="divide-y divide-rule border-t border-rule">
						{#each declined as ad (ad.id)}
							<li class="flex items-center justify-between gap-3 px-4 py-3">
								<p class="min-w-0">
									<span class="block truncate font-semibold">{ad.advertiser || ad.title}</span>
									<span class="block truncate text-sm text-slate">{ad.title}</span>
								</p>
								{#if canDesign}<Button variant="ghost" class="min-h-11 shrink-0" onclick={() => edit(ad)}>{t('ads.declined.open')}</Button>{/if}
							</li>
						{/each}
					</ul>
				</details>
			{/if}
		</section>

		{#if settings}
			<SettingsCard {settings} canEdit={canDesign} onsaved={(o) => (overview = o)} />
		{/if}
	</div>

	<AdSheet bind:open={sheetOpen} ad={editing} kind={newKind} {business} {canAccept} onsaved={saved} ondeleted={deleted} />

	<div class="pointer-events-none fixed inset-x-4 bottom-4 z-30 flex justify-center" role="status" aria-live="polite">
		{#if toast}<p class="rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-paper shadow-lg">{toast}</p>{/if}
	</div>
{/if}
