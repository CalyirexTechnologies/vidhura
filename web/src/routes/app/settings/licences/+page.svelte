<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { call, problemText } from '../../todo/todo.ts';
	import LicenceEditor from './LicenceEditor.svelte';
	import { dateLabel, kindLabel, leftLabel, licenceName, TONE, type Kind, type KindKey, type Licence, type Status } from './licences.ts';
	import RenewForm from './RenewForm.svelte';

	let licences = $state<Licence[]>([]);
	let kinds = $state<Kind[]>([]);
	let loading = $state(true);
	let loadError = $state('');
	let flash = $state('');
	let editOpen = $state(false);
	let editing = $state<Licence | null>(null);
	let preset = $state<KindKey | ''>('');
	let renewOpen = $state(false);
	let renewing = $state<Licence | null>(null);
	let session = $state(0); // a fresh form every time a sheet opens

	const canSee = $derived(app.can('business.settings.view') || app.can('tasks.items.manage'));
	const canEdit = $derived(app.can('business.settings.manage') || app.can('tasks.items.manage'));
	const months = (l: Licence) => kinds.find((k) => k.key === l.kind)?.months ?? null;

	const ORDER: Status[] = ['expired', 'expiring', 'ok'];
	const groups = $derived(
		ORDER.map((status) => ({
			status,
			items: licences
				.filter((l) => l.status === status)
				.sort((a, b) => (a.days_left ?? 1e6) - (b.days_left ?? 1e6) || licenceName(a).localeCompare(licenceName(b)))
		}))
	);
	/** What this kind of business usually holds and hasn't added yet. */
	const suggestions = $derived(kinds.filter((k) => k.suggested && k.key !== 'custom' && !licences.some((l) => l.kind === k.key)));

	async function load() {
		const [l, k] = await Promise.all([call(api.GET('/api/licences/')), call(api.GET('/api/licences/catalogue/'))]);
		loading = false;
		if (l.data) {
			licences = l.data;
			loadError = '';
		} else loadError = problemText(l);
		if (k.data) kinds = k.data;
		openLinked();
	}

	/** /app/settings/licences?licence=<id> (from To-do and Home): open that licence, ready to renew when it is due. */
	function openLinked() {
		const id = page.url.searchParams.get('licence');
		if (!id) return;
		const url = new URL(page.url.href);
		url.searchParams.delete('licence');
		goto(url, { replace: true, shallow: true });
		const found = licences.find((l) => l.id === id);
		if (!found || !canEdit) return;
		if (found.expires && found.status !== 'ok') renew(found);
		else edit(found);
	}

	function edit(l: Licence | null, kind: KindKey | '' = '') {
		editing = l;
		preset = kind;
		session++;
		editOpen = true;
	}

	function renew(l: Licence) {
		renewing = l;
		session++;
		renewOpen = true;
	}

	function say(text: string) {
		flash = text;
		setTimeout(() => (flash = ''), 6000);
	}

	async function saved(l: Licence, added: boolean) {
		editOpen = false;
		say(t(added ? 'lic.added' : 'lic.saved', { name: licenceName(l) }));
		await load();
	}

	async function removed(l: Licence) {
		editOpen = false;
		say(t('lic.removed', { name: licenceName(l) }));
		await load();
	}

	async function renewed(l: Licence) {
		renewOpen = false;
		say(t('lic.renew_done', { name: licenceName(l), date: dateLabel(l.expires_on) }));
		await load();
	}

	function whenLine(l: Licence): string {
		if (!l.expires_on) return t('lic.details_only');
		return t(l.status === 'expired' ? 'lic.expired_on' : 'lic.expires_on', { date: dateLabel(l.expires_on) });
	}

	$effect(() => {
		if (!app.session) return;
		untrack(load);
	});
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('lic.title')} intro={t('lic.intro')}>
	{#snippet actions()}{#if canEdit}<Button onclick={() => edit(null)}>{t('lic.add')}</Button>{/if}{/snippet}
</PageHeader>

{#if app.session && !canSee}
	<Notice kind="warning">{t('lic.no_access')}</Notice>
{:else}
	{#if flash}
		<div class="pointer-events-none fixed inset-x-4 bottom-24 z-30 mx-auto flex max-w-md justify-center">
			<div class="pointer-events-auto w-full shadow-lg"><Notice kind="success">{flash}</Notice></div>
		</div>
	{/if}

	{#if loading}
		<p class="text-slate">{t('common.loading')}</p>
	{:else if loadError}
		<Notice kind="danger">{loadError} <button class="font-semibold underline" onclick={load}>{t('common.retry')}</button></Notice>
	{:else}
		{#if !licences.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('lic.empty')}</p>
		{/if}

		{#each groups as group (group.status)}
			{#if group.items.length}
				<section class="mb-8" aria-labelledby="lic-{group.status}">
					<h2 id="lic-{group.status}" class="eyebrow mb-3 {group.status === 'expired' ? '!text-danger' : ''}">
						{t(`lic.group.${group.status}`)} · {group.items.length}
					</h2>
					<ul class="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
						{#each group.items as l (l.id)}
							<li class="flex flex-col rounded-2xl bg-paper p-4 ring-1 sm:p-5 {l.status === 'expired' ? 'ring-danger/35' : 'ring-rule'}">
								<div class="flex items-start justify-between gap-3">
									<div class="min-w-0">
										<p class="leading-snug font-extrabold">{licenceName(l)}</p>
										<p class="mt-0.5 text-sm text-slate">{l.location_name || t('lic.whole_business')}</p>
										{#if l.number}<p class="text-sm break-all text-slate">{l.number}</p>{/if}
									</div>
									<span class="shrink-0 rounded-full px-2.5 py-0.5 text-xs leading-5 font-bold whitespace-nowrap {TONE[l.status]}">{leftLabel(l.days_left)}</span>
								</div>
								<p class="mt-3 text-sm text-ink-2">
									<span class="font-semibold">{whenLine(l)}</span>
									{#if l.task}<span class="text-slate"> · {t('lic.on_todo')}</span>
									{:else if l.status === 'ok' && l.remind_from}<span class="text-slate"> · {t('lic.remind_from', { date: dateLabel(l.remind_from) })}</span>{/if}
								</p>
								{#if canEdit || l.document_url}
									<div class="mt-auto flex flex-wrap items-center gap-2 pt-3">
										{#if canEdit && l.expires && l.status !== 'ok'}
											<Button class="min-h-11" onclick={() => renew(l)}>{t('lic.renewed')}</Button>
										{/if}
										{#if canEdit}<Button variant="secondary" class="min-h-11" onclick={() => edit(l)}>{t('common.edit')}</Button>{/if}
										{#if l.document_url}
											<a href={l.document_url} target="_blank" rel="noopener" class="inline-flex min-h-11 items-center px-1 text-sm font-semibold text-accent-txt underline underline-offset-2">{t('lic.document_open')}</a>
										{/if}
									</div>
								{/if}
							</li>
						{/each}
					</ul>
				</section>
			{/if}
		{/each}

		{#if canEdit && suggestions.length}
			<section class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="lic-suggest">
				<h2 id="lic-suggest" class="font-bold">{t('lic.suggest_title')}</h2>
				<p class="mt-0.5 text-sm text-slate">{t('lic.suggest_intro')}</p>
				<div class="mt-3 flex flex-wrap gap-2">
					{#each suggestions as k (k.key)}
						<button
							type="button"
							onclick={() => edit(null, k.key as KindKey)}
							class="inline-flex min-h-11 items-center gap-1.5 rounded-full bg-wash px-3.5 text-sm font-semibold text-ink ring-1 ring-rule-2 transition hover:bg-surface"
						>
							<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-accent-txt" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"
								><path d="M10 4.5v11M4.5 10h11" /></svg
							>
							{kindLabel(k.key, k.label)}
						</button>
					{/each}
				</div>
			</section>
		{/if}
	{/if}
{/if}

<Sheet bind:open={editOpen} title={editing ? t('lic.edit') : t('lic.add')}>
	{#key session}
		<LicenceEditor licence={editing} {kinds} {preset} onsaved={saved} onremoved={removed} oncancel={() => (editOpen = false)} />
	{/key}
</Sheet>

<Sheet bind:open={renewOpen} title={t('lic.renew_title')}>
	{#if renewing}
		{#key session}
			<RenewForm licence={renewing} months={months(renewing)} onrenewed={renewed} oncancel={() => (renewOpen = false)} />
		{/key}
	{/if}
</Sheet>
