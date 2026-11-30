<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { inr, list, num, str, type Data } from '../types.ts';
	import Frame from './Frame.svelte';

	// "How many AI credits are left?": what's left, this month's use (and its worth), and what used it.
	let { data, onclose }: { data: Data; onclose?: () => void } = $props();

	const credits = (n: number | null) => formatNumber(Math.round(n ?? 0));
	const uses = $derived(list(data.by_feature).map((f) => ({ use: str(f.use), credits: num(f.credits) ?? 0 })).filter((f) => f.credits > 0));
	const most = $derived(Math.max(1, ...uses.map((u) => u.credits)));
	const allowance = $derived(num(data.monthly_allowance) ?? 0);
</script>

<Frame title={t('focus.v.ai_credits')} {onclose} urgent={!!data.low_balance}>
	<div class="flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
		<div>
			<p class="focus-hero">{credits(num(data.balance))}</p>
			<p class="text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.credits.balance')}</p>
		</div>
		{#if data.low_balance}<span class="focus-chip"><span class="size-2 rounded-full bg-[var(--focus-hot)]" aria-hidden="true"></span>{t('focus.credits.low')}</span>{/if}
	</div>
	<p class="mt-2 text-sm text-[var(--focus-ink-2)] tabular-nums">
		{t('focus.credits.used', { used: credits(num(data.used_this_month)) })}{#if num(data.used_value_rupees)}{` · ≈ ${inr(num(data.used_value_rupees))}`}{/if}{#if allowance}{` · ${t('focus.credits.allowance', { allowance: credits(allowance) })}`}{/if}
	</p>
	{#if uses.length}
		<h3 class="focus-sub mt-5">{t('focus.credits.top')}</h3>
		<ul class="mt-2 space-y-2.5">
			{#each uses as u (u.use)}
				<li>
					<div class="flex items-baseline justify-between gap-3 text-[0.9375rem]">
						<span class="min-w-0 truncate text-white">{u.use}</span>
						<span class="shrink-0 text-[var(--focus-ink-2)] tabular-nums">{credits(u.credits)}</span>
					</div>
					<div class="mt-1 h-1.5 rounded-full bg-white/[0.07]">
						<div class="h-full rounded-full bg-gradient-to-r from-[#ff6a3d] to-[#ffb066]" style:width="{Math.max(3, (u.credits / most) * 100)}%"></div>
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</Frame>
