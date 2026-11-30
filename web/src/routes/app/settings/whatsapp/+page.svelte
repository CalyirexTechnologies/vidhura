<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';

	// Settings → WhatsApp: the business's own number sends bills, the daily report, offers and invites. It is linked
	// once by scanning a code with the phone (WhatsApp → Linked devices), the same way as WhatsApp Web.
	type State = 'off' | 'down' | 'starting' | 'qr' | 'connected' | 'disconnected' | 'error';
	type Status = { state: State; phone: string | null; qr?: string | null; offer_cap?: number; error?: string };

	let status = $state<Status | null>(null);
	let busy = $state(false);
	let problem = $state('');
	let testTo = $state('');
	let testBusy = $state(false);
	let testDone = $state('');
	let confirming = $state(false);
	let denied = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let gone = false;

	const waiting = $derived(status?.state === 'starting' || status?.state === 'qr');

	/** 919000000902 → +91 90000 00902 */
	function pretty(phone: string | null | undefined): string {
		const d = (phone ?? '').replace(/\D/g, '');
		if (d.length === 12 && d.startsWith('91')) return `+91 ${d.slice(2, 7)} ${d.slice(7)}`;
		return d ? `+${d}` : '';
	}

	async function load() {
		clearTimeout(timer);
		try {
			const { data, error, response } = await api.GET('/api/whatsapp/');
			const code = response.status;
			if (data) status = data as unknown as Status;
			else if (error) {
				problem = readError(error).message;
				if (code === 403) {
					denied = true; // not this role's setting: say so, and stop asking
					return;
				}
				status ??= { state: 'down', phone: null };
			}
		} catch {
			status = { state: 'down', phone: null };
		}
		if (gone) return;
		// While a code is on screen it changes every few seconds, and the page notices the scan right away.
		timer = setTimeout(load, waiting ? 2500 : 15000);
	}

	async function link() {
		busy = true;
		problem = '';
		const { data, error } = await api.POST('/api/whatsapp/');
		busy = false;
		if (error) problem = readError(error).message;
		if (data) status = data as unknown as Status;
		void load();
	}

	async function unlink() {
		busy = true;
		const { data, error } = await api.POST('/api/whatsapp/logout/');
		busy = false;
		confirming = false;
		if (error) problem = readError(error).message;
		if (data) status = data as unknown as Status;
		void load();
	}

	async function sendTest(event: SubmitEvent) {
		event.preventDefault();
		testBusy = true;
		testDone = '';
		problem = '';
		const { error } = await api.POST('/api/whatsapp/test/', { body: { to: testTo } });
		testBusy = false;
		if (error) problem = readError(error).message;
		else testDone = t('wa.test_sent', { phone: pretty(testTo.length === 10 ? `91${testTo}` : testTo) });
	}

	onMount(() => {
		testTo = (app.me?.user.phone ?? '').replace(/\D/g, '').slice(-10);
		void load();
	});
	onDestroy(() => {
		gone = true;
		clearTimeout(timer);
	});
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('wa.title')} intro={t('wa.intro')} />

