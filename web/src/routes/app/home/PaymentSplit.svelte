<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';

	// How today's money came in: one whole split into parts (a tall segmented bar), with a list that is both the
	// legend and the numbers. Colour follows the method, never its rank; the order is fixed so a missing method
	// never repaints the others. Palette checked with the dataviz validator against white (2px gaps + labels
	// carry identity where hue alone would be close; "other" is a neutral gray).
	let { byMethod }: { byMethod: Record<string, number> } = $props();

	const ORDER = ['cash', 'upi', 'card', 'udhaar', 'other'];
	const COLOR: Record<string, string> = { cash: '#2a78d6', upi: '#1baf7a', card: '#eda100', udhaar: '#e87ba4', other: '#9a9696' };
	/** Text printed inside a block: white, except near-black on the light yellow and gray. */
	const INK: Record<string, string> = { card: '#201e1d', other: '#201e1d' };

	const parts = $derived(
		Object.entries(byMethod)
			.filter(([, v]) => v > 0)
			.sort(([a], [b]) => (ORDER.indexOf(a) + 1 || 99) - (ORDER.indexOf(b) + 1 || 99))
			.map(([method, amount]) => ({ method, amount, name: tFirst([`pay.${method}`], method) }))
	);
	const total = $derived(parts.reduce((s, p) => s + p.amount, 0));
	const share = (amount: number) => (total ? (amount / total) * 100 : 0);
	const colorOf = (method: string) => COLOR[method] ?? COLOR.other;

	const label = $derived(
		`${t('home.pay.title')}: ${parts.map((p) => `${p.name} ${rupees(p.amount)} (${formatNumber(share(p.amount))}%)`).join(', ')}`
	);
</script>

<h2 class="mb-3 text-lg font-extrabold">{t('home.pay.title')}</h2>
{#if !parts.length}
	<p class="text-sm text-slate">{t('home.pay.none')}</p>
{:else}
	<div class="flex h-7 gap-0.5" role="img" aria-label={label}>
		{#each parts as p (p.method)}
			{@const pct = share(p.amount)}
			<div
				class="flex min-w-1 items-center rounded text-xs font-bold"
				style="flex: {p.amount} 1 0; background: {colorOf(p.method)}; color: {INK[p.method] ?? (COLOR[p.method] ? '#ffffff' : INK.other)}"
				title={`${p.name}: ${rupees(p.amount)} (${formatNumber(pct)}%)`}
			>
				<!-- a block too narrow for its share prints none; the list below always has it -->
				{#if pct >= 14}<span class="px-1.5" aria-hidden="true">{formatNumber(pct)}%</span>{/if}
			</div>
		{/each}
	</div>
	<ul class="mt-4 flex flex-col gap-2 text-sm">
		{#each parts as p (p.method)}
			<li class="flex items-center gap-2.5">
				<span class="size-3 shrink-0 rounded-sm" style="background: {colorOf(p.method)}" aria-hidden="true"></span>
				<span class="min-w-0 flex-1 truncate font-semibold">{p.name}</span>
				<span class="tabular"><b>{rupees(p.amount)}</b> <span class="text-slate">· {formatNumber(share(p.amount))}%</span></span>
			</li>
		{/each}
	</ul>
{/if}
