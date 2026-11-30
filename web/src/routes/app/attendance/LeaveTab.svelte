<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { formatNumber } from '#lib/format.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { dayLabel, daysBetween, daysText, isoDate, today } from './attendance.ts';

	type Balance = components['schemas']['LeaveBalanceOut'];
	type Leave = components['schemas']['LeaveRequest'];
	type Status = Leave['status'];
	type Note = { kind: 'success' | 'danger'; text: string };

	let balances = $state<Balance[]>([]);
	let mine = $state<Leave[]>([]);
	let waiting = $state<Leave[]>([]);
	let loading = $state(true);
	let error = $state('');
	let note = $state<Note | null>(null);
	let acting = $state<string | null>(null);
	let confirmCancel = $state<string | null>(null);

	let formOpen = $state(false);
	let form = $state({ leave_type: '', start_date: today(), end_date: today(), half_day: false, reason: '' });
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let saving = $state(false);

	const canRequest = $derived(app.can('people.leave.request'));
	const canApprove = $derived(app.can('people.leave.approve'));
	const myId = $derived(app.session?.membership.id ?? '');

	const badge: Record<Status, string> = {
		requested: 'bg-warning-100 text-warning',
		approved: 'bg-success-100 text-success',
		rejected: 'bg-danger-100 text-danger',
		cancelled: 'bg-surface text-slate'
	};

	const sameDay = $derived(!!form.start_date && form.start_date === form.end_date);
	const askedDays = $derived(
		form.start_date && form.end_date && form.end_date >= form.start_date
			? form.half_day && sameDay
				? 0.5
				: daysBetween(form.start_date, form.end_date) + 1
			: 0
	);
	const chosen = $derived(balances.find((b) => b.leave_type === form.leave_type));
	const overBalance = $derived(!!chosen && chosen.days_per_year > 0 && askedDays > chosen.left);

	function range(r: Leave): string {
		const opts: Intl.DateTimeFormatOptions = { weekday: 'short', day: 'numeric', month: 'short' };
		return r.start_date === r.end_date ? dayLabel(r.start_date, opts) : `${dayLabel(r.start_date, opts)} – ${dayLabel(r.end_date, opts)}`;
	}
	const canCancel = (r: Leave) => r.status === 'requested' || (r.status === 'approved' && r.end_date >= today());

	async function load() {
		const jobs: Promise<unknown>[] = [];
		let failed = '';
		if (canRequest) {
			jobs.push(
				api.GET('/api/people/leave-types/balances/').then(({ data, error: err }) => {
					if (err || !data) failed ||= readError(err).message || t('common.error');
					else balances = data;
				}),
				api.GET('/api/people/leave/', { params: { query: { mine: true } } }).then(({ data, error: err }) => {
					if (err || !data) failed ||= readError(err).message || t('common.error');
					else mine = data;
				})
			);
		}
		if (canApprove) {
			jobs.push(
				api.GET('/api/people/leave/', { params: { query: { status: 'requested' } } }).then(({ data, error: err }) => {
					if (err || !data) failed ||= readError(err).message || t('common.error');
					else waiting = data;
				})
			);
		}
		await Promise.all(jobs);
		error = failed;
		loading = false;
	}

	function openForm() {
		form = {
			leave_type: form.leave_type && balances.some((b) => b.leave_type === form.leave_type) ? form.leave_type : (balances[0]?.leave_type ?? ''),
			start_date: today(),
			end_date: today(),
			half_day: false,
			reason: ''
		};
		fields = {};
		formError = '';
		formOpen = true;
	}

	function setStart(value: string) {
		form.start_date = value;
		if (!form.end_date || form.end_date < value) form.end_date = value;
	}

	async function ask(event: SubmitEvent) {
		event.preventDefault();
		fields = {};
		formError = '';
		if (form.end_date < form.start_date) {
			fields = { end_date: t('att.leave.end_before') };
			return;
		}
		saving = true;
		const { error: err } = await api.POST('/api/people/leave/', {
			body: { ...form, half_day: form.half_day && sameDay, reason: form.reason.trim() }
		});
		saving = false;
		if (err) {
			const parsed = readError(err);
			fields = parsed.fields;
			formError = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		formOpen = false;
		note = { kind: 'success', text: t('att.leave.sent') };
		await load();
	}

	async function decide(r: Leave, approve: boolean) {
		note = null;
		acting = r.id;
		const opts = { params: { path: { id: r.id } } };
		const { error: err, response } = approve
			? await api.POST('/api/people/leave/{id}/approve/', opts)
			: await api.POST('/api/people/leave/{id}/reject/', opts);
		const forbidden = response.status === 403; // "someone else has to approve your own leave"
		acting = null;
		if (err) {
			note = { kind: 'danger', text: forbidden ? t('att.leave.own_error') : readError(err).message || t('common.error') };
		} else {
			note = { kind: 'success', text: t(approve ? 'att.leave.approved_note' : 'att.leave.rejected_note', { name: r.name }) };
		}
		await load();
	}

	async function cancel(r: Leave) {
		if (confirmCancel !== r.id) {
			confirmCancel = r.id;
			return;
		}
		note = null;
		acting = r.id;
		const { error: err } = await api.POST('/api/people/leave/{id}/cancel/', { params: { path: { id: r.id } } });
		acting = null;
		confirmCancel = null;
		note = err ? { kind: 'danger', text: readError(err).message || t('common.error') } : { kind: 'success', text: t('att.leave.cancelled_note') };
		await load();
	}

	onMount(load);
</script>

{#snippet when(r: Leave)}
	<span class="tabular">{range(r)}</span>
	<span class="text-slate"> · {daysText(r.days)}</span>
{/snippet}

{#if canRequest}
	<div class="mb-4 flex justify-end">
		<Button onclick={openForm} disabled={loading || !balances.length}>{t('att.leave.ask')}</Button>
	</div>
{/if}

{#if note}<div class="mb-4"><Notice kind={note.kind}>{note.text}</Notice></div>{/if}

{#if loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else}
	{#if error}
		<div class="mb-4"><Notice kind="danger">{error}</Notice></div>
	{/if}

	<div class="flex flex-col gap-8">
		{#if canApprove}
			<section aria-labelledby="att-leave-waiting">
				<h2 id="att-leave-waiting" class="eyebrow mb-2">{t('att.leave.to_approve')} · {formatNumber(waiting.length)}</h2>
				{#if !waiting.length}
					<p class="rounded-2xl bg-paper p-6 text-center text-slate ring-1 ring-rule">{t('att.leave.none_waiting')}</p>
				{:else}
					<ul class="grid gap-2 lg:grid-cols-2">
						{#each waiting as r (r.id)}
							<li class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule">
								<div>
									<p class="font-bold">{r.name}</p>
									<p class="text-sm font-semibold">{r.leave_type_name}</p>
									<p class="text-sm">{@render when(r)}</p>
									{#if r.reason}<p class="mt-1 text-sm text-ink-2">“{r.reason}”</p>{/if}
									<p class="mt-1 text-xs text-slate">{t('att.leave.asked_on', { date: dayLabel(isoDate(new Date(r.created_at))) })}</p>
								</div>
								{#if r.membership === myId}
									<p class="text-sm text-slate">{t('att.leave.own_note')}</p>
								{:else}
									<div class="grid grid-cols-2 gap-2">
										<Button variant="danger" disabled={acting === r.id} onclick={() => decide(r, false)}>{t('att.leave.reject')}</Button>
										<Button loading={acting === r.id} onclick={() => decide(r, true)}>{t('att.leave.approve')}</Button>
									</div>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		{/if}

		{#if canRequest}
			<section aria-labelledby="att-leave-left">
				<h2 id="att-leave-left" class="eyebrow mb-2">{t('att.leave.left_title', { year: new Date().getFullYear() })}</h2>
				{#if !balances.length}
					<p class="rounded-2xl bg-paper p-6 text-center text-slate ring-1 ring-rule">{t('att.leave.no_types')}</p>
				{:else}
					<ul class="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
						{#each balances as b (b.leave_type)}
							<li class="rounded-2xl bg-paper p-4 ring-1 ring-rule">
								<p class="text-sm font-semibold text-ink-2">{b.name}</p>
								{#if b.days_per_year > 0}
									<p class="mt-1 text-2xl font-extrabold tabular {b.left <= 0 ? 'text-danger' : ''}">{formatNumber(b.left, 1)}</p>
									<p class="text-xs text-slate">{t('att.leave.of_days', { total: formatNumber(b.days_per_year, 1) })}</p>
								{:else}
									<p class="mt-1 text-sm text-slate">{t('att.leave.no_limit')}</p>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
			</section>

			<section aria-labelledby="att-leave-mine">
				<h2 id="att-leave-mine" class="eyebrow mb-2">{t('att.leave.mine')}</h2>
				{#if !mine.length}
					<p class="rounded-2xl bg-paper p-6 text-center text-slate ring-1 ring-rule">{t('att.leave.none_mine')}</p>
				{:else}
					<ul class="flex flex-col gap-2">
						{#each mine as r (r.id)}
							<li class="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule {r.status === 'cancelled' || r.status === 'rejected' ? 'opacity-75' : ''}">
								<div class="min-w-0">
									<div class="flex flex-wrap items-center gap-2">
										<p class="font-bold">{r.leave_type_name}</p>
										<span class="rounded-full px-2.5 py-0.5 text-xs font-bold {badge[r.status]}">{t(`att.leave.status.${r.status}`)}</span>
									</div>
									<p class="text-sm">{@render when(r)}</p>
									{#if r.reason}<p class="mt-0.5 truncate text-sm text-slate">{r.reason}</p>{/if}
								</div>
								{#if canCancel(r)}
									<div class="flex gap-2">
										{#if confirmCancel === r.id}
											<Button variant="ghost" disabled={acting === r.id} onclick={() => (confirmCancel = null)}>{t('att.leave.keep')}</Button>
										{/if}
										<Button variant={confirmCancel === r.id ? 'danger' : 'secondary'} loading={acting === r.id} onclick={() => cancel(r)}>
											{confirmCancel === r.id ? t('att.leave.cancel_confirm') : t('att.leave.cancel')}
										</Button>
									</div>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		{/if}
	</div>
{/if}

<Sheet bind:open={formOpen} title={t('att.leave.ask')}>
	<form class="flex flex-col gap-4" onsubmit={ask}>
		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
		<Field id="lv-type" label={t('att.leave.type')} error={fields.leave_type}>
			<select id="lv-type" class="input" bind:value={form.leave_type} required>
				{#each balances as b (b.leave_type)}
					<option value={b.leave_type}>{b.days_per_year > 0 ? t('att.leave.type_left', { name: b.name, left: formatNumber(b.left, 1) }) : b.name}</option>
				{/each}
			</select>
		</Field>
		<div class="grid grid-cols-2 gap-4">
			<Field id="lv-from" label={t('att.leave.from')} error={fields.start_date}>
				<input id="lv-from" type="date" class="input tabular" value={form.start_date} oninput={(e) => setStart(e.currentTarget.value)} required />
			</Field>
			<Field id="lv-to" label={t('att.leave.to')} error={fields.end_date}>
				<input id="lv-to" type="date" class="input tabular" min={form.start_date} bind:value={form.end_date} aria-invalid={!!fields.end_date} required />
			</Field>
		</div>
		<label class="flex min-h-11 items-center gap-3 rounded-xl bg-wash px-3 py-2 text-sm font-semibold {sameDay ? '' : 'opacity-50'}">
			<input type="checkbox" class="size-5 accent-ink" bind:checked={form.half_day} disabled={!sameDay} />
			<span>{t('att.leave.half_day')}{#if !sameDay}<span class="block text-xs font-normal text-slate">{t('att.leave.half_day_hint')}</span>{/if}</span>
		</label>
		{#if fields.half_day}<p class="text-sm text-danger" role="alert">{fields.half_day}</p>{/if}
		{#if askedDays}
			<p class="text-sm font-semibold text-ink-2">{t('att.leave.that_is', { days: daysText(askedDays) })}</p>
		{/if}
		{#if overBalance && chosen}
			<Notice kind="warning">{t('att.leave.over', { left: formatNumber(chosen.left, 1) })}</Notice>
		{/if}
		<Field id="lv-reason" label={t('att.leave.reason')} optional={t('common.optional')} error={fields.reason}>
			<textarea id="lv-reason" class="input" rows="2" maxlength="300" bind:value={form.reason}></textarea>
		</Field>
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (formOpen = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={saving}>{t('att.leave.send')}</Button>
		</div>
	</form>
</Sheet>