{#if problem}<div class="mb-4"><Notice kind="danger">{problem}</Notice></div>{/if}

{#if denied}
	<!-- the reason is in the notice above -->
{:else if !status}
	<div class="h-64 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
{:else if status.state === 'connected'}
	<div class="grid gap-4 lg:grid-cols-[1.1fr_1fr]">
		<section class="rounded-2xl bg-paper p-6 ring-1 ring-rule sm:p-8">
			<div class="flex items-center gap-4">
				<span class="grid size-12 shrink-0 place-items-center rounded-full bg-accent-100 text-accent-txt" aria-hidden="true">
					<svg viewBox="0 0 24 24" class="size-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5" /></svg>
				</span>
				<div class="min-w-0">
					<p class="eyebrow">{t('wa.linked')}</p>
					<p class="text-xl font-extrabold tracking-tight tabular-nums">{pretty(status.phone)}</p>
				</div>
			</div>
			<h2 class="mt-7 text-sm font-bold text-ink">{t('wa.sends_title')}</h2>
			<ul class="mt-3 flex flex-col gap-2.5 text-sm text-slate">
				{#each [t('wa.sends.bills'), t('wa.sends.report'), t('wa.sends.offers', { cap: String(status.offer_cap ?? 150) }), t('wa.sends.invites')] as line (line)}
					<li class="flex gap-2.5"><span class="mt-[0.45rem] size-1.5 shrink-0 rounded-full bg-accent"></span>{line}</li>
				{/each}
			</ul>
			<p class="mt-6 text-xs leading-relaxed text-slate">{t('wa.phone_tip')}</p>
			<div class="mt-6 border-t border-rule pt-5">
				{#if confirming}
					<p class="text-sm font-semibold">{t('wa.unlink_confirm')}</p>
					<div class="mt-3 flex flex-wrap gap-2">
						<Button variant="danger" loading={busy} onclick={unlink}>{t('wa.unlink_yes')}</Button>
						<Button variant="ghost" onclick={() => (confirming = false)}>{t('common.cancel')}</Button>
					</div>
				{:else}
					<Button variant="secondary" onclick={() => (confirming = true)}>{t('wa.unlink')}</Button>
				{/if}
			</div>
		</section>

		<section class="h-fit rounded-2xl bg-paper p-6 ring-1 ring-rule sm:p-8">
			<h2 class="font-extrabold">{t('wa.test_title')}</h2>
			<form class="mt-4 flex flex-col gap-4" onsubmit={sendTest}>
				<Field id="wa-to" label={t('wa.test_to')}>
					<input id="wa-to" class="input tabular-nums" inputmode="tel" autocomplete="tel" maxlength="13" bind:value={testTo} required />
				</Field>
				<div><Button type="submit" loading={testBusy}>{t('wa.test_send')}</Button></div>
				{#if testDone}<Notice kind="success">{testDone}</Notice>{/if}
			</form>
		</section>
	</div>
{:else if waiting}
	<section class="grid gap-8 rounded-2xl bg-paper p-6 ring-1 ring-rule sm:p-8 md:grid-cols-[auto_1fr] md:items-center">
		<div class="mx-auto grid size-64 place-items-center rounded-2xl bg-white p-3 ring-1 ring-rule sm:size-72">
			{#if status.qr}
				<img src={status.qr} alt={t('wa.qr_alt')} class="size-full [image-rendering:pixelated]" />
			{:else}
				<div class="flex flex-col items-center gap-3 text-sm text-slate">
					<span class="size-8 animate-spin rounded-full border-2 border-rule border-t-accent"></span>
					{t('wa.state.starting')}
				</div>
			{/if}
		</div>
		<div class="min-w-0">
			<h2 class="text-xl font-extrabold tracking-tight">{t('wa.scan_title')}</h2>
			<ol class="mt-5 flex flex-col gap-4">
				{#each [t('wa.step1'), t('wa.step2'), t('wa.step3')] as step, i (i)}
					<li class="flex gap-3.5">
						<span class="grid size-7 shrink-0 place-items-center rounded-full bg-accent-100 text-sm font-bold text-accent-txt">{i + 1}</span>
						<span class="pt-0.5 text-sm leading-relaxed">{step}</span>
					</li>
				{/each}
			</ol>
			<p class="mt-6 text-xs text-slate">{t('wa.qr_refresh')}</p>
		</div>
	</section>
{:else if status.state === 'off'}
	<Notice kind="info">{t('wa.state.off')}</Notice>
{:else}
	<section class="flex flex-col items-start gap-4 rounded-2xl bg-paper p-6 ring-1 ring-rule sm:p-8">
		<div>
			<h2 class="text-xl font-extrabold tracking-tight">{t('wa.not_linked')}</h2>
			<p class="mt-1.5 max-w-prose text-sm text-slate">
				{status.state === 'down' ? t('wa.state.down') : status.state === 'error' ? t('wa.state.error') : t('wa.not_linked_hint')}
			</p>
		</div>
		<Button loading={busy} onclick={status.state === 'down' ? load : link}>
			{status.state === 'down' ? t('wa.retry') : t('wa.link')}
		</Button>
	</section>
{/if}
