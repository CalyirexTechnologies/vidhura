<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, dateOf, points, problem, type MemberPoints } from './loyalty.ts';

	// One customer's points: the balance, what it's worth, the history, and (for the owner) adding or taking
	// away points with a reason.
	let {
		open = $bindable(false),
		member,
		onchanged
	}: { open?: boolean; member: { id: string; name: string } | null; onchanged: () => void } = $props();

	const canAdjust = $derived(app.can('loyalty.programs.manage'));

	let data = $state<MemberPoints | null>(null);
	let loading = $state(false);
	let error = $state('');

	let way = $state<'add' | 'take'>('add');
	let amount = $state('');
	let note = $state('');
	let busy = $state(false);
	let formError = $state('');
	let done = $state('');

	async function load(id: string) {
		loading = true;
		error = '';
		const res = await call(api.GET('/api/loyalty/customers/{customer_id}/', { params: { path: { customer_id: id } } }));
		loading = false;
		if (res.data) data = res.data as unknown as MemberPoints;
		else error = problem(res);
	}

	$effect(() => {
		if (!open || !member) return;
		const id = member.id;
		untrack(() => {
			data = null;
			amount = '';
			note = '';
			way = 'add';
			formError = '';
			done = '';
			load(id);
		});
	});

	async function adjust(event: SubmitEvent) {
		event.preventDefault();
		if (!member) return;
		formError = '';
		done = '';
		const n = Math.round(Number(amount));
		if (!Number.isFinite(n) || n <= 0) {
			formError = t('loy.member.need_points');
			return;
		}
		if (!note.trim()) {
			formError = t('loy.member.need_reason');
			return;
		}
		busy = true;
		const pts = way === 'add' ? n : -n;
		const res = await call(api.POST('/api/loyalty/customers/{customer_id}/', { params: { path: { customer_id: member.id } }, body: { points: pts, note: note.trim() } }));
		busy = false;
		if (res.data) {
			data = res.data as unknown as MemberPoints;
			done = way === 'add' ? t('loy.member.added', { points: points(n) }) : t('loy.member.taken', { points: points(n) });
			amount = '';
			note = '';
			onchanged();
		} else {
			const { message, fields } = readError(res.error);
			formError = fields.points || fields.note || message || problem(res);
		}
	}

	const WAYS = ['add', 'take'] as const;
	const kindTone: Record<string, string> = { redeem: 'text-accent-txt', reversal: 'text-slate', adjust: 'text-info' };
</script>

<Sheet bind:open title={member?.name || t('loy.no_name')}>
	<div class="flex flex-col gap-5">
		{#if error}<Notice kind="danger">{error}</Notice>{/if}
		{#if loading && !data}
			<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
				<div class="h-20 animate-pulse rounded-2xl bg-wash"></div>
				<div class="h-40 animate-pulse rounded-2xl bg-wash"></div>
			</div>
		{:else if data}
			<div class="rounded-2xl bg-wash p-4">
				<p class="text-sm font-semibold text-slate">{t('loy.member.balance')}</p>
				<p class="text-3xl font-extrabold tabular">{points(data.points)}</p>
				<p class="text-sm text-ink-2">{t('loy.member.worth', { value: rupees(data.value_paise) })}</p>
			</div>

			{#if canAdjust}
				<form class="flex flex-col gap-3" onsubmit={adjust} novalidate>
					<h3 class="font-extrabold">{t('loy.member.adjust')}</h3>
					<div class="grid grid-cols-2 gap-1 rounded-xl bg-surface p-1" role="radiogroup" aria-label={t('loy.member.adjust')}>
						{#each WAYS as w (w)}
							<button
								type="button"
								role="radio"
								aria-checked={way === w}
								onclick={() => (way = w)}
								class="min-h-10 rounded-lg px-3 text-sm font-bold transition {way === w ? 'bg-paper text-ink shadow-sm' : 'text-ink-2'}"
							>{t(`loy.member.${w}`)}</button>
						{/each}
					</div>
					<div class="flex flex-col gap-1.5">
						<label for="loy-adjust-points" class="text-sm font-semibold text-ink-2">{t('loy.member.how_many')}</label>
						<input id="loy-adjust-points" class="input tabular" type="number" inputmode="numeric" min="1" bind:value={amount} />
					</div>
					<div class="flex flex-col gap-1.5">
						<label for="loy-adjust-note" class="text-sm font-semibold text-ink-2">{t('loy.member.reason')}</label>
						<input id="loy-adjust-note" class="input" maxlength="200" placeholder={t('loy.member.reason_hint')} bind:value={note} />
					</div>
					{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
					{#if done}<Notice kind="success">{done}</Notice>{/if}
					<div class="flex justify-end"><Button type="submit" loading={busy}>{t('loy.member.save')}</Button></div>
				</form>
			{/if}

			<section aria-labelledby="loy-member-history">
				<h3 id="loy-member-history" class="mb-2 font-extrabold">{t('loy.member.history')}</h3>
				{#if !data.entries.length}
					<p class="text-sm text-slate">{t('loy.member.no_history')}</p>
				{:else}
					<ul class="flex flex-col divide-y divide-rule">
						{#each data.entries as e (e.id)}
							<li class="flex items-baseline justify-between gap-3 py-2.5 text-sm">
								<span class="min-w-0">
									<span class="block font-semibold {kindTone[e.kind] ?? ''}">{t(`loy.kind.${e.kind}`)}</span>
									<span class="block truncate text-xs text-slate">{dateOf(e.created_at)}{e.note ? ` · ${e.note}` : ''}</span>
								</span>
								<span class="shrink-0 font-extrabold tabular {e.points < 0 ? 'text-accent-txt' : 'text-success'}">{e.points > 0 ? '+' : '−'}{formatNumber(Math.abs(e.points))}</span>
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		{/if}
	</div>
</Sheet>
