<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { attempts, sendOnce } from '#lib/api/idempotency.ts';
	import type { components } from '#lib/api/schema.ts';
	import { rupees } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { MSG_STATUS_STYLE, phoneText } from './shared.ts';

	// One WhatsApp or email message to one customer: a template or their own words, which number, a bill to attach,
	// then the exact message and recipient from the server (the same preview Vidhura uses), and only then Send.
	type Preview = components['schemas']['MessagePreview'];
	type Result = components['schemas']['SendResult'];
	type Template = components['schemas']['MessageTemplate'];
	type Bill = { id: string; bill_number: string; status: string; total_paise: number; paid_at: string | null };

	let {
		customerId,
		name,
		channel,
		bills,
		onsent,
		onclose
	}: { customerId: string; name: string; channel: 'whatsapp' | 'email'; bills: Bill[]; onsent: () => void; onclose: () => void } = $props();

	let templates = $state<Template[]>([]);
	let templateId = $state('');
	let own = $state(false);
	let words = $state('');
	let subject = $state('');
	let offer = $state(false);
	let to = $state('');
	let attach = $state('');
	let preview = $state<Preview | null>(null);
	let previewError = $state('');
	let loading = $state(false);
	let busy = $state(false);
	let result = $state<Result | null>(null);
	let sendError = $state('');
	let saveName = $state('');
	let saving = $state(false);
	let savedNote = $state('');
	let seq = 0;
	const keys = attempts();

	const usable = $derived(templates.filter((tp) => tp.channel === 'both' || tp.channel === channel));
	const chosen = $derived(usable.find((tp) => tp.id === templateId) ?? null);
	const paidBills = $derived(bills.filter((b) => b.status === 'paid'));

	$effect(() => {
		api.GET('/api/message-templates/')
			.then(({ data }) => {
				if (!data) return;
				templates = data;
				const first = data.find((tp) => tp.key === 'payment_reminder' && (tp.channel === 'both' || tp.channel === channel)) ?? data[0];
				if (first && !templateId && !own) pick(first.id);
			})
			.catch(() => {});
	});

	function pick(id: string) {
		result = null;
		if (id === '__own__') {
			own = true;
			templateId = '';
			return;
		}
		own = false;
		templateId = id;
		const tp = templates.find((x) => x.id === id);
		attach = tp?.attach_bill && paidBills.length ? 'last' : '';
	}

	function changeWords() {
		words = chosen?.body ?? words;
		subject = chosen?.subject ?? subject;
		offer = chosen?.purpose === 'promotional';
		own = true;
		templateId = '';
	}

	/** What the server needs to put the message together: the preview and the send use the very same inputs. */
	const inputs = $derived({
		channel,
		to: to || undefined,
		template: own ? undefined : templateId || undefined,
		text: own ? words : undefined,
		subject: own && channel === 'email' ? subject : undefined,
		bill: attach || 'none',
		purpose: own && offer ? ('promotional' as const) : undefined
	});

	async function loadPreview(query: typeof inputs) {
		const mine = ++seq;
		loading = true;
		try {
			const { data, error } = await api.GET('/api/customers/{id}/message-preview/', { params: { path: { id: customerId }, query } });
			if (mine !== seq) return;
			preview = data ?? null;
			previewError = error ? readError(error).message || Object.values(readError(error).fields).join(' ') || t('common.error') : '';
		} catch {
			if (mine === seq) previewError = t('common.error');
		}
		if (mine === seq) loading = false;
	}

	$effect(() => {
		const query = inputs;
		if (!own && !query.template) return;
		const timer = setTimeout(() => loadPreview(query), own ? 400 : 0);
		return () => clearTimeout(timer);
	});

	// Held back only by the WhatsApp allow-list: the owner may send it anyway, after a one-line yes.
	let confirmAnyway = $state(false);

	async function send(anyway = false) {
		if (!preview?.can_send || busy) return;
		busy = true;
		sendError = '';
		confirmAnyway = false;
		const body = { ...inputs, to: preview.to, fingerprint: preview.fingerprint, ...(anyway ? { allow_unlisted: true } : {}) };
		const key = keys.keyFor({ customerId, ...body });
		const res = await sendOnce(key, (headers) =>
			api.POST('/api/customers/{id}/send-message/', { params: { path: { id: customerId } }, body, headers })
		).catch(() => null);
		busy = false;
		if (!res) {
			sendError = t('msg.send_offline');
			return;
		}
		if (!res.response.ok || !res.data) {
			const parsed = readError(res.error);
			sendError = parsed.message || Object.values(parsed.fields).join(' ') || t('common.error');
			return;
		}
		keys.done();
		result = res.data;
		onsent();
	}

	async function saveTemplate() {
		if (!saveName.trim() || !words.trim()) return;
		saving = true;
		const res = await api
			.POST('/api/message-templates/', {
				body: { name: saveName.trim(), channel, body: words, subject, purpose: offer ? 'promotional' : 'transactional', attach_bill: false }
			})
			.catch(() => null);
		saving = false;
		if (!res || res.error || !res.data) {
			savedNote = readError((res as { error?: unknown } | null)?.error).message || Object.values(readError((res as { error?: unknown } | null)?.error).fields).join(' ') || t('common.error');
			return;
		}
		templates = [...templates, res.data];
		savedNote = t('msg.template_saved');
		saveName = '';
	}

	const recipient = (value: string) => (channel === 'whatsapp' ? phoneText(value) : value);
	const resultText = (r: Result) => {
		const target = recipient(r.to);
		if (r.status === 'held' && r.can_override && r.status_note) return r.status_note;
		if (r.status === 'held' || r.status === 'failed') return t(`msg.result.${r.status}`, { error: r.error });
		if (r.channel === 'email' && r.status === 'sent') return t('msg.result.email_sent', { to: target });
		return t(`msg.result.${r.status}`, { to: target });
	};
