<script lang="ts">
	import { untrack } from 'svelte';
	import MarkWatermark from '#lib/ui/MarkWatermark.svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, percent } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import LoadError from './LoadError.svelte';
	import MemberSheet from './MemberSheet.svelte';
	import { call, points, problem, roundRupees, type Overview, type Tab } from './loyalty.ts';

	// What the programme is doing for the business, in the AI's red, written on the device from the numbers
	// (no AI call). Then the figures, members' bills against everyone's, and the members with the most points.
	let { ongo }: { ongo: (tab: Tab) => void } = $props();

	const DAYS = [7, 30, 90, 365];

	let days = $state(30);
	let view = $state<Overview | null>(null);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let error = $state('');
	let seq = 0;

	let member = $state<{ id: string; name: string } | null>(null);
	let sheetOpen = $state(false);

	const canManage = $derived(app.can('loyalty.programs.manage'));
	const canOpen = $derived(canManage || app.can('loyalty.rewards.redeem') || app.can('customers.records.view'));

	async function load(d: number) {
		const mine = ++seq;
		const res = await call(api.GET('/api/loyalty/overview/', { params: { query: { days: d } } }));
		if (mine !== seq) return;
		if (res.data) {
			view = res.data as unknown as Overview;
			status = 'ready';
			error = '';
		} else {
			error = problem(res);
			status = 'error';
		}
	}

	$effect(() => {
		const d = days;
		untrack(() => {
			status = 'loading';
			load(d);
		});
	});

	const summary = $derived.by(() => {
		if (!view) return [] as string[];
		const v = view;
		const out: string[] = [];
		if (!v.active) {
			out.push(t('loy.ai.off'));
			if (v.points_outstanding) out.push(t('loy.ai.off_held', { members: formatNumber(v.members), points: points(v.points_outstanding), value: roundRupees(v.liability_paise) }));
			else out.push(t('loy.ai.off_why'));
			return out;
		}
		if (!v.members) return [t('loy.ai.no_members')];
		out.push(
			t(v.members === 1 ? 'loy.ai.held_one' : 'loy.ai.held', { members: formatNumber(v.members), points: points(v.points_outstanding), value: roundRupees(v.liability_paise) })
		);
		if (v.member_average_bill_paise && v.average_bill_paise) {
			const m = v.member_average_bill_paise;
			const all = v.average_bill_paise;
			out.push(
				Math.abs(m - all) * 100 < all
					? t('loy.ai.bills_same', { all: roundRupees(all) })
					: t('loy.ai.bills', { member: roundRupees(m), all: roundRupees(all) })
			);
		}
		if (v.member_share_of_sales_pct !== null) out.push(t('loy.ai.share', { pct: percent(v.member_share_of_sales_pct) }));
		out.push(
			v.redemptions
				? t('loy.ai.recent', { days: formatNumber(v.days), earned: points(v.earned_points), used: points(v.used_points), times: formatNumber(v.redemptions) })
				: t('loy.ai.recent_none_used', { days: formatNumber(v.days), earned: points(v.earned_points) })
		);
		return out;
	});

	const compare = $derived.by(() => {
		const m = view?.member_average_bill_paise ?? null;
		const a = view?.average_bill_paise ?? null;
		if (!m || !a) return null;
		const max = Math.max(m, a);
		const diff = ((m - a) * 100) / a;
		return { m, a, mw: (m * 100) / max, aw: (a * 100) / max, diff };
	});

	function open(id: string, name: string) {
		member = { id, name };
		sheetOpen = true;
	}

	const tile = 'flex min-h-24 flex-col justify-between gap-1 rounded-2xl bg-paper p-4 ring-1 ring-rule';
</script>

