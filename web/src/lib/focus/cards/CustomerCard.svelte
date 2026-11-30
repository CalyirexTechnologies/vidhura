<script lang="ts">
	import { has, t } from '#lib/i18n/index.svelte.ts';
	import { inrPaise, list, num, obj, str, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// One customer in Focus: their numbers in order (so "the second number" is clear), email, outlet, what they are
	// ready for, their services, udhaar and the latest messages with what happened to each. Takes the customer as the
	// API returns it (customers_retrieve) or as a voice read trims it (money in *_rupees).
	let { customer, onclose }: { customer: Data; onclose?: () => void } = $props();

	const c = $derived(obj(customer));
	const phones = $derived(list(c.phones));
	const services = $derived(list(c.services));
	const messages = $derived(list(c.messages).slice(0, 3));
	const ready = $derived(Array.isArray(c.ready_for) ? (c.ready_for as unknown[]).map(String) : []);
	const paise = (key: string) => num(c[`${key}_paise`]) ?? (num(c[`${key}_rupees`]) !== null ? Math.round((num(c[`${key}_rupees`]) ?? 0) * 100) : null);
	const owed = $derived(paise('udhaar') ?? 0);
	const points = $derived(num(c.loyalty_points));
	const ordinal = (n: number) => t(has(`focus.cust.nth.${n}`) ? `focus.cust.nth.${n}` : 'focus.cust.nth.n', { n });
	const pretty = (p: string) => (/^\+91\d{10}$/.test(p) ? `+91 ${p.slice(3, 8)} ${p.slice(8)}` : p);
	const label = (key: string, fallback: string) => (has(key) ? t(key) : fallback);
	const statusText = (m: Data) =>
		str(m.channel) === 'email' && str(m.status) === 'sent' ? label('msg.status.email_sent', 'Accepted by mail server') : label(`msg.status.${str(m.status)}`, str(m.status));
	const tone = (s: string) => (s === 'failed' ? 'var(--focus-hot)' : s === 'held' ? 'var(--focus-amber)' : s === 'queued' ? 'var(--focus-mute)' : 'var(--focus-gold)');
</script>

<Frame title={t('focus.cust.title')} note={str(c.home_location_name)} {onclose}>
	<p class="text-2xl leading-tight font-semibold tracking-tight text-white">{str(c.name) || pretty(str(c.phone))}</p>

	<dl class="mt-3 divide-y divide-white/[0.06]">
		{#each phones.length ? phones : [{ phone: c.phone, position: 1, primary: true }] as p, i (i)}
			<div class="flex items-baseline justify-between gap-4 py-2">
				<dt class="shrink-0 text-[0.8125rem] text-[var(--focus-mute)]">{ordinal(num(p.position) ?? i + 1)}{p.primary ? ` · ${t('focus.cust.main')}` : ''}</dt>
				<dd class="min-w-0 text-right text-[0.9375rem] text-white tabular-nums">{pretty(str(p.phone))}</dd>
			</div>
		{/each}
		{#if str(c.email)}
			<div class="flex items-baseline justify-between gap-4 py-2">
				<dt class="shrink-0 text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.cust.email')}</dt>
				<dd class="min-w-0 text-right text-[0.9375rem] break-all text-white">{str(c.email)}</dd>
			</div>
		{/if}
		{#if owed > 0}
			<div class="flex items-baseline justify-between gap-4 py-2">
				<dt class="shrink-0 text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.cust.owes')}</dt>
				<dd class="text-right text-[0.9375rem] font-medium text-[var(--focus-amber)] tabular-nums">{inrPaise(owed)}</dd>
			</div>
		{/if}
		{#if points}
			<div class="flex items-baseline justify-between gap-4 py-2">
				<dt class="shrink-0 text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.cust.points')}</dt>
				<dd class="text-right text-[0.9375rem] text-white tabular-nums">{points}</dd>
			</div>
		{/if}
	</dl>

	{#if ready.length}
		<div class="mt-3 flex flex-wrap gap-1.5" aria-label={t('focus.cust.ready')}>
			{#each ready as r (r)}
				<span class="rounded-full bg-white/[0.07] px-2.5 py-1 text-xs font-medium text-[var(--focus-ink-2)]">{label(`customers.ready.${r}`, r)}</span>
			{/each}
		</div>
	{/if}

	{#if services.length}
		<p class="mt-4 text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.cust.services')}</p>
		<p class="mt-1 text-[0.9375rem] text-white">{services.map((s) => str(s.name)).filter(Boolean).join(', ')}</p>
	{/if}

	{#if messages.length}
		<p class="mt-4 text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.cust.messages')}</p>
		<ul class="mt-1 space-y-1.5">
			{#each messages as m, i (i)}
				<li class="flex items-baseline justify-between gap-3 text-[0.875rem]">
					<span class="min-w-0 truncate text-[var(--focus-ink-2)]">{str(m.template_name) || str(m.title) || str(m.body)}</span>
					<span class="shrink-0 font-medium" style="color: {tone(str(m.status))}">{statusText(m)}</span>
				</li>
			{/each}
		</ul>
	{/if}
</Frame>
