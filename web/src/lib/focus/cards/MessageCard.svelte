<script lang="ts">
	import { has, t } from '#lib/i18n/index.svelte.ts';
	import { list, obj, str, type Action, type CardState, type Data } from '../types.ts';
	import Decide from './Decide.svelte';
	import Frame from './Frame.svelte';

	// A WhatsApp or email message to one customer, in Focus, from preview to what really happened:
	// - preview: which number (when there are several), the message exactly as it will go, the bill attached, warnings;
	// - action: the prepared send waiting for a yes (customers_send_message_create);
	// - result: the real status (held back and failed are never shown as sent).
	// `preview` is customers_message_preview_retrieve's answer; `result` is the send's answer (or the action's response).
	let {
		preview = null,
		action = null,
		result = null,
		state,
		ondecide,
		onclose
	}: {
		preview?: Data | null;
		action?: Action | null;
		result?: Data | null;
		state?: CardState;
		ondecide?: (answer: 'yes' | 'no') => void;
		onclose?: () => void;
	} = $props();

	const p = $derived(obj(preview));
	const params = $derived(obj(action?.params));
	const body = $derived(obj(params.body));
	const r = $derived(result ? obj(result) : obj(params.response));
	const hasResult = $derived(!!str(r.status));
	const channel = $derived(str(r.channel) || str(p.channel) || str(body.channel) || 'whatsapp');
	const name = $derived(str(obj(p.customer).name) || str(r.customer_name));
	const choices = $derived(list(p.choices));
	const attachments = $derived(list(p.attachments).length ? list(p.attachments) : list(r.attachments));
	const warnings = $derived(Array.isArray(p.warnings) ? (p.warnings as unknown[]).map(String) : []);
	const to = $derived(str(r.to) || str(p.to) || str(body.to));
	const text = $derived(str(r.body) || str(p.text));
	const status = $derived(str(r.status));
	const pending = $derived(action?.status === 'pending');
	const failedAction = $derived(action?.status === 'failed');

	const pretty = (v: string) => (/^\+91\d{10}$/.test(v) ? `+91 ${v.slice(3, 8)} ${v.slice(8)}` : v);
	const label = (key: string, fallback: string) => (has(key) ? t(key) : fallback);
	const ordinal = (n: number) => t(has(`focus.cust.nth.${n}`) ? `focus.cust.nth.${n}` : 'focus.cust.nth.n', { n });
	const statusText = $derived(
		channel === 'email' && status === 'sent' ? label('msg.status.email_sent', 'Accepted by mail server') : label(`msg.status.${status}`, status)
	);
	const tone = (s: string) => (s === 'failed' ? 'var(--focus-hot)' : s === 'held' ? 'var(--focus-amber)' : s === 'queued' ? 'var(--focus-mute)' : 'var(--focus-gold)');
	const title = $derived(t(channel === 'email' ? 'focus.msg.email_to' : 'focus.msg.whatsapp_to', { name: name || t('focus.msg.customer') }));
</script>

<Frame {title} note={str(obj(p.template).name) || str(r.template_name)} {onclose} urgent={pending}>
	{#if p.needs_choice === true && choices.length}
		<p class="text-lg leading-snug font-medium text-white">{t('focus.msg.which_number')}</p>
		<ol class="mt-3 space-y-2">
			{#each choices as c, i (i)}
				<li class="flex items-baseline justify-between gap-4 rounded-xl bg-white/[0.05] px-3 py-2.5">
					<span class="text-[0.8125rem] text-[var(--focus-mute)]">{ordinal(Number(c.position) || i + 1)}</span>
					<span class="min-w-0 flex-1 text-right text-[0.9375rem] text-white tabular-nums">{pretty(str(c.to))}</span>
					{#if c.allowed === false}<span class="shrink-0 text-xs text-[var(--focus-amber)]">{t('focus.msg.held_number')}</span>{/if}
				</li>
			{/each}
		</ol>
	{:else}
		{#if to}
			<p class="text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.msg.to')}</p>
			<p class="text-[1.0625rem] font-medium text-white tabular-nums">{pretty(to)}</p>
		{/if}
		{#if str(p.subject) || str(r.subject)}
			<p class="mt-2 text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.msg.subject')}</p>
			<p class="text-[0.9375rem] text-white">{str(p.subject) || str(r.subject)}</p>
		{/if}
		{#if text}
			<p class="mt-3 rounded-xl bg-white/[0.05] px-3.5 py-3 text-[0.9375rem] leading-relaxed whitespace-pre-line text-white">{text}</p>
		{/if}
		{#each attachments as a, i (i)}
			<p class="mt-2 flex items-center gap-2 text-sm text-[var(--focus-ink-2)]">
				<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
					><path d="M13.5 7.5 8.3 12.7a1.8 1.8 0 0 1-2.5-2.5l5.6-5.6a3 3 0 0 1 4.2 4.2l-5.8 5.8a4.2 4.2 0 0 1-6-6l5-5" /></svg
				>
				{str(a.label)} (PDF)
			</p>
		{/each}
	{/if}

	{#if !hasResult}
		{#each warnings as w (w)}<p class="mt-2 text-[0.8125rem] text-[var(--focus-amber)]">{w}</p>{/each}
		{#if str(p.blocked) && p.needs_choice !== true}<p class="mt-2 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{str(p.blocked)}</p>{/if}
		{#if str(p.sends_via)}<p class="mt-3 text-xs text-[var(--focus-mute)]">{t('focus.msg.via', { via: str(p.sends_via) })}</p>{/if}
	{/if}

	{#if hasResult}
		<p class="mt-4 flex items-center gap-2 text-sm font-medium" style="color: {tone(status)}">{statusText}</p>
		{#if str(r.status_note) && status !== 'held' && status !== 'failed'}<p class="mt-1 text-[0.8125rem] text-[var(--focus-mute)]">{str(r.status_note)}</p>{/if}
		{#if str(r.error)}<p class="mt-1 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{str(r.error)}</p>{/if}
	{:else if failedAction && action?.result}
		<p class="mt-4 text-[0.8125rem] text-[var(--focus-hot)]" role="alert">{action.result}</p>
	{:else if pending && state && ondecide}
		<Decide {state} {ondecide} yes={t('focus.msg.send_yes')} />
	{/if}
</Frame>
