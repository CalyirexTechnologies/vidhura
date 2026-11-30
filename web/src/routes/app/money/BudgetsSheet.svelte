<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { MAINS, call, mainLabel, problem, rupeeInput, toPaise, whole, type Main } from './money.ts';

	// A monthly spending limit for each expense group, for the whole business. Empty or 0 removes it.
	let {
		open = $bindable(false),
		spent,
		monthName,
		onsaved
	}: { open?: boolean; spent: Partial<Record<Main, number>>; monthName: string; onsaved: () => void } = $props();

	let saved = $state<Partial<Record<Main, number>>>({});
	let values = $state<Record<string, string>>({});
	let loading = $state(false);
	let error = $state('');
	let busy = $state(false);

	async function load() {
		loading = true;
		error = '';
		const res = await call(api.GET('/api/money/budgets/'));
		loading = false;
		if (!res.data) {
			error = problem(res);
			return;
		}
		saved = Object.fromEntries(res.data.map((b) => [b.main, b.amount_paise]));
		values = Object.fromEntries(MAINS.map((m) => [m, rupeeInput(saved[m] ?? 0)]));
	}

	$effect(() => {
		if (open) untrack(load);
	});

	async function save(event: SubmitEvent) {
		event.preventDefault();
		error = '';
		const changed = MAINS.filter((m) => toPaise(values[m] ?? '') !== (saved[m] ?? 0));
		if (!changed.length) {
			open = false;
			return;
		}
		busy = true;
		for (const main of changed) {
			const res = await call(api.PUT('/api/money/budgets/', { body: { main, amount_paise: toPaise(values[main] ?? '') } }));
			if (!res.data) {
				busy = false;
				error = `${mainLabel(main)}: ${problem(res)}`;
				return;
			}
			saved = Object.fromEntries(res.data.map((b) => [b.main, b.amount_paise]));
		}
		busy = false;
		open = false;
		onsaved();
	}
</script>

<Sheet bind:open title={t('money.budgets.title')}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		<p class="text-sm text-slate">{t('money.budgets.intro')}</p>
		{#if error}<Notice kind="danger">{error}</Notice>{/if}
		{#if loading}
			<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
				{#each [0, 1, 2, 3] as i (i)}<div class="h-12 animate-pulse rounded-xl bg-wash"></div>{/each}
			</div>
		{:else}
			<ul class="flex flex-col divide-y divide-rule">
				{#each MAINS as main (main)}
					<li class="flex items-center justify-between gap-3 py-2">
						<label for="budget-{main}" class="min-w-0">
							<span class="block text-sm font-semibold">{mainLabel(main)}</span>
							<span class="block text-xs text-slate tabular">{t('money.budgets.spent', { month: monthName, amount: rupees(whole(spent[main] ?? 0)) })}</span>
						</label>
						<div class="relative w-32 shrink-0">
							<span class="pointer-events-none absolute inset-y-0 left-3 flex items-center text-sm text-slate" aria-hidden="true">₹</span>
							<input id="budget-{main}" class="input pl-7 text-right tabular" inputmode="decimal" autocomplete="off" placeholder={t('money.budgets.none')} bind:value={values[main]} />
						</div>
					</li>
				{/each}
			</ul>
		{/if}
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy} disabled={loading}>{t('money.budgets.save')}</Button>
		</div>
	</form>
</Sheet>
