<script lang="ts">
	import { has, t } from '#lib/i18n/index.svelte.ts';
	import { inrPaise, list, num, str, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// The last transactions ("what's the status of my last transaction?"): payments taken and UPI QRs, newest first,
	// with the payment provider's word on each UPI payment.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const rows = $derived(list(data.rows));
	const method = (m: string) => (has(`focus.method.${m}`) ? t(`focus.method.${m}`) : m);
	const status = (s: string) => (has(`focus.tx.${s}`) ? t(`focus.tx.${s}`) : s.replace(/_/g, ' '));
	const good = (s: string) => s === 'paid';
</script>

<Frame title={t('focus.v.transactions')} {onclose}>
	{#if !rows.length}
		<p class="text-[0.9375rem] text-[var(--focus-ink-2)]">{t('focus.tx.none')}</p>
	{:else}
		<ul class="divide-y divide-white/[0.06]">
			{#each rows as r, i (str(r.id) || i)}
				{@const who = str(r.customer_name) || str(r.resource_name) || (str(r.bill_number) ? t('focus.bill.number', { number: str(r.bill_number) }) : '')}
				<li class="flex items-start justify-between gap-4 py-2.5">
					<div class="min-w-0">
						<p class="truncate text-[0.9375rem] text-white">
							<span class="font-medium">{method(str(r.method))}</span>{#if who}<span class="text-[var(--focus-ink-2)]">{` · ${who}`}</span>{/if}
						</p>
						<p class="truncate text-xs text-[var(--focus-mute)] tabular-nums">
							{str(r.time)}{#if str(r.kind) === 'upi_qr'}{` · ${t('focus.tx.qr')}`}{/if}{#if str(r.upi) && str(r.upi) !== str(r.status)}{` · ${str(r.upi)}`}{/if}
						</p>
					</div>
					<div class="shrink-0 text-right">
						<p class="text-[0.9375rem] font-semibold text-white tabular-nums">{inrPaise(num(r.amount_paise))}</p>
						<p class="text-xs {good(str(r.status)) ? 'text-[var(--focus-amber)]' : 'text-[var(--focus-mute)]'}">{status(str(r.status))}</p>
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</Frame>
