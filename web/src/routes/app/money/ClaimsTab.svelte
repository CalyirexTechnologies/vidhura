<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import LoadError from './LoadError.svelte';
	import ExpenseForm from './ExpenseForm.svelte';
	import ExpenseRow from './ExpenseRow.svelte';
	import { call, problem, type Expense } from './money.ts';

	// For people who can only claim: money they spent for the business, and where each claim stands.
	let { location }: { location: string } = $props();

	let list = $state<Expense[]>([]);
	let loading = $state(true);
	let error = $state('');
	let note = $state<{ kind: 'success' | 'warning'; text: string } | null>(null);
	let formOpen = $state(false);

	async function load() {
		const res = await call(api.GET('/api/money/expenses/', { params: { query: { kind: 'claim' } } }));
		loading = false;
		if (res.data) {
			list = res.data;
			error = '';
		} else error = problem(res);
	}

	onMount(load);

	const owed = $derived(list.filter((e) => e.status === 'pending' || (e.status === 'approved' && !e.paid_back_at)).reduce((s, e) => s + e.amount_paise, 0));
	const waiting = $derived(list.filter((e) => e.status === 'pending').length);

	function saved(_e: Expense, warning: string) {
		note = warning ? { kind: 'warning', text: warning } : { kind: 'success', text: t('money.claim_sent') };
		load();
	}
</script>

{#if list.length}
	<div class="mb-5"><Button onclick={() => (formOpen = true)}>{t('money.add_claim')}</Button></div>
{/if}

{#if note}<div class="mb-4"><Notice kind={note.kind}>{note.text}</Notice></div>{/if}
{#if error}<div class="mb-4"><LoadError message={error} onretry={load} /></div>{/if}

{#if loading}
	<div class="flex flex-col gap-3" aria-busy="true" aria-label={t('common.loading')}>
		{#each [0, 1] as i (i)}<div class="h-20 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
{:else if error && !list.length}
	<!-- the error above says what went wrong -->
{:else if !list.length}
	<div class="flex flex-col items-center gap-3 rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="text-slate">{t('money.claims.empty')}</p>
		<Button onclick={() => (formOpen = true)}>{t('money.add_claim')}</Button>
	</div>
{:else}
	<ul class="mb-4 grid grid-cols-2 gap-3">
		<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
			<p class="text-sm text-slate">{t('money.claims.owed')}</p>
			<p class="mt-1 text-xl font-extrabold tabular">{rupees(owed)}</p>
		</li>
		<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule">
			<p class="text-sm text-slate">{t('money.claims.waiting')}</p>
			<p class="mt-1 text-xl font-extrabold tabular">{formatNumber(waiting)}</p>
		</li>
	</ul>
	<h2 class="eyebrow mb-2">{t('money.claims.mine')}</h2>
	<ul class="divide-y divide-rule rounded-2xl bg-paper ring-1 ring-rule">
		{#each list as e (e.id)}<ExpenseRow expense={e} showDate mine />{/each}
	</ul>
{/if}

<ExpenseForm bind:open={formOpen} kinds={['claim']} {location} onsaved={saved} />
