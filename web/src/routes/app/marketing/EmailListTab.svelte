<script lang="ts">
	import { onMount } from 'svelte';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import AddEmailSheet from './AddEmailSheet.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import LoadFailed from './LoadFailed.svelte';
	import { contactSource, dateLabel, type AudienceKey, type Contact } from './marketing.ts';
	import MenuCodes from './MenuCodes.svelte';

	// The email list: people who gave their email at the counter, by scanning the menu code on their table, or added by
	// hand. Only those who said yes get offer emails, and each email has an unsubscribe link. Under the list, the menu
	// codes to put on the tables.
	let { data, onstart }: { data: MarketingData; onstart: (audience: AudienceKey) => void } = $props();

	let adding = $state(false);
	let added = $state('');

	onMount(() => data.loadContacts(true));

	const list = $derived(data.contacts);
	const sums = $derived(
		list
			? [
					{ key: 'subscribed', n: list.subscribed },
					{ key: 'from_scan', n: list.from_table_scan },
					{ key: 'total', n: list.total }
				]
			: []
	);

	function onadded(contact: Contact) {
		data.putContact(contact);
		added = contact.opted_in ? t('mkt.email.added', { email: contact.email }) : t('mkt.email.added_no', { email: contact.email });
		data.loadContacts(true);
	}

	/** "Scanned the menu at Table 3", and the outlet too when there are several. */
	const source = (c: Contact) => [contactSource(c), app.multiOutlet ? c.location_name : ''].filter(Boolean).join(' · ');
</script>

{#if data.contactsState === 'error' && !list}
	<LoadFailed message={data.contactsError} onretry={() => data.loadContacts(true)} />
{:else if !list}
	<div class="mb-6 grid grid-cols-3 gap-2 sm:gap-3" aria-hidden="true">
		{#each [0, 1, 2] as i (i)}<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
	<ul class="flex flex-col gap-2" aria-hidden="true">
		{#each [0, 1, 2] as i (i)}<li class="h-16 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></li>{/each}
	</ul>
	<p class="sr-only" role="status">{t('common.loading')}</p>
{:else}
	<div class="mb-5 flex flex-wrap items-end justify-between gap-3">
		<p class="max-w-xl text-sm text-slate">{t('mkt.email.intro')}</p>
		<div class="flex flex-wrap gap-2">
			{#if list.subscribed}<Button variant="secondary" class="min-h-11" onclick={() => onstart('subscribers')}>{t('mkt.email.write')}</Button>{/if}
			<Button class="min-h-11" onclick={() => (adding = true)}>{t('mkt.email.add')}</Button>
		</div>
	</div>

	{#if !list.email_ready}<div class="mb-4"><Notice kind="info">{t('mkt.email.not_ready')}</Notice></div>{/if}
	{#if added}<div class="mb-4"><Notice kind="success">{added}</Notice></div>{/if}

	<!-- Three numbers side by side, even on a phone. -->
	<dl class="mb-6 grid grid-cols-3 gap-2 sm:gap-3 {data.contactsState === 'loading' ? 'opacity-60' : ''}">
		{#each sums as s (s.key)}
			<div class="flex min-h-24 flex-col justify-between gap-2 rounded-2xl bg-paper p-3 ring-1 ring-rule sm:p-4">
				<dt class="text-xs leading-snug font-semibold text-slate sm:text-sm">{t(`mkt.email.sum.${s.key}`)}</dt>
				<dd class="text-2xl font-extrabold tabular">{formatNumber(s.n)}</dd>
			</div>
		{/each}
	</dl>

	<section class="mb-6 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="mkt-email-people">
		<h2 id="mkt-email-people" class="mb-1 text-lg font-extrabold">{t('mkt.email.people_title')}</h2>
		{#if !list.contacts.length}
			<p class="text-sm text-slate">{t('mkt.email.empty')}</p>
		{:else}
			<!-- One column, two on wide screens; each row draws its top rule and the first row's is clipped. -->
			<ul class="grid grid-cols-1 gap-x-8 overflow-hidden xl:grid-cols-2">
				{#each list.contacts as c (c.id)}
					{@const off = !!c.unsubscribed_at}
					<li class="-mt-px flex items-start justify-between gap-3 border-t border-rule py-3">
						<div class="min-w-0 flex-1">
							<p class="truncate font-bold {off ? 'text-slate' : ''}" title={c.email}>{c.email}</p>
							{#if c.name}<p class="truncate text-sm {off ? 'text-slate' : 'text-ink-2'}">{c.name}</p>{/if}
							<p class="mt-1.5 flex flex-wrap gap-1.5 text-xs font-bold">
								<span class="rounded-lg bg-surface px-2 py-0.5 {off ? 'text-slate' : 'text-ink-2'}">{source(c)}</span>
								{#if off}
									<span class="rounded-lg bg-surface px-2 py-0.5 text-slate">{t('mkt.email.unsubscribed', { date: dateLabel(c.unsubscribed_at) })}</span>
								{:else if !c.opted_in}
									<span class="rounded-lg bg-warning-100 px-2 py-0.5 text-warning">{t('mkt.email.no_offers')}</span>
								{/if}
							</p>
						</div>
						<p class="shrink-0 text-right text-xs text-slate">
							<span class="block">{t('mkt.email.added_on', { date: dateLabel(c.created_at) })}</span>
							{#if c.last_emailed_at}<span class="block">{t('mkt.email.emailed_on', { date: dateLabel(c.last_emailed_at) })}</span>{/if}
						</p>
					</li>
				{/each}
			</ul>
			{#if list.total > list.contacts.length}
				<p class="mt-2 text-xs text-slate">{t('mkt.email.showing', { n: formatNumber(list.contacts.length), total: formatNumber(list.total) })}</p>
			{/if}
		{/if}
	</section>

	<MenuCodes />
{/if}

<AddEmailSheet bind:open={adding} {onadded} />
