<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { inrPaise, list, num, obj, str, tn, type Action, type CardState, type Data } from '../types.ts';
	import Decide from './Decide.svelte';
	import Frame from './Frame.svelte';

	// A WhatsApp or email campaign in Focus, from the first draft to what it brought back:
	// - `data`: a campaign_draft, campaign_preview or campaign card (the tool's own output);
	// - `action`: marketing_campaigns_create or marketing_campaigns_send_create waiting for its yes (and then done),
	//   with the draft or the saved campaign under params.draft when the server put it there.
	// The message as the customer sees it, the offer, who gets it and who is left out, the status, and what to say next.
	let {
		type = '',
		data = null,
		action = null,
		state,
		ondecide,
		onclose
	}: {
		type?: string;
		data?: Data | null;
		action?: Action | null;
		state?: CardState;
		ondecide?: (answer: 'yes' | 'no') => void;
		onclose?: () => void;
	} = $props();

	const params = $derived(obj(action?.params));
	const op = $derived(str(params.operation_id));
	const isSend = $derived(op === 'marketing_campaigns_send_create');
	const pending = $derived(action?.status === 'pending');
	/** Everything known about the campaign, the most recent last: what was asked, the draft, what the server saved. */
	const d = $derived<Data>(
		action ? { ...obj(params.body), ...obj(params.draft), ...(action.status === 'done' && !isSend ? obj(params.response) : {}) } : obj(data)
	);
	const aud = $derived(obj(d.audience));
	const rows = $derived(list(params.rows));
	const rowValue = (key: string) => str(rows.find((r) => str(r.key) === key)?.value);

	const channel = $derived(str(d.channel) || rowValue('channel').toLowerCase() || (str(d.subject) && !str(d.channel) ? 'email' : 'whatsapp'));
	const isEmail = $derived(channel === 'email');
	const name = $derived(str(d.name) || rowValue('name'));
	const message = $derived(str(d.message) || str(d.text));
	const subject = $derived(str(d.subject));
	const offerCode = $derived(str(d.offer_code));
	/** "10% off", read from the message itself when it names one. */
	const pct = $derived(message.match(/(\d{1,2})\s?%\s?(?:off|discount)/i)?.[1] ?? '');
	const audienceLabel = $derived(str(aud.label) || str(d.audience_label) || rowValue('audience'));
	const reach = $derived(num(aud.eligible) ?? num(d.audience_size) ?? num(d.to_count));
	const matched = $derived(num(aud.matched));
	const leftOut = $derived(
		isEmail ? (num(aud.no_email) ?? 0) + (num(aud.no_consent) ?? 0) + (num(aud.unsubscribed) ?? 0) : (num(aud.no_consent) ?? 0)
	);
	const warnings = $derived((Array.isArray(d.warnings) ? d.warnings : []).map(String).slice(0, 2));
	/** This month's marketing budget with this campaign's cost (from the draft or the saved campaign). */
	const budget = $derived(obj(d.budget));
	const budgetLine = $derived(str(budget.line));
	const overBudget = $derived(budget.over_after === true);

	/** unsaved (a draft not yet saved), draft (saved, ready to send), sending, sent, cancelled. */
	const status = $derived.by(() => {
		if (action) {
			if (action.status === 'failed' || action.status === 'cancelled') return action.status;
			if (!isSend) return pending ? 'unsaved' : str(obj(params.response).status) || 'draft';
			return pending ? 'draft' : 'sending';
		}
		if (type === 'campaign_draft') return 'unsaved';
		const s = str(d.status);
		return ['draft', 'sending', 'sent', 'cancelled'].includes(s) ? s : 'draft';
	});
	const statusWord = $derived(
		status === 'failed' ? t('focus.action.failed') : status === 'cancelled' && action ? t('focus.action.cancelled') : t(`focus.camp.status.${status}`)
	);
	const sentCount = $derived(num(d.sent_count) ?? 0);
	const results = $derived(obj(d.results));
	const stats = $derived(obj(d.email_stats));
	const next = $derived.by(() => {
		if (status === 'unsaved') return t('focus.camp.next_save');
		if (status === 'draft') return pending && isSend ? t('focus.camp.next_confirm') : t('focus.camp.next_send');
		return '';
	});
	const title = $derived(isEmail ? t('focus.camp.email') : t('focus.camp.wa'));
	/** {name} is filled in per customer: shown as a token, never as braces. */
	const tokens = (text: string) => text.split(/(\{name\})/g).filter(Boolean);
	const hasName = $derived(message.includes('{name}') || subject.includes('{name}'));
	const heading = $derived(name || str(d.item));
	/** The email's words for the preview, without the empty lines between paragraphs. */
	const emailText = $derived(message.replace(/\n\s*\n+/g, '\n'));

	// "Show my campaigns" (type campaigns: { rows, count }): the latest first, then up to four before it.
	const all = $derived(type === 'campaigns' ? list(obj(data).rows) : []);
	const latest = $derived(all[0] ?? null);
	const earlier = $derived(all.slice(1, 5));
	const statusOf = (c: Data) => (['draft', 'sending', 'sent', 'cancelled'].includes(str(c.status)) ? str(c.status) : 'draft');
