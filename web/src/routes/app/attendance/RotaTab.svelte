<script lang="ts">
	import { onMount, untrack } from 'svelte';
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
	import { addDays, clockLabel, dayLabel, today, weekStart } from './attendance.ts';

	type Shift = components['schemas']['Shift'];
	type Member = components['schemas']['Member'];
	type Draft = { membership: string; location: string; day: string; start: string; end: string; note: string };
	type Note = { kind: 'success' | 'info' | 'warning' | 'danger'; text: string };

	let week = $state(weekStart(today()));
	let shifts = $state<Shift[]>([]);
	let members = $state<Member[]>([]);
	let loading = $state(true);
	let error = $state('');
	let place = $state(''); // location filter; '' = all

	let formOpen = $state(false);
	let editing = $state<Shift | null>(null);
	let draft = $state<Draft>({ membership: '', location: '', day: '', start: '09:00', end: '17:00', note: '' });
	let lastTimes = { start: '09:00', end: '17:00' };
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let saving = $state(false);
	let confirmDelete = $state(false);

	let copyPlan = $state<Shift[] | null>(null);
	let copying = $state(false);
	let note = $state<Note | null>(null);

	// Planning needs the team list; without it the rota is read-only.
	const canEdit = $derived(app.can('people.shifts.manage') && app.can('people.members.view'));
	const locations = $derived(app.session?.locations ?? []);
	const myId = $derived(app.session?.membership.id ?? '');
	const days = $derived(Array.from({ length: 7 }, (_, i) => addDays(week, i)));
	const thisWeek = $derived(week === weekStart(today()));
	const weekLabel = $derived(
		`${dayLabel(week, { day: 'numeric', month: 'short' })} – ${dayLabel(addDays(week, 6), { day: 'numeric', month: 'short' })}`
	);
	const visible = $derived(place ? shifts.filter((s) => s.location === place) : shifts);

	const memberName = (m: Member) => String(m.user?.name ?? '') || m.title || '—';
	const locationName = (id: string) => locations.find((l) => l.id === id)?.name ?? '';
	const span = (s: Shift) => `${clockLabel(s.start)} – ${clockLabel(s.end)}`;
	const hhmm = (time: string) => time.slice(0, 5);

	// Rows: the team (when I plan) plus anyone who has a shift this week.
	const people = $derived.by(() => {
		const rows = new Map<string, string>();
		for (const m of members) {
			if (m.status === 'suspended') continue;
			if (place && !m.all_locations && !m.location_ids.includes(place)) continue;
			rows.set(m.id, memberName(m));
		}
		for (const s of visible) if (!rows.has(s.membership)) rows.set(s.membership, s.name || '—');
		return [...rows].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name));
	});
	const pickable = $derived.by(() => {
		const list = members.filter((m) => m.status !== 'suspended').map((m) => ({ id: m.id, name: memberName(m) }));
		if (editing && !list.some((m) => m.id === editing?.membership)) list.push({ id: editing.membership, name: editing.name || '—' });
		return list.sort((a, b) => a.name.localeCompare(b.name));
	});

	// The API only finds a shift inside the week named by ?date= (default: this week), even for edits and
	// deletes, so name the shift's own day. The schema does not list that query param, hence the cast.
	const shiftParams = (s: Shift) => ({ path: { id: s.id }, query: { date: s.day } as never });

	const cell = (membership: string, day: string) => visible.filter((s) => s.membership === membership && s.day === day);
	const dayShifts = (day: string) => visible.filter((s) => s.day === day);

	async function load() {
		const start = week;
		const { data, error: err } = await api.GET('/api/people/shifts/', { params: { query: { date: start } } });
		if (start !== week) return;
		loading = false;
		if (err || !data) {
			error = readError(err).message || t('common.error');
			return;
		}
		error = '';
		shifts = data;
	}

	async function loadMembers() {
		const { data } = await api.GET('/api/members/');
		members = data ?? [];
	}

	$effect(() => {
		week;
		untrack(() => {
			loading = true;
			copyPlan = null;
			load();
		});
	});

	onMount(() => {
		if (canEdit) loadMembers();
	});

	function openForm(s: Shift | null, preset: Partial<Draft> = {}) {
		if (!canEdit) return;
		editing = s;
		draft = s
			? { membership: s.membership, location: s.location, day: s.day, start: hhmm(s.start), end: hhmm(s.end), note: s.note ?? '' }
			: {
					membership: '',
					location: place || locations[0]?.id || '',
					day: days.includes(today()) ? today() : week,
					start: lastTimes.start,
					end: lastTimes.end,
					note: '',
					...preset
				};
		fields = {};
		formError = '';
		confirmDelete = false;
		formOpen = true;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		fields = {};
		formError = '';
		confirmDelete = false;
		if (!draft.membership) fields = { ...fields, membership: t('att.rota.pick_person') };
		if (draft.end <= draft.start) fields = { ...fields, end: t('att.rota.end_after') };
		const clash = shifts.find(
			(x) => x.id !== editing?.id && x.membership === draft.membership && x.day === draft.day && hhmm(x.start) === draft.start
		);
		if (clash) fields = { ...fields, start: t('att.rota.duplicate') };
		if (Object.keys(fields).length) return;

		saving = true;
		const body = { ...draft, location: draft.location || locations[0]?.id || '' };
		const { error: err } = editing
			? await api.PATCH('/api/people/shifts/{id}/', { params: shiftParams(editing), body })
			: await api.POST('/api/people/shifts/', { body });
		saving = false;
		if (err) {
			const parsed = readError(err);
			fields = parsed.fields;
			formError = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		lastTimes = { start: draft.start, end: draft.end };
		formOpen = false;
		note = { kind: 'success', text: editing ? t('att.rota.saved') : t('att.rota.added') };
		const target = weekStart(draft.day);
		if (target !== week) week = target;
		else await load();
	}

	async function remove() {
		if (!editing) return;
		if (!confirmDelete) {
			confirmDelete = true;
			return;
		}
		saving = true;
		const { error: err } = await api.DELETE('/api/people/shifts/{id}/', { params: shiftParams(editing) });
		saving = false;
		if (err) {
			formError = readError(err).message || t('common.error');
			return;
		}
		formOpen = false;
		note = { kind: 'success', text: t('att.rota.deleted') };
		await load();
	}

	const key = (membership: string, day: string, start: string) => `${membership}|${day}|${hhmm(start)}`;

	async function planCopy() {
		note = null;
		copyPlan = null;
		copying = true;
		const { data, error: err } = await api.GET('/api/people/shifts/', { params: { query: { date: addDays(week, -7) } } });
		copying = false;
		if (err || !data) {
			note = { kind: 'danger', text: readError(err).message || t('common.error') };
			return;
		}
		const have = new Set(shifts.map((s) => key(s.membership, s.day, s.start)));
		const plan = data.filter((s) => !have.has(key(s.membership, addDays(s.day, 7), s.start)));
		if (!data.length) note = { kind: 'info', text: t('att.rota.copy_none') };
		else if (!plan.length) note = { kind: 'info', text: t('att.rota.copy_already') };
		else copyPlan = plan;
	}

	async function runCopy() {
		if (!copyPlan) return;
		copying = true;
		let copied = 0;
		let failed = 0;
		for (const s of copyPlan) {
			try {
				const { error: err } = await api.POST('/api/people/shifts/', {
					body: { membership: s.membership, location: s.location, day: addDays(s.day, 7), start: s.start, end: s.end, note: s.note ?? '' }
				});
				if (err) failed++;
				else copied++;
			} catch {
				failed++;
			}
		}
		copying = false;
		copyPlan = null;
		note = failed
			? { kind: 'warning', text: t('att.rota.copy_partial', { copied: formatNumber(copied), failed: formatNumber(failed) }) }
			: { kind: 'success', text: copied === 1 ? t('att.rota.copy_done_one') : t('att.rota.copy_done', { copied: formatNumber(copied) }) };
		await load();
	}
</script>

<div class="mb-4 flex flex-wrap items-center justify-between gap-3">
	<div class="flex flex-wrap items-center gap-2">
		<div class="flex items-center gap-1">
			<button type="button" class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface" aria-label={t('att.prev_week')} onclick={() => (week = addDays(week, -7))}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M12.8 4.2a.75.75 0 0 1 0 1.06L8.06 10l4.74 4.74a.75.75 0 1 1-1.06 1.06l-5.27-5.27a.75.75 0 0 1 0-1.06l5.27-5.27a.75.75 0 0 1 1.06 0Z" /></svg>
			</button>
			<span class="min-w-32 px-2 text-center font-bold tabular" aria-live="polite">{weekLabel}</span>
			<button type="button" class="grid size-11 place-items-center rounded-lg bg-paper ring-1 ring-rule-2 hover:bg-surface" aria-label={t('att.next_week')} onclick={() => (week = addDays(week, 7))}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M7.2 15.8a.75.75 0 0 1 0-1.06L11.94 10 7.2 5.26a.75.75 0 1 1 1.06-1.06l5.27 5.27a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 0 1-1.06 0Z" /></svg>
			</button>
		</div>
		{#if !thisWeek}
			<button type="button" class="min-h-10 rounded-lg px-3 text-sm font-bold text-accent-txt hover:bg-accent-100" onclick={() => (week = weekStart(today()))}>{t('att.this_week')}</button>
		{/if}
		{#if locations.length > 1}
			<label class="sr-only" for="att-rota-place">{t('att.location')}</label>
			<select id="att-rota-place" class="input w-auto py-2 text-sm font-semibold" bind:value={place}>
				<option value="">{t('common.all_locations')}</option>
				{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
			</select>
		{/if}
	</div>
	{#if canEdit}
		<div class="flex flex-wrap gap-2">
			<Button variant="secondary" loading={copying && !copyPlan} onclick={planCopy}>{t('att.rota.copy')}</Button>
			<Button onclick={() => openForm(null)}>{t('att.rota.add')}</Button>
		</div>
	{/if}
</div>

{#if copyPlan}
	<div class="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-info-100 p-4 text-info">
		<p class="text-sm font-semibold">{copyPlan.length === 1 ? t('att.rota.copy_ask_one') : t('att.rota.copy_ask', { count: formatNumber(copyPlan.length) })}</p>
		<div class="flex gap-2">
			<Button variant="ghost" disabled={copying} onclick={() => (copyPlan = null)}>{t('common.cancel')}</Button>
			<Button loading={copying} onclick={runCopy}>{t('att.rota.copy_go')}</Button>
		</div>
	</div>
{/if}
{#if note}<div class="mb-4"><Notice kind={note.kind}>{note.text}</Notice></div>{/if}

{#if loading}
	<p class="text-slate">{t('common.loading')}</p>
{:else if error}
	<Notice kind="danger">{error}</Notice>
	<div class="mt-3"><Button variant="secondary" onclick={() => ((loading = true), load())}>{t('common.retry')}</Button></div>
{:else if !people.length}
	<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{canEdit ? t('att.rota.empty_manager') : t('att.rota.empty')}</p>
{:else}
	<!-- Wide screens: people x days -->
	<div class="hidden overflow-x-auto rounded-2xl bg-paper ring-1 ring-rule md:block">
		<table class="w-full min-w-[40rem] table-fixed border-collapse text-sm">
			<caption class="sr-only">{t('att.rota.caption', { week: weekLabel })}</caption>
			<thead>
				<tr>
					<th scope="col" class="w-32 p-3 text-left text-xs font-bold text-slate">{t('att.rota.person')}</th>
					{#each days as d (d)}
						<th scope="col" class="p-2 text-center text-xs font-bold {d === today() ? 'bg-accent-100 text-accent-txt' : 'text-slate'}">
							<span class="block">{dayLabel(d, { weekday: 'short' })}</span>
							<span class="block text-base text-ink tabular">{dayLabel(d, { day: 'numeric' })}</span>
						</th>
					{/each}
				</tr>
			</thead>
			<tbody>
				{#each people as p (p.id)}
					<tr class="border-t border-rule">
						<th scope="row" class="truncate p-3 text-left font-semibold {p.id === myId ? 'text-accent-txt' : ''}">{p.name}</th>
						{#each days as d (d)}
							<td class="p-1 align-top {d === today() ? 'bg-accent-100/50' : ''}">
								<div class="flex flex-col gap-1">
									{#each cell(p.id, d) as s (s.id)}
										{#if canEdit}
											<button type="button" onclick={() => openForm(s)} class="rounded-lg bg-wash px-2 py-1.5 text-left text-xs font-semibold tabular ring-1 ring-rule hover:ring-rule-2" title={s.note || undefined}>
												{span(s)}
												{#if locations.length > 1 && !place}<span class="block truncate font-normal text-slate">{locationName(s.location)}</span>{/if}
											</button>
										{:else}
											<div class="rounded-lg px-2 py-1.5 text-xs font-semibold tabular {p.id === myId ? 'bg-accent-100' : 'bg-wash'}" title={s.note || undefined}>
												{span(s)}
												{#if locations.length > 1 && !place}<span class="block truncate font-normal text-slate">{locationName(s.location)}</span>{/if}
											</div>
										{/if}
									{/each}
									{#if canEdit}
										<button
											type="button"
											onclick={() => openForm(null, { membership: p.id, day: d })}
											class="grid min-h-8 place-items-center rounded-lg text-slate hover:bg-wash hover:text-ink"
											aria-label={t('att.rota.add_for', { name: p.name, day: dayLabel(d, { weekday: 'long', day: 'numeric', month: 'short' }) })}
										>
											<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M10 4a.75.75 0 0 1 .75.75v4.5h4.5a.75.75 0 0 1 0 1.5h-4.5v4.5a.75.75 0 0 1-1.5 0v-4.5h-4.5a.75.75 0 0 1 0-1.5h4.5v-4.5A.75.75 0 0 1 10 4Z" /></svg>
										</button>
									{/if}
								</div>
							</td>
						{/each}
					</tr>
				{/each}
			</tbody>
		</table>
	</div>

	<!-- Phones: one day at a time -->
	<div class="flex flex-col gap-3 md:hidden">
		{#each days as d (d)}
			{@const list = dayShifts(d)}
			<section class="rounded-2xl bg-paper p-4 ring-1 {d === today() ? 'ring-accent-400' : 'ring-rule'}" aria-labelledby="att-day-{d}">
				<div class="flex items-center justify-between gap-2">
					<h3 id="att-day-{d}" class="font-extrabold">
						{dayLabel(d, { weekday: 'long', day: 'numeric', month: 'short' })}
						{#if d === today()}<span class="ml-1 text-xs font-bold text-accent-txt">{t('att.today')}</span>{/if}
					</h3>
					{#if canEdit}
						<button type="button" class="min-h-10 rounded-lg px-3 text-sm font-bold text-ink-2 hover:bg-surface" onclick={() => openForm(null, { day: d })}>+ {t('common.add')}</button>
					{/if}
				</div>
				{#if !list.length}
					<p class="mt-1 text-sm text-slate">{t('att.rota.no_shifts')}</p>
				{:else}
					<ul class="mt-2 flex flex-col gap-1.5">
						{#each list as s (s.id)}
							<li>
								{#if canEdit}
									<button type="button" onclick={() => openForm(s)} class="flex min-h-11 w-full items-center justify-between gap-3 rounded-xl bg-wash px-3 py-2 text-left hover:bg-surface">
										<span class="min-w-0">
											<span class="block truncate font-semibold">{s.name}</span>
											{#if (locations.length > 1 && !place) || s.note}<span class="block truncate text-xs text-slate">{[locations.length > 1 && !place ? locationName(s.location) : '', s.note].filter(Boolean).join(' · ')}</span>{/if}
										</span>
										<span class="shrink-0 text-sm font-bold tabular">{span(s)}</span>
									</button>
								{:else}
									<div class="flex min-h-11 items-center justify-between gap-3 rounded-xl px-3 py-2 {s.membership === myId ? 'bg-accent-100' : 'bg-wash'}">
										<span class="min-w-0">
											<span class="block truncate font-semibold">{s.name}</span>
											{#if (locations.length > 1 && !place) || s.note}<span class="block truncate text-xs text-slate">{[locations.length > 1 && !place ? locationName(s.location) : '', s.note].filter(Boolean).join(' · ')}</span>{/if}
										</span>
										<span class="shrink-0 text-sm font-bold tabular">{span(s)}</span>
									</div>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		{/each}
	</div>
{/if}

<Sheet bind:open={formOpen} title={editing ? t('att.rota.edit') : t('att.rota.add')}>
	<form class="flex flex-col gap-4" onsubmit={save}>
		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
		<Field id="sh-person" label={t('att.rota.person')} error={fields.membership}>
			<select id="sh-person" class="input" bind:value={draft.membership} aria-invalid={!!fields.membership} required>
				<option value="" disabled>{t('att.rota.pick_person')}</option>
				{#each pickable as m (m.id)}<option value={m.id}>{m.name}</option>{/each}
			</select>
		</Field>
		{#if locations.length > 1}
			<Field id="sh-place" label={t('att.location')} error={fields.location}>
				<select id="sh-place" class="input" bind:value={draft.location}>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			</Field>
		{/if}
		<Field id="sh-day" label={t('att.rota.day')} error={fields.day}>
			<input id="sh-day" type="date" class="input tabular" bind:value={draft.day} required />
		</Field>
		<div class="grid grid-cols-2 gap-4">
			<Field id="sh-start" label={t('att.rota.start')} error={fields.start}>
				<input id="sh-start" type="time" class="input tabular" bind:value={draft.start} aria-invalid={!!fields.start} required />
			</Field>
			<Field id="sh-end" label={t('att.rota.end')} error={fields.end}>
				<input id="sh-end" type="time" class="input tabular" bind:value={draft.end} aria-invalid={!!fields.end} required />
			</Field>
		</div>
		<Field id="sh-note" label={t('att.rota.note')} optional={t('common.optional')} error={fields.note}>
			<input id="sh-note" class="input" maxlength="120" bind:value={draft.note} placeholder={t('att.rota.note_hint')} />
		</Field>
		<div class="flex flex-wrap items-center justify-between gap-2">
			{#if editing}
				<Button variant="danger" loading={saving && confirmDelete} onclick={remove}>{confirmDelete ? t('att.rota.delete_confirm') : t('att.rota.delete')}</Button>
			{:else}<span></span>{/if}
			<div class="flex gap-2">
				<Button variant="ghost" onclick={() => (formOpen = false)}>{t('common.cancel')}</Button>
				<Button type="submit" loading={saving && !confirmDelete}>{t('common.save')}</Button>
			</div>
		</div>
	</form>
</Sheet>