{#if status === 'error' && !view}
	<LoadError message={error} onretry={() => ((status = 'loading'), load(days))} />
{:else}
	<section class="mb-6 overflow-hidden rounded-2xl bg-paper ring-1 ring-accent-200" aria-labelledby="loy-ai" aria-busy={status === 'loading'}>
		<div class="relative overflow-hidden bg-accent p-5 text-on-dark sm:p-7">
			<div class="relative max-w-2xl">
				<h2 id="loy-ai" class="eyebrow mb-3 !text-on-dark-2">{t('loy.ai.eyebrow')}</h2>
				{#if !view}
					<p class="flex items-center gap-2 text-lg font-semibold text-on-dark-2" role="status">
						<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
						{t('loy.ai.loading')}
					</p>
				{:else}
					<p class="text-lg leading-snug font-extrabold sm:text-xl">
						{#each summary as sentence, i (i)}<span class={i === 0 ? '' : 'font-bold text-on-dark-2'}>{sentence}</span>{' '}{/each}
					</p>
				{/if}
				{#if view && canManage}
					<div class="mt-5 flex flex-wrap gap-2">
						<button
							type="button"
							class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 py-2.5 text-sm font-bold text-accent-txt transition hover:bg-accent-100"
							onclick={() => ongo('rules')}
						>{view.active ? t('loy.ai.see_rules') : t('loy.ai.turn_on')}</button>
					</div>
				{/if}
			</div>
			<MarkWatermark class="pointer-events-none absolute -right-6 -bottom-8 size-40 opacity-20" />
		</div>
	</section>

	{#if error}<div class="mb-4"><LoadError message={error} onretry={() => load(days)} /></div>{/if}

	<div class="mb-4 flex flex-wrap items-center gap-2" role="group" aria-label={t('loy.days.label')}>
		<span class="text-sm font-semibold text-ink-2">{t('loy.days.label')}</span>
		{#each DAYS as d (d)}
			<button
				type="button"
				aria-pressed={days === d}
				onclick={() => (days = d)}
				class="min-h-10 rounded-full px-3.5 text-sm font-bold ring-1 transition {days === d ? 'bg-ink text-paper ring-ink' : 'bg-paper text-ink-2 ring-rule hover:ring-rule-2'}"
			>{t('loy.days.n', { n: formatNumber(d) })}</button>
		{/each}
	</div>

	{#if !view}
		<div class="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-hidden="true">
			{#each [0, 1, 2, 3] as i (i)}<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
		</div>
	{:else}
		<div class="mb-6 grid grid-cols-2 gap-3 transition-opacity sm:grid-cols-4 {status === 'loading' ? 'opacity-60' : ''}">
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('loy.tile.members')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(view.members)}</span>
			</div>
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('loy.tile.outstanding')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(view.points_outstanding)}</span>
				<span class="text-xs text-slate">{t('loy.tile.worth', { value: roundRupees(view.liability_paise) })}</span>
			</div>
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('loy.tile.earned')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(view.earned_points)}</span>
				<span class="text-xs text-slate">{t('loy.tile.in_days', { n: formatNumber(view.days) })}</span>
			</div>
			<div class={tile}>
				<span class="text-sm font-semibold text-slate">{t('loy.tile.used')}</span>
				<span class="text-2xl font-extrabold tabular">{formatNumber(view.used_points)}</span>
				<span class="text-xs text-slate">{view.redemptions === 1 ? t('loy.tile.bills_one') : t('loy.tile.bills', { n: formatNumber(view.redemptions) })}</span>
			</div>
		</div>

		<div class="grid gap-4 lg:grid-cols-2">
			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="loy-bills">
				<h2 id="loy-bills" class="text-lg font-extrabold">{t('loy.bills.title')}</h2>
				{#if compare}
					<p class="mt-1 text-sm text-ink-2">
						{compare.diff >= 1
							? t('loy.bills.more', { pct: percent(compare.diff) })
							: compare.diff <= -1
								? t('loy.bills.less', { pct: percent(-compare.diff) })
								: t('loy.bills.same')}
					</p>
					<dl class="mt-4 flex flex-col gap-3">
						<div>
							<div class="flex items-baseline justify-between gap-3 text-sm">
								<dt class="font-semibold">{t('loy.bills.members')}</dt>
								<dd class="font-extrabold tabular">{roundRupees(compare.m)}</dd>
							</div>
							<div class="mt-1 h-3 overflow-hidden rounded-full bg-surface"><div class="h-full rounded-full bg-accent" style="width: {compare.mw}%"></div></div>
						</div>
						<div>
							<div class="flex items-baseline justify-between gap-3 text-sm">
								<dt class="font-semibold">{t('loy.bills.everyone')}</dt>
								<dd class="font-extrabold tabular">{roundRupees(compare.a)}</dd>
							</div>
							<div class="mt-1 h-3 overflow-hidden rounded-full bg-surface"><div class="h-full rounded-full bg-ink-2" style="width: {compare.aw}%"></div></div>
						</div>
					</dl>
					{#if view.member_share_of_sales_pct !== null}
						<p class="mt-4 text-sm text-slate">{t('loy.bills.share', { pct: percent(view.member_share_of_sales_pct), days: formatNumber(view.days) })}</p>
					{/if}
				{:else}
					<p class="mt-2 text-sm text-slate">{t('loy.bills.none')}</p>
				{/if}
			</section>

			<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="loy-top">
				<h2 id="loy-top" class="text-lg font-extrabold">{t('loy.top.title')}</h2>
				{#if !view.top_members.length}
					<p class="mt-2 text-sm text-slate">{t('loy.top.none')}</p>
				{:else}
					<ol class="mt-2 flex flex-col divide-y divide-rule">
						{#each view.top_members as m, i (m.customer_id)}
							<li>
								{#if canOpen}
									<button type="button" class="flex min-h-12 w-full items-center gap-3 py-2 text-left hover:bg-wash" onclick={() => open(m.customer_id, m.name)}>
										<span class="grid size-7 shrink-0 place-items-center rounded-full bg-accent-100 text-xs font-extrabold text-accent-txt">{i + 1}</span>
										<span class="min-w-0 flex-1 truncate font-semibold">{m.name || t('loy.no_name')}</span>
										<span class="shrink-0 text-right">
											<span class="block font-extrabold tabular">{points(m.points)}</span>
											<span class="block text-xs text-slate tabular">{roundRupees(m.points * view.point_value_paise)}</span>
										</span>
									</button>
								{:else}
									<div class="flex min-h-12 items-center gap-3 py-2">
										<span class="grid size-7 shrink-0 place-items-center rounded-full bg-accent-100 text-xs font-extrabold text-accent-txt">{i + 1}</span>
										<span class="min-w-0 flex-1 truncate font-semibold">{m.name || t('loy.no_name')}</span>
										<span class="shrink-0 font-extrabold tabular">{points(m.points)}</span>
									</div>
								{/if}
							</li>
						{/each}
					</ol>
				{/if}
			</section>
		</div>
	{/if}
{/if}

<MemberSheet bind:open={sheetOpen} {member} onchanged={() => load(days)} />