</script>

{#snippet withNames(text: string, light: boolean)}
	{#each tokens(text) as part, i (i)}{#if part === '{name}'}<span
				class="rounded-md px-1 font-medium {light ? 'bg-[#e32e12]/10 text-[#b8250e]' : 'bg-[var(--focus-amber)]/15 text-[var(--focus-amber)]'}">{t('focus.camp.first_name')}</span
			>{:else}{part}{/if}{/each}
{/snippet}

{#snippet pill(s: string, word: string)}
	<span
		class="mt-0.5 inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-[0.6875rem] font-semibold tracking-wide uppercase ring-1 ring-inset {s === 'sent'
			? 'text-[var(--focus-amber)] ring-[var(--focus-amber)]/45'
			: s === 'unsaved'
				? 'text-[var(--focus-gold)] ring-[var(--focus-gold)]/45'
				: s === 'failed'
					? 'text-[var(--focus-hot)] ring-[var(--focus-hot)]/45'
					: s === 'cancelled'
						? 'text-[var(--focus-mute)] ring-white/15'
						: 'text-[var(--focus-ink-2)] ring-white/20'}"
	>
		{#if s === 'sending'}<span class="focus-spin" style="width: 0.625rem; height: 0.625rem; border-width: 1.5px" aria-hidden="true"></span>{/if}
		{#if s === 'sent'}
			<svg viewBox="0 0 24 24" class="size-3" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
				><path d="M5 12.5l4.5 4.5L19 7.5" /></svg
			>
		{/if}
		{word}
	</span>
{/snippet}

{#snippet outcome(c: Data)}
	{@const r = obj(c.results)}
	<dl class="mt-3 grid grid-cols-2 gap-3">
		<div class="rounded-xl bg-white/[0.05] px-3.5 py-2.5">
			<dt class="text-xs text-[var(--focus-mute)]">{t('focus.camp.came_back')}</dt>
			<dd class="mt-0.5 text-xl font-semibold tracking-tight text-white tabular-nums">{formatNumber(num(r.came_back) ?? 0)}</dd>
		</div>
		<div class="rounded-xl bg-white/[0.05] px-3.5 py-2.5">
			<dt class="text-xs text-[var(--focus-mute)]">{t('focus.camp.sales')}</dt>
			<dd class="mt-0.5 text-xl font-semibold tracking-tight text-white tabular-nums">{inrPaise(num(r.revenue_paise) ?? 0)}</dd>
		</div>
	</dl>
{/snippet}

{#if type === 'campaigns'}
	<!-- "Show my campaigns": the latest one in full, the ones before it in a line each. -->
	<Frame title={t('focus.v.campaigns')} {onclose}>
		{#if latest}
			{@const s = statusOf(latest)}
			{@const lt = num(latest.audience_size) ?? 0}
			{@const ls = num(latest.sent_count) ?? 0}
			<p class="focus-sub">{t('focus.camp.latest')} · {str(latest.channel) === 'email' ? t('focus.camp.email') : t('focus.camp.wa')}</p>
			<div class="mt-1.5 flex items-start justify-between gap-3">
				<p class="min-w-0 text-[1.25rem] leading-snug font-semibold tracking-tight text-white">{str(latest.name)}</p>
				{@render pill(s, t(`focus.camp.status.${s}`))}
			</div>
			{#if str(latest.message)}
				<div class="mt-3 rounded-2xl rounded-tl-md bg-[#2e2823] px-3.5 py-2.5">
					<p class="line-clamp-3 text-[0.875rem] leading-relaxed text-[var(--focus-ink-2)]">{@render withNames(str(latest.message), false)}</p>
				</div>
			{/if}
			{#if s === 'sent' || s === 'sending'}
				<p class="mt-3 text-sm text-white">{t('focus.camp.sent_to', { sent: formatNumber(ls), total: formatNumber(lt) })}</p>
				<div class="mt-2 h-1.5 overflow-hidden rounded-full bg-white/10" aria-hidden="true">
					<div class="h-full rounded-full bg-[var(--focus-amber)]" style:width="{lt ? Math.min(100, (ls / lt) * 100) : 0}%"></div>
				</div>
				{#if s === 'sent'}{@render outcome(latest)}{/if}
			{:else if lt}
				<p class="mt-3 text-sm text-[var(--focus-ink-2)]">
					{tn('focus.camp.reach', lt)}{#if str(latest.audience_label)}<span class="text-[var(--focus-mute)]">{` · ${str(latest.audience_label)}`}</span>{/if}
				</p>
			{/if}
			{#if earlier.length}
				<h3 class="mt-5 focus-sub">{t('focus.camp.earlier')}</h3>
				<ul class="mt-1 divide-y divide-white/[0.06]">
					{#each earlier as c, i (i)}
						{@const cs = statusOf(c)}
						<li class="flex items-baseline gap-3 py-2.5">
							<div class="min-w-0 flex-1">
								<p class="truncate text-sm text-white">{str(c.name)}</p>
								<p class="mt-0.5 truncate text-xs text-[var(--focus-mute)]">
									{[str(c.channel) === 'email' ? 'Email' : 'WhatsApp', t(`focus.camp.status.${cs}`), cs === 'sent' ? t('focus.camp.sent_to', { sent: formatNumber(num(c.sent_count) ?? 0), total: formatNumber(num(c.audience_size) ?? 0) }) : tn('focus.camp.reach', num(c.audience_size) ?? 0)].join(' · ')}
								</p>
							</div>
							{#if cs === 'sent'}
								<div class="shrink-0 text-right">
									<p class="text-sm text-[var(--focus-ink-2)] tabular-nums">{inrPaise(num(obj(c.results).revenue_paise) ?? 0)}</p>
									<p class="text-xs text-[var(--focus-mute)] tabular-nums">{t('focus.camp.came_back')} {formatNumber(num(obj(c.results).came_back) ?? 0)}</p>
								</div>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}
		{:else}
			<p class="text-sm text-[var(--focus-mute)]">{t('focus.camp.none')}</p>
		{/if}
	</Frame>
{:else}
<Frame {title} {onclose} urgent={pending}>
	<div class="flex items-start gap-3 {heading ? 'justify-between' : ''}">
		{#if heading}<p class="min-w-0 text-[1.25rem] leading-snug font-semibold tracking-tight text-white">{heading}</p>{/if}
		{@render pill(status, statusWord)}
	</div>

	{#if message || subject}
		<h3 class="sr-only">{t('focus.camp.message')}</h3>
		{#if isEmail}
			<!-- The email as it lands: subject first, then the words. -->
			<div class="mt-4 overflow-hidden rounded-2xl bg-[#f7f3ee] text-[#2a2420] shadow-[0_18px_40px_-24px_rgb(0_0_0_/_0.9)]">
				<div class="border-b border-[#2a2420]/10 px-4 py-3">
					{#if str(d.from_name)}<p class="truncate text-xs text-[#6b6159]">{str(d.from_name)}</p>{/if}
					<p class="text-[0.9375rem] leading-snug font-semibold">{@render withNames(subject || name, true)}</p>
				</div>
				{#if message}
					<div class="px-4 py-3">
						<p class="line-clamp-5 text-sm leading-relaxed whitespace-pre-line">{@render withNames(emailText, true)}</p>
					</div>
				{/if}
			</div>
		{:else}
			<!-- The WhatsApp message as the customer will see it. -->
			<div class="mt-4 rounded-2xl bg-black/25 px-3 pt-3 pb-2.5 ring-1 ring-white/[0.06] ring-inset">
				<div class="relative max-w-[92%] rounded-2xl rounded-tl-md bg-[#2e2823] px-3.5 pt-2.5 pb-1.5 shadow-[0_1px_0_rgb(255_255_255_/_0.05)_inset]">
					<p class="text-[0.9375rem] leading-relaxed break-words whitespace-pre-line text-white">{@render withNames(message, false)}</p>
					<p class="mt-1 flex items-center justify-end gap-1 text-[0.6875rem] text-[var(--focus-mute)]">
						{t('focus.camp.now')}
						{#if status === 'sent' || status === 'sending'}
							<svg viewBox="0 0 24 16" class="h-3 w-4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
								><path d="M1.5 8.5l3.8 3.8L13.5 4" /><path d="M10.8 10.8l1.5 1.5L20.5 4" /></svg
							>
						{/if}
					</p>
				</div>
			</div>
		{/if}
		{#if pct || offerCode || hasName}
			<div class="mt-2.5 flex flex-wrap items-center gap-2">
				{#if pct}
					<span class="inline-flex items-center gap-1.5 rounded-full bg-[var(--focus-red)] px-3 py-1 text-[0.8125rem] font-semibold text-white">
						<svg viewBox="0 0 20 20" class="size-3.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
							><path d="M3.5 10.2V4.5a1 1 0 0 1 1-1h5.7l6.3 6.3-6.7 6.7z" /><path d="M7.2 7.2h.01" /></svg
						>
						{t('focus.camp.off', { pct })}
					</span>
				{/if}
				{#if offerCode}<span class="focus-chip font-medium tracking-wide">{t('focus.camp.code', { code: offerCode })}</span>{/if}
				{#if hasName}<span class="hidden text-xs text-[var(--focus-mute)] sm:inline">{t('focus.camp.name_note')}</span>{/if}
			</div>
		{/if}
	{/if}

	{#if status === 'sent' || status === 'sending'}
		<!-- How far it went, and what it brought back. -->
		{@const total = num(d.audience_size) ?? reach ?? 0}
		<div class="mt-5">
			<p class="flex items-baseline justify-between gap-3 text-sm">
				<span class="text-white">{t('focus.camp.sent_to', { sent: formatNumber(sentCount), total: formatNumber(total) })}</span>
				{#if isEmail && num(stats.held)}<span class="text-xs text-[var(--focus-gold)]">{t('focus.f.held')} {formatNumber(num(stats.held) ?? 0)}</span>{/if}
			</p>
			<div class="mt-2 h-1.5 overflow-hidden rounded-full bg-white/10" aria-hidden="true">
				<div class="h-full rounded-full bg-[var(--focus-amber)]" style:width="{total ? Math.min(100, (sentCount / total) * 100) : 0}%"></div>
			</div>
			{#if status === 'sent'}
				<dl class="mt-4 grid grid-cols-2 gap-3">
					<div class="rounded-xl bg-white/[0.05] px-3.5 py-2.5">
						<dt class="text-xs text-[var(--focus-mute)]">{t('focus.camp.came_back')}</dt>
						<dd class="mt-0.5 text-xl font-semibold tracking-tight text-white tabular-nums">{formatNumber(num(results.came_back) ?? 0)}</dd>
					</div>
					<div class="rounded-xl bg-white/[0.05] px-3.5 py-2.5">
						<dt class="text-xs text-[var(--focus-mute)]">{t('focus.camp.sales')}</dt>
						<dd class="mt-0.5 text-xl font-semibold tracking-tight text-white tabular-nums">{inrPaise(num(results.revenue_paise) ?? 0)}</dd>
					</div>
				</dl>
			{/if}
		</div>
	{:else if reach !== null || audienceLabel || str(params.recipients)}
		<!-- Who gets it, and who is left out (only people who said yes to offers get a campaign). -->
		<div class="mt-5">
			<h3 class="focus-sub">{t('focus.camp.who')}</h3>
			<div class="mt-2 flex items-end gap-3">
				{#if reach !== null}<p class="text-[2.25rem] leading-none font-semibold tracking-[-0.03em] text-white tabular-nums">{formatNumber(reach)}</p>{/if}
				<div class="min-w-0 pb-0.5">
					{#if reach !== null}
						<p class="text-sm text-white">
							{tn('focus.camp.reach', reach)}{#if matched !== null && matched > reach}<span class="text-[var(--focus-mute)]">{` ${t('focus.camp.of_total', { total: formatNumber(matched) })}`}</span>{/if}
						</p>
					{/if}
					{#if audienceLabel}<p class="truncate text-[0.8125rem] text-[var(--focus-mute)]">{audienceLabel}</p>{:else if str(params.recipients)}<p class="text-[0.8125rem] text-[var(--focus-mute)]">{str(params.recipients)}</p>{/if}
				</div>
			</div>
			{#if reach !== null && matched !== null && matched > 0}
				<div class="mt-3 h-1.5 overflow-hidden rounded-full bg-white/10" aria-hidden="true">
					<div class="h-full rounded-full bg-[var(--focus-amber)]" style:width="{Math.min(100, (reach / matched) * 100)}%"></div>
				</div>
			{/if}
			{#if leftOut > 0}
				<p class="mt-2.5 flex items-start gap-2 text-[0.8125rem] leading-snug text-[var(--focus-ink-2)]">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-[var(--focus-gold)]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
						><circle cx="8" cy="6.5" r="3" /><path d="M2.5 16.5a5.5 5.5 0 0 1 11 0M13.5 9.5h4" /></svg
					>
					<span>{t(isEmail ? 'focus.camp.left_out_email' : 'focus.camp.left_out', { count: formatNumber(leftOut) })}</span>
				</p>
			{/if}
			{#if budgetLine}
				<p class="mt-2.5 flex items-start gap-2 text-[0.8125rem] leading-snug tabular-nums {overBudget ? 'font-semibold text-[var(--focus-amber)]' : 'text-[var(--focus-ink-2)]'}">
					<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0 text-[var(--focus-gold)]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
						><rect x="2.5" y="5" width="15" height="11" rx="2" /><path d="M2.5 8.5h15M6 12.5h3" /></svg
					>
					<span>{budgetLine}</span>
				</p>
			{/if}
		</div>
	{/if}

	{#each warnings as w (w)}<p class="mt-2 text-[0.8125rem] text-[var(--focus-gold)]">{w}</p>{/each}

	{#if action?.status === 'failed' && action.result}
		<p class="mt-4 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{action.result}</p>
	{:else if pending && state && ondecide}
		<p class="mt-5 text-[1.0625rem] leading-snug font-medium text-white">{next}</p>
		<Decide {state} {ondecide} yes={isSend ? t('focus.camp.send_yes') : t('focus.camp.save_yes')} />
	{:else if next}
		<!-- The clear next step: what to say. -->
		<p class="mt-5 flex items-center gap-2.5 rounded-2xl bg-white/[0.05] px-4 py-3 text-[0.9375rem] font-medium text-white ring-1 ring-white/10 ring-inset">
			<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-[var(--focus-amber)]" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
				><rect x="7" y="2.5" width="6" height="10" rx="3" /><path d="M4.5 9.5a5.5 5.5 0 0 0 11 0M10 15v2.5" /></svg
			>
			{next}
		</p>
	{/if}
	{#if state?.error && !pending}<p class="mt-2 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{state.error}</p>{/if}
</Frame>
{/if}
