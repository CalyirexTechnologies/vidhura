<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { actorName, creditAmount, creditPerson, CREDITS_MODULE, daysAgo, kindLabel, unusualText, type Filters, type Query, type Watch } from './audit.ts';

	// The week at a glance, in the AI's red (spec §17.3): how many risky things happened, anything unusual today
	// (someone doing a risky thing far more than they usually do), and who and what. Each line opens those entries.
	let {
		watch,
		failed = false,
		people,
		onpick
	}: { watch: Watch | null; failed?: boolean; people: Filters['people']; onpick: (filters: Partial<Query>) => void } = $props();

	let showAll = $state(false);
	const unusual = $derived(watch?.unusual_today ?? []);
	const shownUnusual = $derived(showAll ? unusual : unusual.slice(0, 3));
	const topPerson = $derived(Math.max(1, ...(watch?.by_person.map((p) => p.count) ?? [1])));
	const topKind = $derived(Math.max(1, ...(watch?.by_kind.map((k) => k.count) ?? [1])));

	const headline = $derived.by(() => {
		if (!watch) return '';
		if (!watch.risky) return t('audit.watch.none', { days: watch.days });
		if (watch.risky === 1) return t('audit.watch.count_one', { days: watch.days });
		return t('audit.watch.count', { n: formatNumber(watch.risky), days: watch.days });
	});

	// The summary names people; the filter needs their membership. Today's alerts carry it too.
	const idOf = (name: string) =>
		people.find((p) => p.name === name)?.membership_id ?? unusual.find((u) => u.person === name && u.membership_id)?.membership_id ?? '';
	const since = $derived(daysAgo(Math.max(0, (watch?.days ?? 7) - 1)));
	const creditsToday = $derived(watch?.credits_today ?? []);
</script>

