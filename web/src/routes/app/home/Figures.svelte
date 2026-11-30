<script lang="ts">
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { readLocal, writeLocal, type Dashboard } from './types.ts';

	// Today's figures as cards. Which cards show is a per-device choice (Customise), kept in localStorage.
	let { dash, weekday }: { dash: Dashboard | null; weekday: string } = $props();

	type Key = 'sales' | 'expected' | 'bills' | 'avg' | 'net' | 'gst' | 'discount' | 'refunds' | 'voided';
	const ALL: Key[] = ['sales', 'expected', 'bills', 'avg', 'net', 'gst', 'discount', 'refunds', 'voided'];
	const DEFAULT: Key[] = ['sales', 'expected', 'bills', 'avg'];
	const STORE = 'eq.home.figures';

	function saved(): Key[] {
		try {
			const raw = JSON.parse(readLocal(STORE) ?? 'null');
			if (Array.isArray(raw)) return ALL.filter((k) => raw.includes(k));
		} catch {
			// a damaged value falls back to the usual four
		}
		return DEFAULT;
	}

	let picked = $state<Key[]>(saved());
	let open = $state(false);

	const label: Record<Key, () => string> = {
		sales: () => t('home.fig.sales'),
		expected: () => t('home.fig.expected'),
		bills: () => t('home.today.bills'),
		avg: () => t('home.today.avg_bill'),
		net: () => t('home.fig.net'),
		gst: () => t('home.fig.gst'),
		discount: () => t('home.fig.discounts'),
		refunds: () => t('home.fig.refunds'),
		voided: () => t('home.fig.voided')
	};

	function toggle(key: Key, on: boolean) {
		picked = ALL.filter((k) => (k === key ? on : picked.includes(k)));
		writeLocal(STORE, JSON.stringify(picked));
	}

	/** Averages read better in whole rupees. */
	const whole = (paise: number) => Math.round(paise / 100) * 100;

	// Today against the same weekday last week by this time, in words (not only an arrow).
	const compare = $derived.by(() => {
		if (!dash) return null;
		const day = dash.today;
		if (!day.bills) return { tone: 'none', arrow: '', text: t('home.today.none_yet') };
		const before = day.same_time_last_week?.sales_paise ?? day.same_day_last_week?.sales_paise ?? 0;
		if (!before) return { tone: 'none', arrow: '', text: t('home.today.no_compare', { day: weekday }) };
		const change = Math.round(((day.sales_paise - before) / before) * 100);
		const pct = `${formatNumber(Math.abs(change))}%`;
		if (change > 0) return { tone: 'up', arrow: '↑', text: t('home.today.up', { pct, day: weekday }) };
		if (change < 0) return { tone: 'down', arrow: '↓', text: t('home.today.down', { pct, day: weekday }) };
		return { tone: 'same', arrow: '', text: t('home.today.same', { day: weekday }) };
	});

	type Card = { key: Key; label: string; value: string; note?: string; noteTone?: string; arrow?: string; warn?: boolean; hero?: boolean };

	const cards = $derived.by((): Card[] => {
		if (!dash) return [];
		const d = dash.today;
		const out: Card[] = [];
		for (const key of picked) {
			if (key === 'sales') {
				out.push({
					key,
					label: label.sales(),
					value: rupees(d.sales_paise, { decimals: false }),
					note: compare?.text,
					arrow: compare?.arrow,
					noteTone: compare?.tone === 'up' ? 'text-success' : compare?.tone === 'down' ? 'text-warning' : 'text-slate',
					hero: true
				});
			} else if (key === 'expected') {
				if (dash.expected_by_close_paise === null) continue;
				out.push({ key, label: label.expected(), value: rupees(whole(dash.expected_by_close_paise)), note: t('home.fig.expected_note', { day: weekday }) });
			} else if (key === 'bills') {
				// People who came (the guest count taken at billing), next to the bills, once there is one.
				const people = d.guests
					? d.per_guest_paise
						? t('home.today.people_each', { n: formatNumber(d.guests), amount: rupees(whole(d.per_guest_paise)) })
						: t('home.today.people', { n: formatNumber(d.guests) })
					: undefined;
				out.push({ key, label: label.bills(), value: formatNumber(d.bills), note: people });
			}
			else if (key === 'avg') out.push({ key, label: label.avg(), value: rupees(whole(d.average_bill_paise)) });
			else if (key === 'net') out.push({ key, label: label.net(), value: rupees(d.net_sales_paise, { decimals: false }) });
			else if (key === 'gst') out.push({ key, label: label.gst(), value: rupees(d.gst_paise) });
			else if (key === 'discount') out.push({ key, label: label.discount(), value: rupees(d.discount_paise) });
			else if (key === 'refunds') out.push({ key, label: label.refunds(), value: rupees(d.refunded_paise) });
			else out.push({ key, label: label.voided(), value: formatNumber(d.voided_bills), warn: d.voided_bills > 0 });
		}
		return out;
	});

	// Two columns on phones: Sales spans both; a last card left alone does too, so no row is half empty.
	const restCount = $derived(cards.filter((c) => !c.hero).length);
	function wide(card: Card): boolean {
		if (card.hero) return true;
		const rest = cards.filter((c) => !c.hero);
		return restCount % 2 === 1 && rest[rest.length - 1] === card;
	}
