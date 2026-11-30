<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import type { Dashboard, Target } from './types.ts';

	// Today's sales against the daily target. Hidden when there is no target and this person can't set one.
	let { dash, location, onsaved }: { dash: Dashboard; location: string; onsaved: () => void } = $props();

	let open = $state(false);
	let targets = $state<Target[] | null>(null);
	let scope = $state<'location' | 'whole'>('whole');
	let amount = $state('');
	let error = $state('');
	let saving = $state<'save' | 'remove' | null>(null);

	const canManage = $derived(app.can('business.settings.manage'));
	const target = $derived(dash.target_paise);
	const sales = $derived(dash.today.sales_paise);
	const pct = $derived(target ? (dash.target_progress_pct ?? (sales * 100) / target) : 0);
	const reached = $derived(!!target && sales >= target);
	const locationName = $derived(app.session?.locations.find((l) => l.id === location)?.name ?? '');
	const expected = $derived(dash.expected_by_close_paise);

	/** Whole rupees for money people type and read at a glance. */
	const whole = (paise: number) => Math.round(paise / 100) * 100;

	/** The saved target for the chosen scope, if any. */
	const current = $derived(
		targets?.find((x) => (scope === 'location' ? x.location === location : x.location === null)) ?? null
	);
	// With "All locations" picked and no whole-business target, the dashboard adds up the locations' targets.
	const isSum = $derived(!!target && !location && targets !== null && !targets.some((x) => x.location === null));

	async function loadTargets() {
		try {
			const { data } = await api.GET('/api/home/targets/');
			targets = data ?? [];
		} catch {
			targets = [];
		}
	}

	async function openSheet() {
		error = '';
		scope = location ? 'location' : 'whole';
		amount = '';
		open = true;
		await loadTargets();
		fill();
	}

	function fill() {
		amount = current ? String(Math.round(current.amount_paise / 100)) : '';
	}

	async function save(remove = false) {
		error = '';
		const value = remove ? 0 : Number(amount.replace(/[,\s₹]/g, ''));
		if (!remove && (!amount.trim() || !Number.isFinite(value) || value < 0)) {
			error = t('home.target.invalid');
			return;
		}
		saving = remove || value === 0 ? 'remove' : 'save';
		try {
			const { data, error: err } = await api.PUT('/api/home/targets/', {
				body: { location: scope === 'location' ? location : null, amount_paise: Math.round(value * 100) }
			});
			if (data) {
				targets = data;
				open = false;
				onsaved();
			} else error = readError(err).message || t('common.error');
		} catch {
			error = t('home.feed.network');
		}
		saving = null;
	}

	onMount(loadTargets);

	function onsubmit(event: SubmitEvent) {
		event.preventDefault();
		save();
	}
</script>

{#if target !== null || canManage}
	<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="home-target">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0">
				<h2 id="home-target" class="text-sm font-semibold text-slate">{t('home.target.title')}</h2>
				{#if target}
					<p class="mt-1 text-2xl font-extrabold">
						{rupees(sales, { decimals: false })}
						<span class="text-base font-semibold text-slate">{t('home.target.of', { target: rupees(target, { decimals: false }) })}</span>
					</p>
				{:else}
					<p class="mt-1 text-ink-2">{t('home.target.none')}</p>
				{/if}
			</div>
			{#if canManage}
				<Button variant="secondary" onclick={openSheet}>{target ? t('home.target.change') : t('home.target.set')}</Button>
			{/if}
		</div>

		{#if target}
			<div
				class="mt-4 h-3 rounded-full bg-surface"
				role="progressbar"
				aria-labelledby="home-target"
				aria-valuemin={0}
				aria-valuemax={100}
				aria-valuenow={Math.round(Math.min(100, pct))}
				aria-valuetext={`${formatNumber(pct)}%`}
			>
				<div class="h-3 rounded-full {reached ? 'bg-success' : 'bg-ink-2'}" style="width: {Math.min(100, Math.max(pct, pct > 0 ? 2 : 0))}%"></div>
			</div>
			<div class="mt-2 flex items-baseline justify-between gap-4 text-sm">
				{#if reached}
					<p class="flex items-center gap-1.5 font-bold text-success">
						<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="currentColor" aria-hidden="true"
							><path
								d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z"
							/></svg
						>
						{t('home.target.reached')}
					</p>
				{:else}
					<p class="font-bold">{t('home.target.to_go', { amount: rupees(whole(target - sales)) })}</p>
				{/if}
				<p class="text-slate tabular">{formatNumber(pct)}%</p>
			</div>
			<!-- the pace against the target, from the normal day for this weekday (words, not only colour) -->
			{#if !reached && expected !== null}
				<p class="mt-1 text-sm font-semibold {expected >= target ? 'text-success' : 'text-warning'}">
					{expected >= target ? t('home.target.on_track') : t('home.target.short', { amount: rupees(whole(target - expected)) })}
				</p>
			{/if}
			{#if isSum}<p class="mt-1 text-xs text-slate">{t('home.target.sum_note')}</p>{/if}
		{/if}
	</section>
{/if}

<Sheet bind:open title={t('home.target.sheet_title')}>
	<form class="flex flex-col gap-4" {onsubmit}>
		<p class="text-sm text-slate">{t('home.target.intro')}</p>
		{#if location}
			<fieldset class="flex flex-col gap-2">
				<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('home.target.for')}</legend>
				<label class="flex cursor-pointer items-center gap-3 rounded-xl px-4 py-3 ring-1 {scope === 'location' ? 'ring-ink' : 'ring-rule'}">
					<input type="radio" name="target-scope" value="location" class="size-4 accent-ink" bind:group={scope} onchange={fill} />
					<span class="font-semibold">{t('home.target.location', { name: locationName })}</span>
				</label>
				<label class="flex cursor-pointer items-center gap-3 rounded-xl px-4 py-3 ring-1 {scope === 'whole' ? 'ring-ink' : 'ring-rule'}">
					<input type="radio" name="target-scope" value="whole" class="size-4 accent-ink" bind:group={scope} onchange={fill} />
					<span class="font-semibold">{t('home.target.whole')}</span>
				</label>
			</fieldset>
		{:else}
			<p class="text-sm font-semibold text-ink-2">{t('home.target.for_whole')}</p>
		{/if}

		<Field id="target-amount" label={t('home.target.amount')} hint={t('home.target.hint')} {error}>
			<div class="relative">
				<span class="pointer-events-none absolute inset-y-0 left-3 flex items-center font-semibold text-slate" aria-hidden="true">₹</span>
				<input
					id="target-amount"
					class="input pl-7 tabular"
					inputmode="numeric"
					autocomplete="off"
					placeholder={targets === null ? t('common.loading') : '20000'}
					bind:value={amount}
					aria-invalid={!!error}
				/>
			</div>
		</Field>

		<div class="flex flex-wrap items-center justify-between gap-2">
			{#if current}
				<Button variant="danger" loading={saving === 'remove'} disabled={saving !== null} onclick={() => save(true)}>{t('home.target.remove')}</Button>
			{:else}
				<span></span>
			{/if}
			<div class="flex gap-2">
				<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
				<Button type="submit" loading={saving === 'save'} disabled={saving !== null || targets === null}>{t('common.save')}</Button>
			</div>
		</div>
	</form>
</Sheet>
