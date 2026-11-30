<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import EmailCampaignPanel from './EmailCampaignPanel.svelte';
	import {
		audienceLabel,
		cameBack,
		countingLabel,
		dateLabel,
		personalise,
		reachLabel,
		roundRupees,
		run,
		sayProblem,
		timesBack,
		type Campaign,
		type CampaignResults
	} from './marketing.ts';

	// One campaign, WhatsApp or email: who it went to and what it brought back. A draft can be sent (after a "Send to
	// N customers?") or cancelled. Until the WhatsApp templates are approved the server logs messages instead of
	// sending; it still answers "sent", and so does this screen. Email says so plainly: until email is connected the
	// server keeps each email as a preview, and the card reads "Saved as previews".
	let {
		campaign,
		price,
		emailReady = false,
		onchanged
	}: { campaign: Campaign; price: number; emailReady?: boolean; onchanged: (c: Campaign) => void } = $props();

	const canSend = $derived(app.can('marketing.campaigns.send'));
	const results = $derived(campaign.results as unknown as CampaignResults);
	const email = $derived(campaign.channel === 'email');
	/** Emails are free. */
	const estimate = $derived(email ? 0 : campaign.audience_size * price);
	/** Sent by email while email isn't connected: kept as previews, nothing went out. */
	const previews = $derived(email && campaign.status === 'sent' && !emailReady);
	const who = (n: number) => reachLabel(n, campaign.channel);

	/** This month's marketing budget with this campaign's estimated cost (drafts only, from the server). */
	const budget = $derived(campaign.budget as { line?: string; over_after?: boolean } | null);
	/** The server held the send back: it would take marketing past this month's budget. */
	let overBudget = $state<{ message: string; canOverride: boolean } | null>(null);

	let confirming = $state<'send' | 'cancel' | null>(null);
	let busy = $state(false);
	let problem = $state('');
	let done = $state('');
	/** Previews are not news to celebrate: nothing went out. */
	let doneKind = $state<'success' | 'info'>('success');

	const when = { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' } as const;

	/** Email: the server's preview (the exact email, the daily limit, the fingerprint to approve with). */
	type Preview = { html: string; fingerprint: string; left_today: number; daily_cap: number; days_to_send: number | null; checks: string[] };
	let preview = $state<Preview | null>(null);

	async function askToSend() {
		confirming = 'send';
		problem = '';
		if (!email) return;
		preview = null;
		const res = await run(api.GET('/api/marketing/campaigns/{id}/preview/', { params: { path: { id: campaign.id } } }));
		if (res.data) preview = res.data as unknown as Preview;
		else problem = sayProblem(res.problem);
	}

	async function stop() {
		busy = true;
		problem = '';
		const res = await run(api.POST('/api/marketing/campaigns/{id}/cancel/', { params: { path: { id: campaign.id } } }));
		busy = false;
		if (res.data) onchanged(res.data);
		else problem = sayProblem(res.problem);
	}

	async function send(overBudgetOk = false) {
		busy = true;
		problem = '';
		overBudget = null;
		const attempt = await api.POST('/api/marketing/campaigns/{id}/send/', {
			params: { path: { id: campaign.id } },
			body: { ...(email && preview ? { fingerprint: preview.fingerprint } : {}), ...(overBudgetOk ? { over_budget_ok: true } : {}) }
		});
		const held = attempt.error as { code?: string; detail?: string; can_override?: boolean } | undefined;
		if (attempt.response.status === 409 && held?.code === 'over_budget') {
			busy = false;
			overBudget = { message: held.detail ?? '', canOverride: !!held.can_override };
			return;
		}
		const res = await run(Promise.resolve(attempt));
		busy = false;
		confirming = null;
		if (!res.data) {
			problem = sayProblem(res.problem);
			return;
		}
		const n = res.data.sent_count;
		doneKind = res.data.channel === 'email' && !emailReady ? 'info' : 'success';
		if (res.data.channel === 'email')
			done = emailReady ? t('mkt.camp.email_done', { people: who(res.data.audience_size) }) : t('mkt.camp.email_previews_done', { people: who(res.data.audience_size) });
		else done = n === 1 ? t('mkt.camp.sent_done_one') : t('mkt.camp.sent_done', { n: formatNumber(n) });
		onchanged(res.data);
		if (res.data.channel === 'email') setTimeout(refresh, 4000); // the first emails go out in the background
	}

	/** The campaign as the server has it now (an email campaign's counts move while it sends). */
	async function refresh() {
		const res = await run(api.GET('/api/marketing/campaigns/{id}/', { params: { path: { id: campaign.id } } }));
		if (res.data) onchanged(res.data);
	}

	async function cancel() {
		busy = true;
		problem = '';
		const res = await run(api.POST('/api/marketing/campaigns/{id}/cancel/', { params: { path: { id: campaign.id } } }));
		busy = false;
		confirming = null;
		if (!res.data) {
			problem = sayProblem(res.problem);
			return;
		}
		done = '';
		onchanged(res.data);
	}

	const CHAT = 'M10 2.5c-4.4 0-8 3.1-8 7 0 1.9.9 3.7 2.4 5l-.7 2.6a.6.6 0 0 0 .86.68L7.6 16.3c.77.2 1.57.3 2.4.3 4.4 0 8-3.1 8-7s-3.6-7-8-7Z';
	const MAIL =
		'M3.5 4h13A1.5 1.5 0 0 1 18 5.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 2 14.5v-9A1.5 1.5 0 0 1 3.5 4Zm.3 1.6L10 10.1l6.2-4.5H3.8Zm12.6 1.5-5.95 4.32a.75.75 0 0 1-.9 0L3.6 7.1v7.3h12.8V7.1Z';

	const badge = {
		draft: 'bg-warning-100 text-warning',
		sending: 'bg-accent-100 text-accent',
		sent: 'bg-success-100 text-success',
		cancelled: 'bg-surface text-slate'
	};
</script>

<article class="flex h-full min-w-0 flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
	<header class="flex items-start justify-between gap-3">
		<div class="min-w-0">
			<h3 class="font-extrabold [overflow-wrap:break-word]">{campaign.name}</h3>
			<p class="text-sm text-slate">
				{#if previews}
					{t('mkt.camp.previews_on', { date: dateLabel(campaign.sent_at, when), people: who(campaign.audience_size) })}
				{:else if campaign.status === 'sending'}
					{t('mkt.em.sending_since', { date: dateLabel(campaign.sent_at, when), people: who(campaign.audience_size) })}
				{:else if campaign.status === 'sent'}
					{t('mkt.camp.sent_on', { date: dateLabel(campaign.sent_at, when), people: who(campaign.sent_count) })}
				{:else if campaign.status === 'draft'}
					{t('mkt.camp.draft_for', { people: who(campaign.audience_size), date: dateLabel(campaign.created_at) })}
				{:else}
					{t('mkt.camp.cancelled_on', { date: dateLabel(campaign.created_at) })}
				{/if}
			</p>
		</div>
		<span class="flex shrink-0 flex-col items-end gap-1">
			<span class="rounded-full px-2.5 py-0.5 text-xs font-bold whitespace-nowrap {previews ? 'bg-info-100 text-info' : badge[campaign.status]}">
				{previews ? t('mkt.camp.status.previews') : t(`mkt.camp.status.${campaign.status}`)}
			</span>
			<span class="inline-flex items-center gap-1 rounded-full bg-surface px-2.5 py-0.5 text-xs font-bold whitespace-nowrap text-ink-2">
				<svg viewBox="0 0 20 20" class="size-3.5 shrink-0" fill="currentColor" aria-hidden="true"><path d={email ? MAIL : CHAT} /></svg>
				{email ? t('mkt.ch.email') : t('mkt.ch.whatsapp')}
			</span>
		</span>
	</header>

	<!-- The message as a customer reads it, with a sample first name in place of {name}; an email shows its subject first. -->
	<div class="rounded-xl bg-wash p-3 text-sm text-ink-2">
		{#if email && campaign.subject}
			<p class="mb-1 [overflow-wrap:break-word]">
				<span class="text-slate">{t('mkt.camp.subject')}</span>
				<span class="font-bold text-ink">{personalise(campaign.subject, t('mkt.sample_name'))}</span>
			</p>
		{/if}
		<p class="line-clamp-3 whitespace-pre-wrap [overflow-wrap:anywhere]">{personalise(campaign.message, t('mkt.sample_name'))}</p>
	</div>
	<p class="flex flex-wrap gap-x-4 gap-y-1 text-sm">
		{#if campaign.audience}<span><span class="text-slate">{t('mkt.camp.to')}</span> <span class="font-bold">{audienceLabel(campaign.audience, campaign.audience_label)}</span></span>{/if}
		{#if campaign.offer_code}<span><span class="text-slate">{t('mkt.camp.code')}</span> <span class="font-extrabold tracking-wider">{campaign.offer_code}</span></span>{/if}
	</p>

	{#if campaign.status === 'sent' && results}
		<!-- Only the people who got the message count; the code shared with others is shown apart. -->
		<div class="flex flex-col gap-1 rounded-xl bg-wash p-3 text-sm">
			<p class="font-extrabold">{cameBack(results, campaign.sent_count)}</p>
			<p class="tabular {results.bills ? '' : 'hidden'}">
				{results.bills === 1
					? t('mkt.res.spent_bills_one', { amount: roundRupees(results.revenue_paise) })
					: t('mkt.res.spent_bills', { amount: roundRupees(results.revenue_paise), n: formatNumber(results.bills ?? 0) })}
			</p>
			<p class="font-bold tabular">
				{t('mkt.res.brought_for', { revenue: roundRupees(results.revenue_paise), cost: rupees(results.total_cost_paise ?? results.cost_paise) })}{#if results.return_x !== null && results.return_x !== undefined}<span class="ml-2 rounded-full bg-success-100 px-2 py-0.5 text-xs font-extrabold text-success">{timesBack(results.return_x)}</span>{/if}
			</p>
			<p class="text-slate tabular">
				{#if email}
					{results.discount_paise
						? t('mkt.res.cost_email_split', { discount: rupees(results.discount_paise) })
						: t('mkt.res.cost_email', { cost: rupees(0) })}
				{:else}
					{results.discount_paise
						? t('mkt.res.cost_split', { messages: rupees(results.cost_paise), discount: rupees(results.discount_paise) })
						: t('mkt.res.cost_msgs', { messages: rupees(results.cost_paise) })}
				{/if}
			</p>
			{#if results.others_used_code}
				<p class="text-xs text-slate tabular">
					{results.others_used_code === 1
						? t('mkt.res.others_one', { amount: roundRupees(results.others_revenue_paise) })
						: t('mkt.res.others', { n: formatNumber(results.others_used_code), amount: roundRupees(results.others_revenue_paise) })}
				</p>
			{/if}
			{#if countingLabel(results, campaign.sent_at)}<p class="text-xs font-semibold {results.still_counting ? 'text-info' : 'text-slate'}">{countingLabel(results, campaign.sent_at)}</p>{/if}
		</div>
	{/if}

	{#if email && (campaign.status === 'sending' || campaign.status === 'sent')}
		<EmailCampaignPanel {campaign} />
		{#if campaign.status === 'sending' && canSend}
			<Button class="min-h-11 self-start" variant="ghost" loading={busy} onclick={stop}>{t('mkt.em.stop')}</Button>
		{/if}
	{/if}

	{#if done}<Notice kind={doneKind}>{done}</Notice>{/if}
	{#if problem}<Notice kind="danger">{problem}</Notice>{/if}

	{#if campaign.status === 'draft'}
		{#if confirming === 'send'}
			<div class="flex flex-col gap-3 rounded-xl bg-accent-100 p-4" role="group" aria-labelledby="send-q-{campaign.id}">
				{#if email}
					<p id="send-q-{campaign.id}" class="font-extrabold">{t('mkt.camp.email_confirm', { people: who(campaign.audience_size) })}</p>
					<p class="text-sm text-ink-2">{t('mkt.em.approve_hint')}</p>
					{#if !emailReady}<Notice kind="info">{t('mkt.email.not_ready')}</Notice>{/if}
					{#if preview}
						<iframe title={t('mkt.em.preview')} class="h-96 w-full rounded-xl bg-white ring-1 ring-rule" sandbox="" srcdoc={preview.html}></iframe>
						{#if emailReady}
							<p class="text-sm text-ink-2 tabular">
								{t('mkt.em.left_today', { left: formatNumber(preview.left_today), cap: formatNumber(preview.daily_cap) })}{#if preview.days_to_send && preview.days_to_send > 1}. {t('mkt.em.days', { n: preview.days_to_send })}{/if}
							</p>
						{/if}
					{:else if !problem}
						<p class="text-sm text-slate">{t('common.loading')}</p>
					{/if}
				{:else}
					<p id="send-q-{campaign.id}" class="font-extrabold">
						{campaign.audience_size === 1 ? t('mkt.camp.confirm_one') : t('mkt.camp.confirm', { n: formatNumber(campaign.audience_size) })}
					</p>
					<p class="text-sm text-ink-2">{t('mkt.camp.confirm_hint', { cost: rupees(estimate) })}</p>
				{/if}
				{#if budget?.line}
					<p class="text-sm tabular {budget.over_after ? 'font-semibold text-danger' : 'text-ink-2'}">{budget.line}</p>
				{/if}
				{#if overBudget}
					<Notice kind="warning">{overBudget.message}</Notice>
				{/if}
				<div class="flex flex-wrap gap-2">
					{#if overBudget?.canOverride}
						<Button class="min-h-11" variant="accent" loading={busy} onclick={() => send(true)}>{t('mkt.camp.send_anyway')}</Button>
					{:else if !overBudget}
						<Button class="min-h-11" variant="accent" loading={busy} disabled={email && !preview} onclick={() => send()}>{email ? t('mkt.em.approve') : t('mkt.camp.send_now')}</Button>
					{/if}
					<Button class="min-h-11" variant="ghost" disabled={busy} onclick={() => (confirming = null)}>{t('mkt.camp.not_yet')}</Button>
				</div>
			</div>
		{:else if confirming === 'cancel'}
			<div class="flex flex-col gap-3 rounded-xl bg-wash p-4" role="group" aria-labelledby="cancel-q-{campaign.id}">
				<p id="cancel-q-{campaign.id}" class="font-extrabold">{t('mkt.camp.cancel_q')}</p>
				{#if campaign.offer_code}<p class="text-sm text-ink-2">{t('mkt.camp.cancel_hint', { code: campaign.offer_code })}</p>{/if}
				<div class="flex flex-wrap gap-2">
					<Button class="min-h-11" variant="danger" loading={busy} onclick={cancel}>{t('mkt.camp.cancel_yes')}</Button>
					<Button class="min-h-11" variant="ghost" disabled={busy} onclick={() => (confirming = null)}>{t('mkt.camp.keep')}</Button>
				</div>
			</div>
		{:else}
			<div class="flex flex-wrap items-center gap-2">
				{#if canSend}
					<Button class="min-h-11" variant="accent" onclick={askToSend}>
						{#if email}
							{t('mkt.camp.email_send', { people: who(campaign.audience_size) })}
						{:else}
							{campaign.audience_size === 1 ? t('mkt.camp.send_one') : t('mkt.camp.send', { n: formatNumber(campaign.audience_size) })}
						{/if}
					</Button>
				{/if}
				<Button class="min-h-11" variant="ghost" onclick={() => (confirming = 'cancel')}>{t('mkt.camp.cancel')}</Button>
				{#if !canSend}<p class="w-full text-sm text-slate">{t('mkt.camp.ask_to_send')}</p>{/if}
			</div>
		{/if}
	{/if}
</article>
