<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';

	// Settings → Daily report: when the owner gets the day's numbers on WhatsApp, and the end-of-day sales report by
	// email (address, time, time zone, sections), the hourly store pulse email (on/off, first and last hour), with a
	// preview, "email it now", and the delivery log that says honestly what went out (accepted by the mail server,
	// held while email isn't set up, failed and retried).

	type Report = { date: string; text: string; sales_paise: number; bills: number; change_pct: number | null; alerts: string[] };
	type Delivery = {
		id: string;
		channel: string;
		trigger: string;
		report_date: string;
		slot: string;
		to: string;
		status: 'sending' | 'sent' | 'held' | 'retry' | 'failed';
		status_note: string;
		attempts: number;
		summary: string;
		created_at: string;
	};

	const ZONES = ['Asia/Kolkata', 'Asia/Dubai', 'Asia/Singapore', 'Asia/Kathmandu', 'Asia/Dhaka', 'Europe/London', 'America/New_York', 'UTC'];
	const METRICS = ['sales', 'payments', 'dues', 'items', 'customers', 'adjustments', 'comparison', 'observations'];
	const HOURS = Array.from({ length: 24 }, (_, h) => h);
	const hourLabel = (h: number) => `${String(h).padStart(2, '0')}:00`;

	let isActive = $state(true);
	let times = $state<string[]>([]);
	let lastSent = $state<string | null>(null);
	let newTime = $state('21:00');
	let email = $state('');
	let emailError = $state('');
	let emailActive = $state(true);
	let emailTime = $state('21:30');
	let zone = $state('');
	let metrics = $state<string[]>([...METRICS]);
	let metricLabels = $state<Record<string, string>>({});
	let pulseActive = $state(false);
	let pulseStart = $state(9);
	let pulseEnd = $state(22);
	let emailReady = $state(false);
	let checkedAt = $state<string | null>(null);
	let report = $state<Report | null>(null);
	let deliveries = $state<Delivery[]>([]);
	let previewHtml = $state('');
	let loadError = $state('');
	let notice = $state<{ kind: 'success' | 'info' | 'danger'; text: string } | null>(null);
	let emailNotice = $state<{ kind: 'success' | 'info' | 'danger'; text: string } | null>(null);
	let saving = $state(false);
	let savingEmail = $state(false);
	let sending = $state(false);
	let emailing = $state(false);
	let previewing = $state(false);

	const canEdit = $derived(app.can('business.settings.manage'));
	const canSee = $derived(app.can('reports.sales.view'));
	const stale = $derived(!!checkedAt && Date.now() - new Date(checkedAt).getTime() > 30 * 60 * 1000);

	async function loadLog() {
		const { data } = await api.GET('/api/home/eod-report/deliveries/');
		if (data) deliveries = data as unknown as Delivery[];
	}

	async function load() {
		loadError = '';
		try {
			const [s, r] = await Promise.all([api.GET('/api/home/digest/settings/'), api.GET('/api/home/digest/')]);
			if (!s.data) {
				loadError = readError(s.error).message || t('common.error');
				return;
			}
			isActive = s.data.is_active;
			times = [...s.data.times];
			email = s.data.email ?? '';
			emailActive = s.data.email_active ?? true;
			emailTime = s.data.email_time ?? '21:30';
			zone = s.data.timezone ?? '';
			metrics = [...(s.data.email_metrics ?? METRICS)];
			metricLabels = s.data.metric_choices ?? {};
			pulseActive = s.data.pulse_active ?? false;
			pulseStart = s.data.pulse_start ?? 9;
			pulseEnd = s.data.pulse_end ?? 22;
			emailReady = s.data.email_ready;
			checkedAt = s.data.checked_at ?? null;
			lastSent = s.data.last_sent_at ?? null;
			report = (r.data as Report | undefined) ?? null;
			loadLog();
		} catch {
			loadError = t('common.error');
		}
	}

	function addTime() {
		if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(newTime) || times.includes(newTime) || times.length >= 6) return;
		times = [...times, newTime].sort();
	}

	function nextTime(): string {
		const now = new Date();
		const hm = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
		return times.find((x) => x > hm) ?? times[0] ?? '';
	}

	function toggleMetric(key: string, on: boolean) {
		metrics = on ? METRICS.filter((m) => m === key || metrics.includes(m)) : metrics.filter((m) => m !== key);
	}

	/** Saves everything on the page; `which` says whose notice reports it. */
	async function save(which: 'whatsapp' | 'email') {
		notice = emailNotice = null;
		emailError = '';
		const address = email.trim();
		if (address && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(address)) {
			emailError = t('daily.email_bad');
			return;
		}
		if (pulseStart > pulseEnd) {
			emailNotice = { kind: 'danger', text: t('pulse.order_bad') };
			return;
		}
		if (which === 'email') savingEmail = true;
		else saving = true;
		const { data, error } = await api.PUT('/api/home/digest/settings/', {
			body: {
				is_active: isActive,
				times,
				email: address,
				email_active: emailActive,
				email_time: emailTime,
				timezone: zone,
				email_metrics: metrics as ('sales' | 'payments' | 'dues' | 'items' | 'customers' | 'adjustments' | 'comparison' | 'observations')[],
				pulse_active: pulseActive,
				pulse_start: pulseStart,
				pulse_end: pulseEnd
			}
		});
		saving = savingEmail = false;
		if (!data) {
			const problem = readError(error);
			emailError = problem.fields.email ?? '';
			if (problem.fields.pulse_end && !problem.message) problem.message = problem.fields.pulse_end;
			const bad = { kind: 'danger' as const, text: problem.message || t('common.error') };
			if (which === 'email') emailNotice = problem.message || !emailError ? bad : null;
			else notice = problem.message || !emailError ? bad : null;
			return;
		}
		times = [...data.times];
		email = data.email ?? '';
		if (which === 'email') {
			const pulse = data.pulse_active && email ? ` ${t('pulse.saved', { start: hourLabel(data.pulse_start ?? pulseStart), end: hourLabel(data.pulse_end ?? pulseEnd) })}` : '';
			emailNotice = { kind: 'success', text: (emailActive && email ? t('eod.saved', { time: data.email_time ?? emailTime }) : t('eod.saved_off')) + pulse };
		}
		else notice = { kind: 'success', text: isActive && times.length ? t('daily.saved', { time: nextTime() }) : t('daily.saved_off') };
	}

	async function sendNow() {
		sending = true;
		notice = null;
		const { data, error, response } = await api.POST('/api/home/digest/');
		sending = false;
		const body = (data ?? error ?? {}) as Partial<Report> & { channel?: string; detail?: string };
		if (body.text) report = body as Report;
		if (response.ok) notice = { kind: body.channel === 'dev' ? 'info' : 'success', text: body.channel === 'dev' ? t('daily.sent_dev') : t('daily.sent') };
		else notice = { kind: 'info', text: response.status === 503 ? t('daily.not_setup') : body.detail || t('common.error') };
	}

	async function emailNow() {
		emailNotice = null;
		if (!email.trim()) {
			emailNotice = { kind: 'info', text: t('eod.need_email') };
			return;
		}
		emailing = true;
		const { data, error } = await api.POST('/api/home/eod-report/email/', { body: {} });
		emailing = false;
		const d = (data ?? error) as Partial<Delivery> & { detail?: string; to?: string | string[] } | undefined;
		if (d?.status) emailNotice = { kind: d.status === 'sent' ? 'success' : d.status === 'held' ? 'info' : 'danger', text: d.status_note || t(`eod.status.${d.status}`) };
		else emailNotice = { kind: 'danger', text: readError(error).message || t('common.error') };
		loadLog();
	}

	async function togglePreview() {
		if (previewHtml) {
			previewHtml = '';
			return;
		}
		previewing = true;
		const { data } = await api.GET('/api/home/eod-report/', { params: { query: { html: true } } });
		previewing = false;
		previewHtml = ((data as { html?: string } | undefined)?.html ?? '') as string;
	}

	const chip: Record<Delivery['status'], string> = {
		sent: 'bg-accent-100 text-accent',
		held: 'bg-info-100 text-info',
		retry: 'bg-warning-100 text-warning',
		failed: 'bg-danger-100 text-danger',
		sending: 'bg-surface text-ink-2'
	};

	onMount(() => {
		if (canSee) load();
	});