{#snippet chevron(cls = 'text-slate')}
	<svg viewBox="0 0 20 20" class="size-4 shrink-0 {cls}" fill="currentColor" aria-hidden="true"
		><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
	>
{/snippet}

{#if !failed || watch}
	<section class="mb-6 overflow-hidden rounded-2xl bg-paper ring-1 ring-accent-200" aria-labelledby="audit-watch" aria-busy={!watch}>
		<div class="relative overflow-hidden bg-accent p-5 text-on-dark sm:p-7">
			<div class="relative max-w-2xl">
				<h2 id="audit-watch" class="eyebrow mb-3 !text-on-dark-2">{t('audit.watch.eyebrow')}</h2>
				{#if !watch}
					<p class="flex items-center gap-2 text-lg font-semibold text-on-dark-2" role="status">
						<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
						{t('audit.watch.loading')}
					</p>
				{:else}
					<p class="text-xl leading-snug font-extrabold sm:text-2xl">{headline}</p>
					{#if !watch.risky}<p class="mt-1 font-semibold text-on-dark-2">{t('audit.watch.none_hint')}</p>{/if}

					{#if unusual.length}
						<h3 class="eyebrow mt-5 mb-2 flex items-center gap-1.5 !text-on-dark">
							<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
								><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
							>
							{t('audit.watch.unusual')}
						</h3>
						<ul class="flex flex-col gap-2">
							{#each shownUnusual as u, i (i)}
								<li>
									<button
										type="button"
										class="flex min-h-11 w-full items-center justify-between gap-3 rounded-xl bg-paper/15 px-4 py-2.5 text-left font-bold ring-1 ring-white/20 transition hover:bg-paper/25"
										onclick={() =>
											onpick(
												u.module === CREDITS_MODULE
													? { person: u.membership_id ?? '', risky: false, since: daysAgo(0), until: '', module: CREDITS_MODULE, q: '' }
													: { person: u.membership_id ?? '', risky: true, since: daysAgo(0), until: '', module: '', q: '' }
											)}
									>
										<span class="min-w-0">{unusualText(u)}</span>
										{@render chevron('text-on-dark')}
									</button>
								</li>
							{/each}
						</ul>
						{#if unusual.length > 3}
							<button type="button" class="mt-1 min-h-11 text-sm font-bold text-on-dark underline underline-offset-4" onclick={() => (showAll = !showAll)} aria-expanded={showAll}>
								{showAll ? t('audit.watch.fewer') : t('audit.watch.more', { n: formatNumber(unusual.length - 3) })}
							</button>
						{/if}
					{/if}

					{#if watch.risky}
						<div class="mt-5">
							<button
								type="button"
								class="inline-flex min-h-11 items-center gap-2 rounded-lg bg-paper px-4 py-2.5 text-sm font-bold text-accent-txt transition hover:bg-accent-100"
								onclick={() => onpick({ risky: true, since, until: '', person: '', module: '', q: '' })}
							>
								{t('audit.watch.see_all', { n: formatNumber(watch.risky) })}
								{@render chevron('text-accent-txt')}
							</button>
						</div>
					{/if}
				{/if}
			</div>
			<svg class="pointer-events-none absolute -right-8 -bottom-10 size-44 opacity-15" viewBox="0 0 100 100" aria-hidden="true">
				<path d="M50 8 86 22v26c0 22-15 38-36 44C29 86 14 70 14 48V22Z" fill="none" stroke="#fff" stroke-width="7" stroke-linejoin="round" />
				<path d="m35 50 10 10 21-22" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round" />
			</svg>
		</div>

		{#if watch?.risky}
			<div class="grid gap-6 p-5 sm:grid-cols-2 sm:p-6">
				<div class="min-w-0">
					<h3 class="eyebrow mb-2">{t('audit.watch.who')}</h3>
					<ul class="flex flex-col">
						{#each watch.by_person as p (`${p.membership_id ?? ""}|${p.person}`)}
							{@const id = p.membership_id || idOf(p.person)}
							<li>
								<button
									type="button"
									class="flex min-h-11 w-full items-center gap-3 rounded-lg px-1 text-left transition enabled:hover:bg-surface disabled:cursor-default"
									disabled={!id}
									onclick={() => onpick({ person: id, risky: true, since, until: '', module: '', q: '' })}
								>
									<span class="w-32 min-w-0 shrink-0 truncate font-semibold sm:w-36">{actorName(p.person)}</span>
									<span class="h-2 flex-1 rounded-full bg-surface" aria-hidden="true"><span class="block h-2 rounded-full bg-accent" style="width: {(p.count / topPerson) * 100}%"></span></span>
									<span class="w-8 shrink-0 text-right font-bold tabular">{formatNumber(p.count)}</span>
								</button>
							</li>
						{/each}
					</ul>
				</div>
				<div class="min-w-0">
					<h3 class="eyebrow mb-2">{t('audit.watch.what')}</h3>
					<ul class="flex flex-col">
						{#each watch.by_kind.slice(0, 6) as k (k.kind)}
							<li class="flex min-h-9 items-center gap-3 px-1">
								<span class="min-w-0 flex-1 truncate text-sm font-semibold" title={kindLabel(k.kind)}>{kindLabel(k.kind)}</span>
								<span class="h-2 w-16 shrink-0 rounded-full bg-surface sm:w-24" aria-hidden="true"><span class="block h-2 rounded-full bg-ink-2" style="width: {(k.count / topKind) * 100}%"></span></span>
								<span class="w-8 shrink-0 text-right font-bold tabular">{formatNumber(k.count)}</span>
							</li>
						{/each}
					</ul>
				</div>
			</div>
		{/if}

		{#if creditsToday.length}
			<!-- What AI and messages used today, person by person: each opens their credit lines. -->
			<div class="border-t border-rule px-5 py-4 sm:px-6">
				<div class="mb-2 flex flex-wrap items-baseline justify-between gap-x-3">
					<h3 class="eyebrow">{t('audit.credits.today')}</h3>
					<button
						type="button"
						class="min-h-11 text-sm font-bold text-ink underline underline-offset-2"
						onclick={() => onpick({ module: CREDITS_MODULE, risky: false, since: daysAgo(0), until: '', person: '', q: '' })}
					>
						{t('audit.credits.see')}
					</button>
				</div>
				<ul class="flex flex-wrap gap-2">
					{#each creditsToday as c (c.membership_id || 'auto')}
						<li>
							<button
								type="button"
								class="inline-flex min-h-11 items-center gap-2 rounded-full bg-paper px-3.5 text-sm ring-1 ring-rule-2 transition hover:bg-surface"
								onclick={() => onpick({ module: CREDITS_MODULE, risky: false, since: daysAgo(0), until: '', person: c.membership_id, q: '' })}
							>
								<span class="font-semibold">{creditPerson(c)}</span>
								<span class="text-slate tabular">{creditAmount(c)}</span>
							</button>
						</li>
					{/each}
				</ul>
			</div>
		{/if}
	</section>
{/if}
