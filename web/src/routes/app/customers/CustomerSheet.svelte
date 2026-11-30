<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { attempts, sendOnce } from '#lib/api/idempotency.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatDateTime, formatNumber, rupees } from '#lib/format.ts';
	import { t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import CustomerFields from './CustomerFields.svelte';
	import MessageComposer from './MessageComposer.svelte';
	import {
		FLAG_STYLE,
		MSG_STATUS_STYLE,
		OLD_DEBT_DAYS,
		SEGMENT_STYLE,
		birthday,
		blankDraft,
		isMasked,
		owedFor,
		phoneText,
		shortDate,
		since,
		toPaise,
		toRupees,
		udhaarOf,
		type Draft
	} from './shared.ts';

	type Detail = components['schemas']['CustomerDetail'];
	type Khata = {
		id: string;
		kind: 'bill' | 'payment' | 'write_off' | 'reversal';
		amount_paise: number;
		method: string;
		note: string;
		bill_number: string;
		created_at: string;
	};
	type Bill = { id: string; bill_number: string; status: string; total_paise: number; paid_at: string | null };
	type Method = components['schemas']['CollectMethodEnum'];
	type Message = components['schemas']['CustomerMessage'];
	type CatalogItem = { id: string; name: string; kind?: string; is_active?: boolean };

	let { open = $bindable(false), id, title, onchanged }: { open?: boolean; id: string | null; title: string; onchanged: () => void } =
		$props();

	let detail = $state<Detail | null>(null);
	let loadError = $state('');
	let mode = $state<'view' | 'edit' | 'collect' | 'limit' | 'writeoff' | 'message' | 'service'>('view');
	let msgChannel = $state<'whatsapp' | 'email'>('whatsapp');
	let refreshing = $state(false);
	let items = $state<CatalogItem[]>([]);
	let linkItem = $state('');
	let linkNote = $state('');
	let draft = $state<Draft>(blankDraft());
	let fields = $state<FieldErrors>({});
	let error = $state('');
	let busy = $state(false);
	let notice = $state('');
	let collect = $state<{ amount: number | null; method: Method; note: string }>({ amount: null, method: 'cash', note: '' });
	const collectKeys = attempts();
	let limitText = $state<number | null>(null);
	let writeOff = $state<{ amount: number | null; reason: string; confirming: boolean }>({ amount: null, reason: '', confirming: false });
	const writeOffKeys = attempts();
	/** Loyalty points and what they are worth (GET /api/loyalty/customers/{id}/); null when not loaded. */
	let loyalty = $state<{ points: number; value_paise: number } | null>(null);
	const WO_REASONS = ['moved', 'settled', 'unrecoverable', 'goodwill'] as const;

	const canManage = $derived(app.can('customers.records.manage'));
	const canContact = $derived(app.can('customers.contact.view'));
	const messages = $derived((detail?.messages ?? []) as unknown as Message[]);
	const others = $derived((detail?.phones ?? []).filter((p) => !p.primary));
	const canCollect = $derived(app.can('payments.entries.record'));
	const canWriteOff = $derived(app.can('customers.khata.writeoff'));
	const u = $derived(detail ? udhaarOf(detail) : null);
	const points = $derived(loyalty?.points ?? detail?.loyalty_points ?? 0);
	const writeOffPaise = $derived(toPaise(writeOff.amount) ?? 0);
	const khata = $derived((detail?.khata ?? []) as unknown as Khata[]);
	const bills = $derived((detail?.recent_bills ?? []) as unknown as Bill[]);
	const owed = $derived(detail?.udhaar_paise ?? 0);
	const heading = $derived(detail ? detail.name || phoneText(detail.phone) : title);
	const METHODS: Method[] = ['cash', 'upi', 'card'];

	async function load(cid: string) {
		loadError = '';
		try {
			const { data, error: err } = await api.GET('/api/customers/{id}/', { params: { path: { id: cid } } });
			if (cid !== id) return; // another customer was opened meanwhile
			if (err || !data) loadError = readError(err).message || t('common.error');
			else detail = data;
		} catch {
			loadError = t('common.error');
		}
	}

	async function loadPoints(cid: string) {
		try {
			const { data, response } = await api.GET('/api/loyalty/customers/{customer_id}/', { params: { path: { customer_id: cid } } });
			if (cid !== id || !response.ok) return;
			const body = data as { points?: number; value_paise?: number } | undefined;
			if (typeof body?.points === 'number') loyalty = { points: body.points, value_paise: body.value_paise ?? 0 };
		} catch {
			// points still show from the customer record, just without the rupee value
		}
	}

	$effect(() => {
		if (!open || !id) return;
		const cid = id;
		untrack(() => {
			detail = null;
			loyalty = null;
			mode = 'view';
			notice = '';
			error = '';
			fields = {};
			load(cid);
			loadPoints(cid);
		});
	});

	function startEdit() {
		if (!detail) return;
		draft = {
			phone: '',
			name: detail.name ?? '',
			email: detail.email ?? '',
			birthday_day: detail.birthday_day ?? null,
			birthday_month: detail.birthday_month ?? null,
			marketing_opt_in: detail.marketing_opt_in ?? null,
			notes: detail.notes ?? '',
			credit_limit: toRupees(detail.credit_limit_paise),
			other_phones: (detail.phones ?? [])
				.filter((p) => !p.primary)
				.map((p) => ({ phone: p.phone, label: (['mobile', 'whatsapp', 'home', 'work', 'other'].includes(p.label) ? p.label : 'mobile') as Draft['other_phones'][number]['label'] }))
		};
		fields = {};
		error = '';
		notice = '';
		mode = 'edit';
	}

	async function saveEdit(event: SubmitEvent) {
		event.preventDefault();
		if (!detail) return;
		if (!draft.birthday_day !== !draft.birthday_month) {
			fields = { birthday_day: t('customers.birthday_both') };
			return;
		}
		busy = true;
		const { error: err } = await api.PATCH('/api/customers/{id}/', {
			params: { path: { id: detail.id } },
			body: {
				name: draft.name.trim(),
				email: draft.email.trim(),
				birthday_day: draft.birthday_day || null,
				birthday_month: draft.birthday_month || null,
				marketing_opt_in: draft.marketing_opt_in,
				notes: draft.notes,
				credit_limit_paise: toPaise(draft.credit_limit),
				// Numbers can only be changed by people who may see them in full.
				...(canContact ? { other_phones: draft.other_phones.filter((p) => p.phone.trim()).map((p) => ({ phone: p.phone.trim(), label: p.label })) } : {})
			}
		});
		busy = false;
		if (err) {
			const parsed = readError({ ...(err as object), existing: undefined });
			fields = parsed.fields;
			error = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		mode = 'view';
		notice = t('common.saved');
		await load(detail.id);
		onchanged();
	}

	function startCollect() {
		collect = { amount: owed / 100, method: 'cash', note: '' };
		fields = {};
		error = '';
		notice = '';
		mode = 'collect';
	}

	async function saveCollect(event: SubmitEvent) {
		event.preventDefault();
		if (!detail) return;
		const amount = toPaise(collect.amount);
		if (!amount || amount <= 0) {
			fields = { amount_paise: t('customers.collect_amount_needed') };
			return;
		}
		busy = true;
		const id = detail.id;
		const body = { amount_paise: amount, method: collect.method, note: collect.note.trim() };
		// The same collection sent again (a double tap, a retry after a dropped connection) is only recorded once.
		const key = collectKeys.keyFor({ id, ...body });
		const res = await sendOnce(key, (headers) => api.POST('/api/customers/{id}/collect/', { params: { path: { id } }, body, headers })).catch(() => null);
		busy = false;
		if (!res) {
			fields = {};
			error = t('customers.collect_offline');
			return;
		}
		if (!res.response.ok) {
			const parsed = readError(res.error);
			fields = parsed.fields;
			error = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		collectKeys.done();
		mode = 'view';
		notice = t('customers.collected', { amount: rupees(Math.min(amount, owed)) });
		await load(detail.id);
		onchanged();
	}

	function startLimit() {
		limitText = toRupees(detail?.credit_limit_paise ?? null);
		fields = {};
		error = '';
		notice = '';
		mode = 'limit';
	}

	async function saveLimit(event: SubmitEvent) {
		event.preventDefault();
		if (!detail) return;
		const limit = toPaise(limitText);
		if (limit !== null && limit < 0) {
			fields = { credit_limit_paise: t('customers.limit_bad') };
			return;
		}
		busy = true;
		const { error: err } = await api.PATCH('/api/customers/{id}/', { params: { path: { id: detail.id } }, body: { credit_limit_paise: limit } });
		busy = false;
		if (err) {
			const parsed = readError(err);
			fields = parsed.fields;
			error = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		mode = 'view';
		notice = limit === null ? t('customers.limit_removed') : t('customers.limit_saved', { amount: rupees(limit) });
		await load(detail.id);
		onchanged();
	}

	function startWriteOff() {
		writeOff = { amount: owed / 100, reason: '', confirming: false };
		fields = {};
		error = '';
		notice = '';
		mode = 'writeoff';
	}

	/** First the amount and the reason, then a plain "are you sure" before anything is sent. */
	function reviewWriteOff(event: SubmitEvent) {
		event.preventDefault();
		const f: Record<string, string> = {};
		if (!writeOffPaise || writeOffPaise <= 0) f.amount_paise = t('customers.writeoff_amount_needed');
		else if (writeOffPaise > owed) f.amount_paise = t('customers.writeoff_too_much', { amount: rupees(owed) });
		if (!writeOff.reason.trim()) f.reason = t('customers.writeoff_reason_needed');
		fields = f;
		if (Object.keys(f).length) return;
		writeOff.confirming = true;
	}

	async function saveWriteOff() {
		if (!detail || busy) return;
		busy = true;
		error = '';
		const cid = detail.id;
		const body = { amount_paise: writeOffPaise, reason: writeOff.reason.trim().slice(0, 200) };
		// A double tap or a retry after a dropped connection writes it off only once.
		const key = writeOffKeys.keyFor({ cid, ...body });
		const res = await sendOnce(key, (headers) => api.POST('/api/customers/{id}/write-off/', { params: { path: { id: cid } }, body, headers })).catch(() => null);
		busy = false;
		if (!res) {
			error = t('customers.writeoff_offline');
			return;
		}
		if (!res.response.ok) {
			const parsed = readError((res as { error?: unknown }).error);
			fields = parsed.fields;
			error = parsed.message || (Object.keys(parsed.fields).length ? '' : res.response.status === 403 ? t('customers.writeoff_not_allowed') : t('common.error'));
			writeOff.confirming = false;
			return;
		}
		writeOffKeys.done();
		mode = 'view';
		notice = t('customers.written_off', { amount: rupees(body.amount_paise) });
		await load(cid);
		onchanged();
	}

	async function makeMain(phone: string) {
		if (!detail) return;
		const cid = detail.id;
		const res = await api.POST('/api/customers/{id}/add-phone/', { params: { path: { id: cid } }, body: { phone, primary: true } }).catch(() => null);
		if (!res || res.error || !res.data) {
			error = readError((res as { error?: unknown } | null)?.error).message || t('common.error');
			return;
		}
		detail = res.data;
		notice = t('customers.number_saved');
		onchanged();
	}

	async function removeNumber(phone: string) {
		if (!detail) return;
		const cid = detail.id;
		const res = await api.POST('/api/customers/{id}/remove-phone/', { params: { path: { id: cid } }, body: { phone } }).catch(() => null);
		if (!res || res.error || !res.data) {
			error = readError((res as { error?: unknown } | null)?.error).message || Object.values(readError((res as { error?: unknown } | null)?.error).fields).join(' ') || t('common.error');
			return;
		}
		detail = res.data;
		notice = t('customers.number_saved');
		onchanged();
	}

	function startMessage(channel: 'whatsapp' | 'email') {
		msgChannel = channel;
		notice = '';
		error = '';
		mode = 'message';
	}

	/** Look again at how far the latest WhatsApp messages got (the server asks the bridge). */
	async function refreshMessages() {
		if (!detail) return;
		refreshing = true;
		const cid = detail.id;
		const res = await api.GET('/api/customers/{id}/messages/', { params: { path: { id: cid } } }).catch(() => null);
		refreshing = false;
		if (res?.data && detail && detail.id === cid) detail = { ...detail, messages: res.data as unknown as Detail['messages'] };
	}

	async function startService() {
		linkItem = '';
		linkNote = '';
		error = '';
		mode = 'service';
		if (items.length) return;
		const res = await api.GET('/api/catalog/items/').catch(() => null);
		const list = ((res?.data ?? []) as unknown as CatalogItem[]).filter((i) => i.is_active !== false);
		// Services and plans first; the rest of the menu after them.
		items = [...list.filter((i) => i.kind === 'service'), ...list.filter((i) => i.kind !== 'service')];
	}

	async function linkService(event: SubmitEvent) {
		event.preventDefault();
		if (!detail || !linkItem) return;
		busy = true;
		const cid = detail.id;
		const res = await api
			.POST('/api/customers/{id}/link-service/', { params: { path: { id: cid } }, body: { item: linkItem, note: linkNote.trim() } })
			.catch(() => null);
		busy = false;
		if (!res || res.error || !res.data) {
			error = readError((res as { error?: unknown } | null)?.error).message || Object.values(readError((res as { error?: unknown } | null)?.error).fields).join(' ') || t('common.error');
			return;
		}
		detail = res.data;
		mode = 'view';
		onchanged();
	}

	async function unlinkService(item: string) {
		if (!detail) return;
		const cid = detail.id;
		const res = await api.POST('/api/customers/{id}/unlink-service/', { params: { path: { id: cid } }, body: { item } }).catch(() => null);
		if (res?.data) detail = res.data;
		onchanged();
	}

	const msgStatus = (m: Message) => (m.channel === 'email' && m.status === 'sent' ? t('msg.status.email_sent') : t(`msg.status.${m.status}`));

	const offersText = (d: Detail) =>
		d.marketing_opt_in === true
			? `${t('common.yes')} · ${tFirst([`customers.consent.${d.consent_source}`], d.consent_source)}`
			: d.marketing_opt_in === false
				? t('common.no')
				: t('customers.offers.not_asked');
</script>

<Sheet bind:open title={heading}>
	{#if loadError}
		<div class="flex flex-col items-start gap-3">
			<Notice kind="danger">{loadError}</Notice>
			<Button variant="secondary" onclick={() => id && load(id)}>{t('common.retry')}</Button>
		</div>
	{:else if !detail}
		<p class="text-slate">{t('common.loading')}</p>
	{:else}
		<div class="flex flex-col gap-5">
			<div class="flex flex-wrap items-center gap-2">
				{#if isMasked(detail.phone)}
					<span class="text-sm text-slate tabular">{detail.phone}</span>
				{:else}
					<a class="text-sm font-semibold text-ink-2 tabular underline decoration-rule-2 underline-offset-4" href="tel:{detail.phone}">{phoneText(detail.phone)}</a>
				{/if}
				<span class="rounded px-2 py-0.5 text-xs font-bold {SEGMENT_STYLE[detail.segment] ?? 'bg-surface'}">{tFirst([`customers.segment.${detail.segment}`], detail.segment)}</span>
				{#each detail.flags as flag (flag)}
					<span class="rounded px-2 py-0.5 text-xs font-bold {FLAG_STYLE[flag] ?? 'bg-surface'}">{tFirst([`customers.flag.${flag}`], flag)}</span>
				{/each}
			</div>

				{#if others.length}
					<ul class="flex flex-col gap-1 rounded-xl bg-wash p-3 text-sm" aria-label={t('customers.phones')}>
						{#each detail.phones as p (p.phone)}
							<li class="flex flex-wrap items-center justify-between gap-2">
								<span class="flex items-center gap-2">
									<span class="font-semibold tabular">{phoneText(p.phone)}</span>
									<span class="rounded px-1.5 py-0.5 text-xs font-bold {p.primary ? 'bg-ink text-paper' : 'bg-paper text-ink-2 ring-1 ring-rule'}"
										>{p.primary ? t('customers.phone_main') : tFirst([`customers.phone_label.${p.label}`], p.label)}</span
									>
								</span>
								{#if canManage && canContact && !p.primary && mode === 'view'}
									<span class="flex gap-1">
										<button type="button" class="rounded-lg px-2 py-0.5 text-xs font-bold text-ink-2 hover:bg-surface" onclick={() => makeMain(p.phone)}>{t('customers.make_main')}</button>
										<button type="button" class="rounded-lg px-2 py-0.5 text-xs font-bold text-ink-2 hover:bg-surface" onclick={() => removeNumber(p.phone)}>{t('customers.remove_number')}</button>
									</span>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}

				<div class="flex flex-col gap-2 text-sm">
					{#if detail.home_location_name || detail.source}
						<p class="text-slate">
							{#if detail.home_location_name}{t('customers.outlet')}: <span class="font-semibold text-ink-2">{detail.home_location_name}</span>{/if}
							{#if detail.home_location_name && detail.source}·{/if}
							{#if detail.source}{t('customers.source')}: <span class="font-semibold text-ink-2">{tFirst([`customers.source.${detail.source}`], detail.source)}</span>{/if}
						</p>
					{/if}
					<div class="flex flex-wrap items-center gap-1.5">
						<span class="text-slate">{t('customers.ready_for')}:</span>
						{#each detail.ready_for as r (r)}
							<span class="rounded-full bg-paper px-2 py-0.5 text-xs font-bold text-ink-2 ring-1 ring-rule-2">{tFirst([`customers.ready.${r}`], r)}</span>
						{/each}
					</div>
				</div>

				{#if notice}<Notice kind="success">{notice}</Notice>{/if}
				{#if error}<Notice kind="danger">{error}</Notice>{/if}

				{#if canContact && mode !== 'edit'}
					<section class="flex flex-col gap-3">
						<div class="flex flex-wrap items-center justify-between gap-2">
							<h3 class="eyebrow">{t('msg.section')}</h3>
							{#if messages.some((m) => m.channel === 'whatsapp' && ['queued', 'sent', 'delivered'].includes(m.status))}
								<button type="button" class="text-sm font-bold text-ink-2 underline underline-offset-4 hover:text-ink disabled:opacity-50" disabled={refreshing} onclick={refreshMessages}>{t('msg.refresh')}</button>
							{/if}
						</div>
						{#if mode === 'message'}
							<MessageComposer
								customerId={detail.id}
								name={heading}
								channel={msgChannel}
								bills={bills}
								onsent={() => detail && load(detail.id)}
								onclose={() => (mode = 'view')}
							/>
						{:else}
							<div class="flex flex-wrap gap-2">
								<Button variant="accent" onclick={() => startMessage('whatsapp')}>{t('msg.send_whatsapp')}</Button>
								<Button variant="secondary" disabled={!detail.email} onclick={() => startMessage('email')}>{t('msg.send_email')}</Button>
							</div>
						{/if}
						{#if !messages.length}
							<p class="text-sm text-slate">{t('msg.history_none')}</p>
						{:else}
							<ul class="divide-y divide-rule">
								{#each messages.slice(0, 10) as m (m.id)}
									<li class="flex flex-col gap-1 py-2 text-sm">
										<div class="flex items-start justify-between gap-3">
											<p class="min-w-0 font-semibold">
												{t(`msg.channel.${m.channel}`)}{m.template_name ? ` · ${m.template_name}` : ''}
												<span class="block text-xs font-normal text-slate tabular">{m.channel === 'whatsapp' ? phoneText(m.to) : m.to} · {formatDateTime(m.created_at)}{m.sent_by_name ? ` · ${t('msg.sent_by', { name: m.sent_by_name })}` : ''}</span>
											</p>
											<span class="shrink-0 rounded px-2 py-0.5 text-xs font-bold {MSG_STATUS_STYLE[m.status] ?? 'bg-surface'}" title={m.status_note}>{msgStatus(m)}</span>
										</div>
										<p class="line-clamp-2 text-ink-2">{m.body}</p>
										{#if m.status === 'held' || m.status === 'failed'}<p class="text-xs font-semibold {m.status === 'failed' ? 'text-danger' : 'text-warning'}">{m.error}</p>{/if}
									</li>
								{/each}
							</ul>
						{/if}
					</section>
				{/if}

			{#if mode === 'edit'}
				<form class="flex flex-col gap-4" onsubmit={saveEdit}>
					<CustomerFields bind:draft {fields} id="edit" withOthers={canContact} />
					<div class="flex justify-end gap-2">
						<Button variant="ghost" onclick={() => (mode = 'view')}>{t('common.cancel')}</Button>
						<Button type="submit" loading={busy}>{t('common.save')}</Button>
					</div>
				</form>
			{:else}
				<dl class="grid grid-cols-2 gap-2">
					<div class="rounded-xl bg-wash p-3">
						<dt class="text-sm text-slate">{t('customers.visits')}</dt>
						<dd class="text-xl font-extrabold">{formatNumber(detail.visits)}</dd>
					</div>
					<div class="rounded-xl bg-wash p-3">
						<dt class="text-sm text-slate">{t('customers.spend')}</dt>
						<dd class="text-xl font-extrabold">{rupees(detail.spend_paise)}</dd>
					</div>
					<div class="rounded-xl bg-wash p-3">
						<dt class="text-sm text-slate">{t('customers.average')}</dt>
						<dd class="text-xl font-extrabold">{detail.visits ? rupees(Math.round(detail.spend_paise / detail.visits / 100) * 100) : '—'}</dd>
					</div>
					<div class="rounded-xl bg-wash p-3">
						<dt class="text-sm text-slate">{t('customers.last_visit')}</dt>
						<dd class="font-extrabold">{since(detail.last_visit_at)}</dd>
						{#if detail.first_visit_at}<dd class="text-xs text-slate">{t('customers.first_visit', { date: shortDate(detail.first_visit_at) })}</dd>{/if}
					</div>
				</dl>

				{#if loyalty || points > 0}
					<a
						href="/app/loyalty"
						class="group flex items-center justify-between gap-3 rounded-xl bg-accent-100 p-4 ring-1 ring-accent-200 transition hover:ring-accent-400"
					>
						<span class="min-w-0">
							<span class="block text-sm font-semibold text-accent-txt">{t('customers.loyalty')}</span>
							<span class="block text-xl font-extrabold tabular">{t('customers.points', { points: formatNumber(points) })}</span>
							{#if loyalty && loyalty.value_paise > 0}
								<span class="block text-sm text-ink-2">{t('customers.points_value', { amount: rupees(loyalty.value_paise) })}</span>
							{:else if points === 0}
								<span class="block text-sm text-ink-2">{t('customers.points_none')}</span>
							{/if}
						</span>
						<span class="flex shrink-0 items-center gap-1 text-sm font-bold text-accent-txt">
							{t('customers.points_open')}
							<svg viewBox="0 0 20 20" class="size-4 transition group-hover:translate-x-0.5" fill="currentColor" aria-hidden="true"
								><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
							>
						</span>
					</a>
				{/if}

				<section class="rounded-xl p-4 {u?.over_limit ? 'bg-danger-100' : owed > 0 ? 'bg-warning-100' : 'bg-wash'}">
					<div class="flex items-baseline justify-between gap-3">
						<h3 class="flex flex-wrap items-center gap-2 font-extrabold">
							{t('customers.udhaar')}
							{#if u?.over_limit}
								<span class="inline-flex items-center gap-1 rounded bg-danger px-1.5 py-0.5 text-xs font-bold text-paper">
									<svg viewBox="0 0 20 20" class="size-3" fill="currentColor" aria-hidden="true"
										><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
									>
									{t('customers.over_limit')}
								</span>
							{/if}
						</h3>
						<span class="text-xl font-extrabold tabular {u?.over_limit ? 'text-danger' : owed > 0 ? 'text-warning' : 'text-slate'}">{rupees(owed)}</span>
					</div>
					<p class="text-sm {owed > 0 ? 'text-warning' : 'text-slate'}">
						{#if owed > 0 && u}
							{t('customers.owes')} ·
							<span class={u.days_owed > OLD_DEBT_DAYS ? 'font-extrabold' : ''}>{owedFor(u.days_owed)}</span>{#if u.owed_since && u.days_owed > 0}<span class="text-ink-2">{' '}({t('customers.since_date', { date: shortDate(u.owed_since) })})</span>{/if}
						{:else}
							{t('customers.nothing_owed')}
						{/if}
					</p>
					{#if u && u.days_owed > OLD_DEBT_DAYS && owed > 0}
						<p class="mt-1 text-xs font-semibold text-warning">{t('customers.old_debt', { n: OLD_DEBT_DAYS })}</p>
					{/if}

					{#if mode === 'limit'}
						<form class="mt-4 flex flex-col gap-3 rounded-xl bg-paper p-4" onsubmit={saveLimit}>
							<Field id="limit-amount" label={t('customers.credit_limit')} hint={t('customers.credit_limit_hint')} error={fields.credit_limit_paise}>
								<div class="relative">
									<span class="pointer-events-none absolute inset-y-0 left-3 grid place-items-center text-slate">₹</span>
									<input id="limit-amount" type="number" min="0" step="1" inputmode="decimal" class="input pl-7 tabular" bind:value={limitText} aria-invalid={!!fields.credit_limit_paise} />
								</div>
							</Field>
							<div class="flex justify-end gap-2">
								<Button variant="ghost" onclick={() => (mode = 'view')}>{t('common.cancel')}</Button>
								<Button type="submit" loading={busy}>{t('common.save')}</Button>
							</div>
						</form>
					{:else if u}
						<div class="mt-3 rounded-lg bg-paper/70 p-3">
							{#if u.credit_limit_paise !== null}
								{@const used = u.credit_limit_paise > 0 ? Math.min(100, (Math.max(owed, 0) / u.credit_limit_paise) * 100) : 100}
								<div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-sm">
									<span class="font-semibold">{t('customers.limit_is', { amount: rupees(u.credit_limit_paise) })}</span>
									<span class="font-bold tabular {u.over_limit ? 'text-danger' : 'text-success'}">
										{u.over_limit ? t('customers.over_by', { amount: rupees(owed - u.credit_limit_paise) }) : t('customers.credit_left', { amount: rupees(u.credit_left_paise ?? 0) })}
									</span>
								</div>
								<div class="mt-2 h-2 overflow-hidden rounded-full bg-rule" aria-hidden="true">
									<div class="h-full rounded-full {u.over_limit ? 'bg-danger' : used >= 80 ? 'bg-warning' : 'bg-success'}" style="width: {used}%"></div>
								</div>
							{:else}
								<p class="text-sm text-slate">{t('customers.no_limit')}</p>
							{/if}
							{#if canManage && mode === 'view'}
								<button type="button" class="mt-2 text-sm font-bold text-ink-2 underline underline-offset-4 hover:text-ink" onclick={startLimit}>
									{u.credit_limit_paise !== null ? t('customers.limit_change') : t('customers.limit_set')}
								</button>
							{/if}
						</div>
					{/if}

					{#if mode === 'collect'}
						<form class="mt-4 flex flex-col gap-3 rounded-xl bg-paper p-4" onsubmit={saveCollect}>
							<Field id="collect-amount" label={t('customers.collect_amount')} hint={t('customers.collect_hint', { amount: rupees(owed) })} error={fields.amount_paise}>
								<div class="relative">
									<span class="pointer-events-none absolute inset-y-0 left-3 grid place-items-center text-slate">₹</span>
									<input id="collect-amount" type="number" min="0.01" step="0.01" inputmode="decimal" class="input pl-7 tabular" bind:value={collect.amount} required aria-invalid={!!fields.amount_paise} />
								</div>
							</Field>
							<fieldset>
								<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('customers.collect_method')}</legend>
								<div class="flex flex-wrap gap-1.5">
									{#each METHODS as m (m)}
										<label class="cursor-pointer rounded-full px-3.5 py-1.5 text-sm font-bold ring-1 has-[:focus-visible]:shadow-[0_0_0_4px_rgb(227_46_18/0.12)] {collect.method === m ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}">
											<input type="radio" class="sr-only" name="collect-method" value={m} bind:group={collect.method} />
											{t(`pay.${m}`)}
										</label>
									{/each}
								</div>
								{#if fields.method}<p class="mt-1 text-sm text-danger" role="alert">{fields.method}</p>{/if}
							</fieldset>
							<Field id="collect-note" label={t('customers.collect_note')} optional={t('common.optional')} error={fields.note}>
								<input id="collect-note" class="input" bind:value={collect.note} />
							</Field>
							<div class="flex justify-end gap-2">
								<Button variant="ghost" onclick={() => (mode = 'view')}>{t('common.cancel')}</Button>
								<Button type="submit" loading={busy}>{t('customers.collect_save')}</Button>
							</div>
						</form>
					{:else if mode === 'writeoff' && !writeOff.confirming}
						<form class="mt-4 flex flex-col gap-3 rounded-xl bg-paper p-4" onsubmit={reviewWriteOff} novalidate>
							<div>
								<p class="font-extrabold">{t('customers.writeoff_title')}</p>
								<p class="text-sm text-slate">{t('customers.writeoff_intro')}</p>
							</div>
							<Field id="wo-amount" label={t('customers.writeoff_amount')} hint={t('customers.writeoff_hint', { amount: rupees(owed) })} error={fields.amount_paise}>
								<div class="relative">
									<span class="pointer-events-none absolute inset-y-0 left-3 grid place-items-center text-slate">₹</span>
									<input id="wo-amount" type="number" min="0.01" step="0.01" inputmode="decimal" class="input pl-7 tabular" bind:value={writeOff.amount} aria-invalid={!!fields.amount_paise} />
								</div>
							</Field>
							<fieldset>
								<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('customers.writeoff_reason')}</legend>
								<div class="mb-2 flex flex-wrap gap-1.5">
									{#each WO_REASONS as r (r)}
										{@const text = t(`customers.wo_reason.${r}`)}
										<button
											type="button"
											aria-pressed={writeOff.reason === text}
											onclick={() => (writeOff.reason = text)}
											class="rounded-full px-3 py-1.5 text-sm font-bold ring-1 {writeOff.reason === text ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2 hover:bg-surface'}"
										>{text}</button>
									{/each}
								</div>
								<input
									id="wo-reason"
									class="input"
									maxlength="200"
									placeholder={t('customers.writeoff_reason_eg')}
									aria-label={t('customers.writeoff_reason')}
									bind:value={writeOff.reason}
									aria-invalid={!!fields.reason}
								/>
								{#if fields.reason}<p class="mt-1 text-sm text-danger" role="alert">{fields.reason}</p>{/if}
							</fieldset>
							<div class="flex flex-wrap justify-end gap-2">
								<Button variant="ghost" onclick={() => (mode = 'view')}>{t('common.cancel')}</Button>
								<Button type="submit" variant="danger">{t('customers.writeoff_review')}</Button>
							</div>
						</form>
					{:else if mode === 'writeoff'}
						<div class="mt-4 flex flex-col gap-3 rounded-xl bg-paper p-4 ring-2 ring-danger" role="alertdialog" aria-labelledby="wo-ask" aria-describedby="wo-ask-body">
							<p id="wo-ask" class="font-extrabold">{t('customers.writeoff_confirm', { amount: rupees(writeOffPaise), name: heading })}</p>
							<p id="wo-ask-body" class="text-sm text-ink-2">{t('customers.writeoff_confirm_body')}</p>
							<p class="rounded-lg bg-wash px-3 py-2 text-sm"><span class="text-slate">{t('customers.writeoff_reason')}:</span> <span class="font-semibold">{writeOff.reason.trim()}</span></p>
							{#if writeOffPaise < owed}
								<p class="text-sm text-slate">{t('customers.writeoff_left', { amount: rupees(owed - writeOffPaise) })}</p>
							{/if}
							<div class="flex flex-wrap justify-end gap-2">
								<Button variant="ghost" disabled={busy} onclick={() => (writeOff.confirming = false)}>{t('customers.writeoff_back')}</Button>
								<Button variant="danger" loading={busy} onclick={saveWriteOff}>{t('customers.writeoff_yes', { amount: rupees(writeOffPaise) })}</Button>
							</div>
						</div>
					{:else if owed > 0 && (canCollect || canWriteOff)}
						<div class="mt-3 flex flex-wrap gap-2">
							{#if canCollect}<Button onclick={startCollect}>{t('customers.collect')}</Button>{/if}
							{#if canWriteOff}<Button variant="ghost" onclick={startWriteOff}>{t('customers.writeoff')}</Button>{/if}
						</div>
					{/if}
				</section>

				{#if khata.length}
					<section>
						<h3 class="eyebrow mb-1">{t('customers.khata')}</h3>
						<p class="mb-1 text-xs text-slate">{t('customers.khata_hint')}</p>
						<ul class="divide-y divide-rule">
							{#each khata as e (e.id)}
								<li class="flex items-start justify-between gap-3 py-2 text-sm">
									<div class="min-w-0">
										<p class="font-semibold">
											{tFirst([`customers.khata.${e.kind}`], e.kind)}{e.bill_number ? ` · ${e.bill_number}` : ''}{e.method ? ` · ${tFirst([`pay.${e.method}`], e.method)}` : ''}
										</p>
										<p class="text-slate">{formatDateTime(e.created_at)}{e.note && !(e.bill_number && e.note.includes(e.bill_number)) ? ` · ${e.note}` : ''}</p>
									</div>
									<span class="shrink-0 font-bold tabular {e.amount_paise > 0 ? 'text-warning' : 'text-success'}">{e.amount_paise > 0 ? '+' : '−'}{rupees(Math.abs(e.amount_paise))}</span>
								</li>
							{/each}
						</ul>
					</section>
				{/if}

				<section>
					<h3 class="eyebrow mb-1">{t('customers.recent_bills')}</h3>
					{#if !bills.length}
						<p class="text-sm text-slate">{t('customers.no_bills')}</p>
					{:else}
						<ul class="divide-y divide-rule">
							{#each bills as b (b.id)}
								<li class="flex items-start justify-between gap-3 py-2 text-sm">
									<div class="min-w-0">
										<p class="font-semibold tabular">{b.bill_number || '—'}</p>
										<p class="text-slate">{shortDate(b.paid_at)}</p>
									</div>
									<div class="shrink-0 text-right">
										<p class="font-bold tabular {b.status === 'void' ? 'text-slate line-through' : ''}">{rupees(b.total_paise)}</p>
										{#if b.status === 'void'}<p class="text-xs font-bold text-danger">{t('customers.bill_cancelled')}</p>{/if}
									</div>
								</li>
							{/each}
						</ul>
					{/if}
				</section>

				<section class="flex flex-col gap-2">
					<h3 class="eyebrow">{t('customers.services')}</h3>
					<p class="text-xs text-slate">{t('customers.services_hint')}</p>
					{#if !detail.services.length}
						<p class="text-sm text-slate">{t('customers.services_none')}</p>
					{:else}
						<ul class="divide-y divide-rule">
							{#each detail.services as sv (sv.id)}
								<li class="flex items-start justify-between gap-3 py-2 text-sm">
									<div class="min-w-0">
										<p class="font-semibold">{sv.name}</p>
										<p class="text-xs text-slate">
											{tFirst([`customers.service_source.${sv.source}`], sv.source)}{sv.times ? ` · ${t('customers.service_bills', { count: formatNumber(sv.times) })}` : ''}{sv.note ? ` · ${sv.note}` : ''}
										</p>
									</div>
									{#if canManage}<button type="button" class="shrink-0 rounded-lg px-2 py-0.5 text-xs font-bold text-ink-2 hover:bg-surface" onclick={() => unlinkService(sv.item)}>{t('customers.service_unlink')}</button>{/if}
								</li>
							{/each}
						</ul>
					{/if}
					{#if mode === 'service'}
						<form class="flex flex-col gap-3 rounded-xl bg-wash p-4" onsubmit={linkService}>
							{#if !items.length}
								<p class="text-sm text-slate">{t('customers.service_none_on_menu')}</p>
							{:else}
								<Field id="svc-item" label={t('customers.service_pick')}>
									<select id="svc-item" class="input" bind:value={linkItem} required>
										<option value="">{t('customers.service_pick')}</option>
										{#each items as it (it.id)}<option value={it.id}>{it.name}</option>{/each}
									</select>
								</Field>
								<Field id="svc-note" label={t('customers.service_note')} optional={t('common.optional')}>
									<input id="svc-note" class="input" maxlength="200" bind:value={linkNote} />
								</Field>
							{/if}
							<div class="flex justify-end gap-2">
								<Button variant="ghost" onclick={() => (mode = 'view')}>{t('common.cancel')}</Button>
								<Button type="submit" loading={busy} disabled={!linkItem}>{t('customers.service_link')}</Button>
							</div>
						</form>
					{:else if canManage}
						<Button class="self-start" variant="secondary" onclick={startService}>{t('customers.service_link')}</Button>
					{/if}
				</section>

				<section>
					<h3 class="eyebrow mb-1">{t('customers.details')}</h3>
					<dl class="divide-y divide-rule text-sm">
						<div class="flex justify-between gap-3 py-2">
							<dt class="shrink-0 text-slate">{t('ebill.email_field')}</dt>
							<dd class="min-w-0 text-right font-semibold [overflow-wrap:anywhere]">
								{#if detail.email}<a class="underline decoration-rule-2 underline-offset-4" href="mailto:{detail.email}">{detail.email}</a>{:else}—{/if}
							</dd>
						</div>
						<div class="flex justify-between gap-3 py-2">
							<dt class="text-slate">{t('customers.birthday')}</dt>
							<dd class="text-right font-semibold">{birthday(detail.birthday_day, detail.birthday_month) || '—'}</dd>
						</div>
						<div class="flex justify-between gap-3 py-2">
							<dt class="text-slate">{t('customers.offers')}</dt>
							<dd class="text-right font-semibold">{offersText(detail)}</dd>
						</div>
						<div class="flex flex-col gap-0.5 py-2">
							<dt class="text-slate">{t('customers.notes')}</dt>
							<dd class="whitespace-pre-line">{detail.notes || '—'}</dd>
						</div>
					</dl>
					{#if canManage}
						<Button class="mt-2" variant="secondary" onclick={startEdit}>{t('customers.edit')}</Button>
					{/if}
				</section>
			{/if}
		</div>
	{/if}
</Sheet>