</script>

<section class="flex flex-col gap-4 rounded-xl bg-wash p-4 ring-1 ring-rule" aria-label={t(`msg.title.${channel}`, { name })}>
	<div class="flex items-center justify-between gap-3">
		<h3 class="font-extrabold">{t(`msg.title.${channel}`, { name })}</h3>
		<button type="button" class="rounded-lg px-2 py-1 text-sm font-bold text-ink-2 hover:bg-surface" onclick={onclose}>{t('common.cancel')}</button>
	</div>

	{#if result}
		<div class="flex flex-col gap-3">
			<p class="flex flex-wrap items-center gap-2">
				<span class="rounded px-2 py-0.5 text-xs font-bold {MSG_STATUS_STYLE[result.status] ?? 'bg-surface'}"
					>{result.channel === 'email' && result.status === 'sent' ? t('msg.status.email_sent') : t(`msg.status.${result.status}`)}</span
				>
				<span class="text-sm tabular text-ink-2">{recipient(result.to)}</span>
			</p>
			<Notice kind={result.sent ? 'success' : result.status === 'held' ? 'warning' : 'danger'}>{resultText(result)}</Notice>
			{#if result.can_override && !result.sent}
				{#if confirmAnyway}
					<div class="flex flex-col gap-2 rounded-lg bg-paper p-3 ring-1 ring-rule" role="group">
						<p class="text-sm font-semibold">{t('msg.override_confirm', { to: recipient(result.to) })}</p>
						<div class="flex flex-wrap gap-2">
							<Button onclick={() => send(true)} disabled={busy}>{t('msg.override_yes')}</Button>
							<Button variant="secondary" onclick={() => (confirmAnyway = false)}>{t('common.cancel')}</Button>
						</div>
					</div>
				{:else}
					<Button variant="secondary" onclick={() => (confirmAnyway = true)}>{t('msg.send_anyway')}</Button>
				{/if}
				{#if sendError}<p class="text-sm font-semibold text-danger" role="alert">{sendError}</p>{/if}
			{/if}
			<div class="flex justify-end gap-2">
				<Button variant="secondary" onclick={() => (result = null)}>{t('common.back')}</Button>
				<Button onclick={onclose}>{t('msg.done')}</Button>
			</div>
		</div>
	{:else}
		<Field id="msg-template" label={t('msg.template')}>
			<select id="msg-template" class="input" value={own ? '__own__' : templateId} onchange={(e) => pick((e.currentTarget as HTMLSelectElement).value)}>
				{#each usable as tp (tp.id)}<option value={tp.id}>{tp.name}</option>{/each}
				<option value="__own__">{t('msg.own_words')}</option>
			</select>
		</Field>

		{#if own}
			{#if channel === 'email'}
				<Field id="msg-subject" label={t('msg.subject')}>
					<input id="msg-subject" class="input" maxlength="200" bind:value={subject} />
				</Field>
			{/if}
			<Field id="msg-words" label={t('msg.message')} hint={t('msg.message_hint')}>
				<textarea id="msg-words" class="input" rows="4" maxlength="4000" bind:value={words}></textarea>
			</Field>
			<label class="flex items-center gap-2 text-sm font-semibold text-ink-2">
				<input type="checkbox" class="size-4 accent-[var(--color-accent)]" bind:checked={offer} />
				{t('msg.offer')}
			</label>
		{:else if chosen}
			<button type="button" class="self-start text-sm font-bold text-ink-2 underline underline-offset-4 hover:text-ink" onclick={changeWords}>{t('msg.change_words')}</button>
		{/if}

		{#if preview && preview.choices.length > 1 && channel === 'whatsapp'}
			<fieldset>
				<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('msg.to')}</legend>
				{#if preview.needs_choice}<p class="mb-1.5 text-sm text-slate">{t('msg.choose_number')}</p>{/if}
				<div class="flex flex-col gap-1.5">
					{#each preview.choices as c (c.to)}
						<label class="flex cursor-pointer items-center justify-between gap-3 rounded-xl bg-paper px-3 py-2 ring-1 {preview.to === c.to ? 'ring-2 ring-ink' : 'ring-rule-2'}">
							<span class="flex items-center gap-2">
								<input type="radio" class="accent-[var(--color-accent)]" name="msg-to" value={c.to} checked={preview.to === c.to} onchange={() => (to = c.to)} />
								<span class="font-semibold tabular">{phoneText(c.to)}</span>
								<span class="text-xs text-slate">{tFirst([`customers.phone_label.${c.label}`], c.label)}</span>
							</span>
							{#if !c.allowed}<span class="text-xs font-bold text-warning">{t('msg.held_number')}</span>{/if}
						</label>
					{/each}
				</div>
			</fieldset>
		{/if}

		<Field id="msg-attach" label={t('msg.attach')}>
			<select id="msg-attach" class="input" bind:value={attach}>
				<option value="">{t('msg.attach_none')}</option>
				{#if paidBills.length}<option value="last">{t('msg.attach_last')}</option>{/if}
				{#each paidBills.slice(0, 8) as b (b.id)}<option value={b.id}>{t('msg.attach_bill', { number: b.bill_number })} · {rupees(b.total_paise)}</option>{/each}
			</select>
		</Field>

		<div class="rounded-xl bg-paper p-4 ring-1 ring-rule" aria-live="polite" aria-busy={loading}>
			<p class="eyebrow mb-1">{t('msg.preview')}</p>
			<p class="mb-3 text-xs text-slate">{t('msg.preview_note')}</p>
			{#if previewError}
				<Notice kind="danger">{previewError}</Notice>
			{:else if !preview}
				<p class="text-sm text-slate">{t('msg.previewing')}</p>
			{:else}
				<dl class="mb-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm {loading ? 'opacity-60' : ''}">
					<dt class="text-slate">{t('msg.to')}</dt>
					<dd class="font-semibold tabular [overflow-wrap:anywhere]">{preview.to ? recipient(preview.to) : '—'}</dd>
					{#if preview.subject}
						<dt class="text-slate">{t('msg.subject')}</dt>
						<dd class="font-semibold">{preview.subject}</dd>
					{/if}
					{#each preview.attachments as a (a.order)}
						<dt class="text-slate">{t('msg.attach')}</dt>
						<dd class="font-semibold">{a.label} (PDF)</dd>
					{/each}
				</dl>
				<p class="rounded-lg bg-wash p-3 text-sm whitespace-pre-line {loading ? 'opacity-60' : ''}">{preview.text || '—'}</p>
				<p class="mt-2 text-xs text-slate">{t('msg.via', { via: preview.sends_via })}</p>
				{#each preview.warnings as w (w)}<div class="mt-2"><Notice kind="warning">{w}</Notice></div>{/each}
				{#if preview.blocked}<div class="mt-2"><Notice kind="danger">{preview.blocked}</Notice></div>{/if}
			{/if}
		</div>

		{#if sendError}<Notice kind="danger">{sendError}</Notice>{/if}

		{#if own && words.trim()}
			<div class="flex flex-wrap items-end gap-2">
				<div class="min-w-0 flex-1">
					<Field id="msg-save-name" label={t('msg.save_template')} optional={t('common.optional')}>
						<input id="msg-save-name" class="input" maxlength="80" placeholder={t('msg.template_name')} bind:value={saveName} />
					</Field>
				</div>
				<Button variant="secondary" loading={saving} disabled={!saveName.trim()} onclick={saveTemplate}>{t('common.save')}</Button>
			</div>
			{#if savedNote}<p class="text-sm text-slate" role="status">{savedNote}</p>{/if}
		{/if}

		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={onclose}>{t('common.cancel')}</Button>
			<Button variant="accent" loading={busy} disabled={!preview?.can_send || loading} onclick={() => send()}>
				{preview && !preview.can_send ? t('msg.cant_send') : t('msg.send')}
			</Button>
		</div>
	{/if}
</section>