</script>

<PageHeader eyebrow={t('nav.group.settings')} title={t('daily.title')} intro={t('daily.intro')} />

{#if !canSee}
	<Notice kind="warning">{t('daily.no_access')}</Notice>
{:else if loadError}
	<div class="flex flex-col items-start gap-3">
		<Notice kind="danger">{loadError}</Notice>
		<Button variant="secondary" onclick={load}>{t('common.retry')}</Button>
	</div>
{:else}
	<div class="grid gap-5 lg:grid-cols-2">
		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<label class="flex items-center justify-between gap-4">
				<span class="font-extrabold">{t('daily.on')}</span>
				<input type="checkbox" class="size-5 accent-ink" bind:checked={isActive} disabled={!canEdit} />
			</label>
			<h2 class="mt-5 mb-2 text-sm font-bold text-ink-2">{t('daily.times')}</h2>
			<div class="flex flex-wrap gap-2">
				{#each times as time (time)}
					<span class="inline-flex items-center gap-1 rounded-full bg-surface py-1 pr-1 pl-3 text-sm font-bold tabular">
						{time}
						{#if canEdit}
							<button type="button" class="grid size-6 place-items-center rounded-full hover:bg-rule" aria-label={t('daily.remove_time', { time })} onclick={() => (times = times.filter((x) => x !== time))}>
								<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true"><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg>
							</button>
						{/if}
					</span>
				{/each}
			</div>
			{#if canEdit}
				<div class="mt-3 flex items-center gap-2">
					<label class="sr-only" for="daily-time">{t('daily.add_time')}</label>
					<input id="daily-time" type="time" class="input w-36" bind:value={newTime} />
					<Button variant="secondary" onclick={addTime} disabled={times.length >= 6}>{t('daily.add_time')}</Button>
				</div>
				<p class="mt-2 text-sm text-slate">{t('daily.times_hint')}</p>
				<div class="mt-5"><Button loading={saving} onclick={() => save('whatsapp')}>{t('daily.save')}</Button></div>
			{/if}
			{#if lastSent}<p class="mt-4 text-sm text-slate">{t('daily.last_sent', { when: new Date(lastSent).toLocaleString() })}</p>{/if}
			{#if notice}<div class="mt-4" role="status"><Notice kind={notice.kind}>{notice.text}</Notice></div>{/if}
		</section>

		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6">
			<h2 class="font-extrabold">{t('daily.preview')}</h2>
			{#if report}
				<pre class="mt-3 rounded-xl bg-wash p-4 font-sans text-sm leading-relaxed whitespace-pre-wrap text-ink">{report.text}</pre>
			{:else}
				<p class="mt-3 text-slate">{t('common.loading')}</p>
			{/if}
			<div class="mt-4"><Button variant="secondary" loading={sending} onclick={sendNow}>{t('daily.send_now')}</Button></div>
		</section>

		<section class="rounded-2xl bg-paper p-5 ring-1 ring-rule sm:p-6 lg:col-span-2" aria-labelledby="eod-title">
			<h2 id="eod-title" class="text-lg font-extrabold">{t('eod.section')}</h2>
			<p class="mt-1 max-w-3xl text-sm text-slate">{t('eod.intro')}</p>
			<div class="mt-3 flex flex-col gap-2">
				<Notice kind={emailReady ? 'info' : 'warning'}>{emailReady ? t('eod.ready') : t('eod.not_ready')}</Notice>
				{#if !checkedAt}
					<Notice kind="warning">{t('eod.not_checked')}</Notice>
				{:else if stale}
					<Notice kind="warning">{t('eod.stale', { when: new Date(checkedAt).toLocaleString() })}</Notice>
				{:else}
					<p class="text-sm text-slate">{t('eod.checked', { when: new Date(checkedAt).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) })}</p>
				{/if}
			</div>

			<div class="mt-5 grid gap-5 lg:grid-cols-2">
				<div class="flex flex-col gap-4">
					<label class="flex items-center justify-between gap-4">
						<span class="font-bold">{t('eod.on')}</span>
						<input type="checkbox" class="size-5 accent-ink" bind:checked={emailActive} disabled={!canEdit} />
					</label>
					<Field id="daily-email" label={t('eod.to')} hint={t('eod.to_hint')} error={emailError}>
						<input
							id="daily-email"
							type="email"
							inputmode="email"
							autocomplete="email"
							autocapitalize="off"
							spellcheck="false"
							maxlength="254"
							class="input"
							bind:value={email}
							disabled={!canEdit}
							aria-invalid={emailError ? 'true' : undefined}
						/>
					</Field>
					<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
						<Field id="eod-time" label={t('eod.time')}>
							<input id="eod-time" type="time" class="input" bind:value={emailTime} disabled={!canEdit} />
						</Field>
						<Field id="eod-zone" label={t('eod.zone')}>
							<select id="eod-zone" class="input" bind:value={zone} disabled={!canEdit}>
								<option value="">{t('eod.zone_business')}</option>
								{#each ZONES as z (z)}<option value={z}>{z}</option>{/each}
							</select>
						</Field>
					</div>
				</div>
				<fieldset class="flex flex-col gap-2">
					<legend class="mb-2 text-sm font-semibold text-ink-2">{t('eod.metrics')}</legend>
					{#each METRICS as m (m)}
						<label class="flex min-h-9 items-center gap-3 text-sm">
							<input type="checkbox" class="size-4.5 accent-ink" checked={metrics.includes(m)} disabled={!canEdit} onchange={(e) => toggleMetric(m, e.currentTarget.checked)} />
							<span>{tFirst([`eod.metric.${m}`], metricLabels[m] ?? m)}</span>
						</label>
					{/each}
				</fieldset>
			</div>

			<div class="mt-6 border-t border-rule pt-5">
				<label class="flex items-center justify-between gap-4">
					<span>
						<span class="block font-bold">{t('pulse.on')}</span>
						<span class="mt-0.5 block max-w-2xl text-sm text-slate">{t('pulse.hint')}</span>
					</span>
					<input type="checkbox" class="size-5 shrink-0 accent-ink" bind:checked={pulseActive} disabled={!canEdit} />
				</label>
				{#if pulseActive}
					<div class="mt-3 grid grid-cols-2 gap-4 sm:max-w-sm">
						<Field id="pulse-start" label={t('pulse.from')}>
							<select id="pulse-start" class="input" bind:value={pulseStart} disabled={!canEdit}>
								{#each HOURS as h (h)}<option value={h}>{hourLabel(h)}</option>{/each}
							</select>
						</Field>
						<Field id="pulse-end" label={t('pulse.to')}>
							<select id="pulse-end" class="input" bind:value={pulseEnd} disabled={!canEdit}>
								{#each HOURS as h (h)}<option value={h}>{hourLabel(h)}</option>{/each}
							</select>
						</Field>
					</div>
				{/if}
			</div>

			<div class="mt-5 flex flex-wrap gap-2">
				{#if canEdit}<Button loading={savingEmail} onclick={() => save('email')}>{t('eod.save')}</Button>{/if}
				<Button variant="secondary" loading={emailing} onclick={emailNow}>{t('eod.send_now')}</Button>
				<Button variant="ghost" loading={previewing} onclick={togglePreview}>{previewHtml ? t('eod.hide_preview') : t('eod.preview')}</Button>
			</div>
			{#if emailNotice}<div class="mt-4" role="status"><Notice kind={emailNotice.kind}>{emailNotice.text}</Notice></div>{/if}
			{#if previewHtml}
				<iframe title={t('eod.preview')} class="mt-4 h-[36rem] w-full rounded-xl bg-white ring-1 ring-rule" sandbox="" srcdoc={previewHtml}></iframe>
			{/if}

			<h3 class="mt-6 mb-2 text-sm font-bold text-ink-2">{t('eod.log')}</h3>
			{#if !deliveries.length}
				<p class="text-sm text-slate">{t('eod.log_empty')}</p>
			{:else}
				<ul class="flex flex-col divide-y divide-rule rounded-xl ring-1 ring-rule">
					{#each deliveries.slice(0, 10) as d (d.id)}
						<li class="flex flex-col gap-1 p-3 text-sm sm:flex-row sm:items-start sm:gap-3">
							<span class="flex shrink-0 items-center gap-2">
								<span class="rounded-full px-2.5 py-0.5 text-xs font-bold whitespace-nowrap {chip[d.status]}">{t(`eod.status.${d.status}`)}</span>
								<span class="font-bold tabular">{d.report_date}</span>
								<span class="text-slate">{t(`eod.channel.${d.channel}`)} · {d.trigger === 'schedule' ? t('eod.trigger.schedule', { time: d.slot }) : t('eod.trigger.manual')}</span>
							</span>
							<span class="min-w-0 flex-1 text-ink-2 [overflow-wrap:anywhere]">
								{d.to}{d.summary ? ` · ${d.summary}` : ''}
								{#if d.status_note}<span class="block text-slate">{d.status_note}</span>{/if}
							</span>
							{#if d.attempts > 1}<span class="shrink-0 text-xs text-slate">{t('eod.tries', { n: d.attempts })}</span>{/if}
						</li>
					{/each}
				</ul>
			{/if}
		</section>
	</div>
{/if}