</script>

<div class="mb-3 flex flex-wrap items-end justify-between gap-x-3 gap-y-2">
	<h2 id="home-today" class="text-xl font-extrabold">{t('home.today.title')}</h2>
	<div class="flex items-center gap-1">
		<Button variant="ghost" onclick={() => (open = true)}>
			<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
				><path
					d="M3 5.75A.75.75 0 0 1 3.75 5h6.5a.75.75 0 0 1 0 1.5h-6.5A.75.75 0 0 1 3 5.75Zm10.5-1.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Zm-3 1.5a3 3 0 0 1 5.83-1h.92a.75.75 0 0 1 0 1.5h-.92a3 3 0 0 1-5.83-.5ZM3 14.25a.75.75 0 0 1 .75-.75h.92a3 3 0 1 1 0 1.5h-.92a.75.75 0 0 1-.75-.75Zm4.5-1.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Zm2.25 1.5a.75.75 0 0 1 .75-.75h5.75a.75.75 0 0 1 0 1.5H10.5a.75.75 0 0 1-.75-.75Z"
				/></svg
			>
			{t('home.fig.customise')}
		</Button>
		<a href="/app/reports" class="px-2 py-2 text-sm font-bold text-accent-txt hover:underline">{t('home.today.reports')}</a>
	</div>
</div>

{#if !dash}
	<ul class="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-hidden="true">
		{#each DEFAULT as key, i (key)}
			<li class="rounded-2xl bg-paper p-5 ring-1 ring-rule {i === 0 ? 'col-span-2 lg:col-span-1' : ''} {i === 3 ? 'col-span-2 lg:col-span-1' : ''}">
				<span class="mb-3 block h-3 w-20 animate-pulse rounded bg-surface"></span>
				<span class="block h-7 w-28 animate-pulse rounded bg-surface"></span>
			</li>
		{/each}
	</ul>
{:else if !cards.length}
	<p class="rounded-2xl bg-paper p-5 text-sm text-slate ring-1 ring-rule">{t('home.fig.none')}</p>
{:else}
	<ul class="grid grid-cols-2 gap-3 lg:grid-cols-4">
		{#each cards as card (card.key)}
			<li class="min-w-0 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5 {wide(card) ? 'col-span-2 lg:col-span-1' : ''}">
				<p class="text-sm font-semibold text-slate">{card.label}</p>
				<p class="mt-1 font-extrabold [overflow-wrap:anywhere] {card.hero ? 'text-3xl' : 'text-2xl'} {card.warn ? 'text-warning' : ''}">{card.value}</p>
				{#if card.note}
					<p class="mt-1 text-sm {card.noteTone ?? 'text-slate'} {card.hero ? 'font-semibold' : ''}">
						{#if card.arrow}<span aria-hidden="true">{card.arrow}</span>{/if}
						{card.note}
					</p>
				{/if}
			</li>
		{/each}
	</ul>
{/if}

<Sheet bind:open title={t('home.fig.customise_title')}>
	<p class="mb-4 text-sm text-slate">{t('home.fig.customise_intro')}</p>
	<fieldset>
		<legend class="sr-only">{t('home.fig.customise_title')}</legend>
		<ul class="divide-y divide-rule rounded-xl ring-1 ring-rule">
			{#each ALL as key (key)}
				<li>
					<label class="flex cursor-pointer items-center gap-3 px-4 py-3 font-semibold">
						<input
							type="checkbox"
							class="size-5 accent-ink"
							checked={picked.includes(key)}
							onchange={(e) => toggle(key, e.currentTarget.checked)}
						/>
						{label[key]()}
					</label>
				</li>
			{/each}
		</ul>
	</fieldset>
	<p class="mt-3 text-xs text-slate">{t('home.fig.expected_hint')}</p>
	<div class="mt-5 flex justify-end">
		<Button onclick={() => (open = false)}>{t('home.fig.done')}</Button>
	</div>
</Sheet>
