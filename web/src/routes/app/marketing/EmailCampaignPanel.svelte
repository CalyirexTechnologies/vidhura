<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { run, sayProblem, type Campaign } from './marketing.ts';

	// An email campaign's honest numbers (backend marketing/emailing.py email_stats): what can be counted (attempted,
	// accepted by the mail server, held, failed, clicks, unsubscribes) apart from what can't yet (delivered, bounced,
	// opens), each with what it means; and, on request, every person with what happened to their email.
	type Metric = { key: string; label: string; value: number | null; tracked: boolean; note: string };
	type Stats = { queued: number; metrics: Metric[] };
	type Row = { id: string; email: string; name: string; status: string; error: string; clicked_at: string | null; unsubscribed_at: string | null };

	let { campaign }: { campaign: Campaign } = $props();

	const stats = $derived(campaign.email_stats as unknown as Stats);
	const counted = $derived((stats?.metrics ?? []).filter((m) => m.tracked && (m.key !== 'held' || (m.value ?? 0) > 0)));
	const uncounted = $derived((stats?.metrics ?? []).filter((m) => !m.tracked));

	let rows = $state<Row[] | null>(null);
	let open = $state(false);
	let problem = $state('');

	async function toggle() {
		open = !open;
		if (!open || rows) return;
		const res = await run(api.GET('/api/marketing/campaigns/{id}/recipients/', { params: { path: { id: campaign.id } } }));
		if (res.data) rows = res.data as unknown as Row[];
		else problem = sayProblem(res.problem);
	}
</script>

{#if stats?.metrics}
	<div class="flex flex-col gap-3 rounded-xl bg-wash p-3 text-sm">
		{#if stats.queued}<p class="font-bold">{t('mkt.em.queued', { n: formatNumber(stats.queued) })}</p>{/if}
		<div>
			<p class="mb-1.5 text-xs font-bold tracking-wide text-slate uppercase">{t('mkt.em.counted')}</p>
			<dl class="grid grid-cols-2 gap-2 sm:grid-cols-3">
				{#each counted as m (m.key)}
					<div class="rounded-lg bg-paper px-3 py-2 ring-1 ring-rule" title={m.note}>
						<dt class="text-xs text-slate">{tFirst([`mkt.em.m.${m.key}`], m.label)}</dt>
						<dd class="text-lg font-extrabold tabular">{formatNumber(m.value ?? 0)}</dd>
					</div>
				{/each}
			</dl>
		</div>
		<div>
			<p class="mb-1.5 text-xs font-bold tracking-wide text-slate uppercase">{t('mkt.em.not_counted')}</p>
			<ul class="flex flex-col gap-1.5">
				{#each uncounted as m (m.key)}
					<li class="text-xs text-ink-2"><span class="font-bold">{tFirst([`mkt.em.m.${m.key}`], m.label)}: {t('mkt.em.not_tracked')}.</span> {m.note}</li>
				{/each}
			</ul>
		</div>
		<button type="button" class="self-start text-sm font-bold text-accent-txt underline underline-offset-2" aria-expanded={open} onclick={toggle}>
			{open ? t('mkt.em.hide_recipients') : t('mkt.em.recipients')}
		</button>
		{#if open}
			{#if problem}
				<p class="text-danger">{problem}</p>
			{:else if !rows}
				<p class="text-slate">{t('common.loading')}</p>
			{:else}
				<ul class="flex max-h-72 flex-col divide-y divide-rule overflow-y-auto rounded-lg bg-paper ring-1 ring-rule">
					{#each rows as r (r.id)}
						<li class="flex flex-wrap items-baseline gap-x-2 px-3 py-2">
							<span class="min-w-0 flex-1 [overflow-wrap:anywhere]">{r.name ? `${r.name} · ` : ''}{r.email}</span>
							<span class="text-xs font-bold">{t(`mkt.em.r.${r.status}`)}</span>
							{#if r.clicked_at}<span class="text-xs text-slate">{t('mkt.em.clicked')}</span>{/if}
							{#if r.unsubscribed_at}<span class="text-xs text-slate">{t('mkt.em.unsubscribed')}</span>{/if}
							{#if r.error}<span class="w-full text-xs text-slate">{r.error}</span>{/if}
						</li>
					{/each}
				</ul>
			{/if}
		{/if}
	</div>
{/if}
