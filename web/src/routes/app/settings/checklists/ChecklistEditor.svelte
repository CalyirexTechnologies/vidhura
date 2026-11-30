<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { roleLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { call, problemText, wallClock } from '../../todo/todo.ts';
	import { blank, blankItem, check, defaultProofBy, toBody, toDraft, type Checklist, type Draft, type Person, type Role } from './checklists.ts';
	import ItemEditor from './ItemEditor.svelte';

	// Add or change one checklist: its name, when it runs, who does it, how late is late, sign-off, and its steps.
	let {
		checklist,
		roles,
		people,
		onsaved,
		oncancel
	}: { checklist: Checklist | null; roles: Role[]; people: Person[]; onsaved: (c: Checklist) => void; oncancel: () => void } = $props();

	let draft = $state<Draft>(untrack(() => (checklist ? toDraft(checklist) : blank())));
	let errors = $state<Record<string, string>>({});
	let error = $state('');
	let busy = $state(false);

	const editing = untrack(() => checklist);
	const locations = $derived(app.session?.locations ?? []);
	const scheduled = $derived(draft.recurrence !== 'on_demand');
	const hasPhotos = $derived(draft.items.some((i) => i.photo_required));

	function toggleDay(d: number) {
		draft.weekdays = draft.weekdays.includes(d) ? draft.weekdays.filter((x) => x !== d) : [...draft.weekdays, d].sort();
	}

	function move(i: number, by: number) {
		const j = i + by;
		if (j < 0 || j >= draft.items.length) return;
		const items = [...draft.items];
		[items[i], items[j]] = [items[j], items[i]];
		draft.items = items;
	}

	function addStep() {
		const item = blankItem();
		draft.items = [...draft.items, item];
		queueMicrotask(() => document.getElementById(`step-${item.key}-text`)?.focus());
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		error = '';
		errors = check(draft);
		if (draft.recurrence === 'weekly' && !draft.weekdays.length) errors.weekdays = t('cl.edit.need_day');
		if (Object.keys(errors).length) {
			error = t('cl.edit.fix_below');
			await tick();
			// Show the first thing to fix, not just the note at the top.
			document.querySelector('[role=dialog] form [aria-invalid="true"], [role=dialog] form li [role=alert], [role=dialog] form fieldset [role=alert]')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
			return;
		}
		busy = true;
		const body = toBody(draft);
		const res = editing
			? await call(api.PATCH('/api/checklists/{id}/', { params: { path: { id: editing.id } }, body }))
			: await call(api.POST('/api/checklists/', { body }));
		busy = false;
		if (res.data) {
			onsaved(res.data);
			return;
		}
		const parsed = readError(res.error);
		if (parsed.fields.name) errors.name = parsed.fields.name;
		error = problemText(res);
	}
</script>

<form class="flex flex-col gap-5" onsubmit={save} novalidate>
	{#if error}<Notice kind="danger">{error}</Notice>{/if}

	<Field id="cn" label={t('checklists.name')} error={errors.name}>
		<input id="cn" class="input" bind:value={draft.name} maxlength="120" aria-invalid={errors.name ? 'true' : undefined} placeholder={t('cl.edit.name_eg')} />
	</Field>

	<fieldset class="flex flex-col gap-3">
		<legend class="mb-2 text-base font-bold">{t('cl.edit.when')}</legend>
		{#if scheduled}
			<div class="grid grid-cols-2 gap-3">
				<Field id="cr" label={t('checklists.when')}>
					<select id="cr" class="input" bind:value={draft.recurrence}>
						<option value="daily">{t('checklists.daily')}</option>
						<option value="weekly">{t('checklists.weekly')}</option>
						<option value="monthly">{t('checklists.monthly')}</option>
					</select>
				</Field>
				<Field id="ct" label={t('checklists.time')}><input id="ct" type="time" class="input" bind:value={draft.due_time} /></Field>
			</div>
			{#if draft.recurrence === 'weekly'}
				<div>
					<p class="mb-1.5 text-sm font-semibold text-ink-2" id="days-label">{t('cl.edit.on_days')}</p>
					<div class="flex flex-wrap gap-1.5" role="group" aria-labelledby="days-label">
						{#each [0, 1, 2, 3, 4, 5, 6] as d (d)}
							<button
								type="button"
								aria-pressed={draft.weekdays.includes(d)}
								onclick={() => toggleDay(d)}
								class="min-h-11 min-w-11 rounded-full px-3 text-sm font-bold ring-1 {draft.weekdays.includes(d) ? 'bg-ink text-paper ring-ink' : 'bg-paper ring-rule-2'}"
								>{t(`weekday.${d}`)}</button
							>
						{/each}
					</div>
					{#if errors.weekdays}<p class="mt-1 text-sm text-danger" role="alert">{errors.weekdays}</p>{/if}
				</div>
			{:else if draft.recurrence === 'monthly'}
				<Field id="cdm" label={t('cl.edit.day_of_month')}>
					<select id="cdm" class="input" bind:value={draft.day_of_month}>
						{#each Array.from({ length: 28 }, (_, i) => i + 1) as d (d)}<option value={d}>{d}</option>{/each}
					</select>
				</Field>
			{/if}
			<Field id="cg" label={t('cl.edit.grace')} hint={t('cl.edit.grace_hint', { time: wallClock(draft.due_time) || '—', n: draft.grace_minutes || 0 })}>
				<div class="flex items-center gap-2">
					<input id="cg" type="number" inputmode="numeric" min="0" max="600" step="5" class="input w-28 tabular" bind:value={draft.grace_minutes} />
					<span class="text-sm text-slate">{t('cl.edit.minutes')}</span>
				</div>
			</Field>
			{#if hasPhotos}
				<Field
					id="cp"
					label={t('proof.edit.label')}
					optional={t('common.optional')}
					hint={t('proof.edit.hint', { time: wallClock(defaultProofBy(draft.due_time, draft.grace_minutes)) })}
				>
					<div class="flex items-center gap-2">
						<input id="cp" type="time" class="input w-40" bind:value={draft.proof_by} />
						{#if draft.proof_by}
							<button type="button" class="min-h-11 rounded-lg px-2 text-sm font-semibold text-slate hover:text-ink" onclick={() => (draft.proof_by = '')}
								>{t('proof.edit.clear')}</button
							>
						{/if}
					</div>
				</Field>
			{/if}
		{:else}
			<p class="text-sm text-slate">{t('checklists.on_demand')}</p>
		{/if}
	</fieldset>

	<fieldset class="flex flex-col gap-3">
		<legend class="mb-2 text-base font-bold">{t('cl.edit.who')}</legend>
		<Field id="cw" label={t('cl.edit.who_label')} hint={t('cl.edit.who_hint')}>
			<select id="cw" class="input" bind:value={draft.who}>
				<option value="">{t('cl.edit.anyone')}</option>
				{#if roles.length}
					<optgroup label={t('cl.edit.a_role')}>
						{#each roles as r (r.id)}<option value="role:{r.id}">{roleLabel(r, app.template)}</option>{/each}
					</optgroup>
				{/if}
				{#if people.length}
					<optgroup label={t('cl.edit.a_person')}>
						{#each people as p (p.id)}<option value="member:{p.id}">{p.name}</option>{/each}
					</optgroup>
				{/if}
				{#if draft.who && !roles.some((r) => draft.who === `role:${r.id}`) && !people.some((p) => draft.who === `member:${p.id}`)}
					<option value={draft.who}>{t('cl.edit.as_set')}</option>
				{/if}
			</select>
		</Field>
		{#if locations.length > 1}
			<Field id="cl" label={t('devices.location')}>
				<select id="cl" class="input" bind:value={draft.location}>
					<option value="">{t('cl.edit.every_location')}</option>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			</Field>
		{/if}
		<label class="flex min-h-11 cursor-pointer items-start gap-3 rounded-xl bg-wash p-3 ring-1 ring-rule">
			<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.needs_signoff} />
			<span>
				<span class="block font-semibold">{t('cl.edit.signoff')}</span>
				<span class="block text-sm text-slate">{t('cl.edit.signoff_hint')}</span>
			</span>
		</label>
	</fieldset>

	<fieldset class="flex flex-col gap-2">
		<legend class="mb-1 text-base font-bold">{t('checklists.items')}</legend>
		<p class="-mt-1 mb-1 text-sm text-slate">{t('cl.edit.steps_hint')}</p>
		<ul class="flex flex-col gap-2">
			{#each draft.items as item, i (item.key)}
				<ItemEditor
					bind:item={draft.items[i]}
					index={i}
					count={draft.items.length}
					error={errors[item.key]}
					onmove={(by) => move(i, by)}
					onremove={() => (draft.items = draft.items.filter((x) => x.key !== item.key))}
				/>
			{/each}
		</ul>
		{#if errors.items}<p class="text-sm text-danger" role="alert">{errors.items}</p>{/if}
		<Button variant="secondary" onclick={addStep} class="min-h-11">+ {t('checklists.add_item')}</Button>
		{#if editing}<p class="text-xs text-slate">{t('cl.edit.today_stays')}</p>{/if}
	</fieldset>

	<label class="flex min-h-11 cursor-pointer items-center gap-3 text-sm font-semibold">
		<input type="checkbox" class="size-5 accent-ink" bind:checked={draft.is_active} />{t('checklists.active')}
	</label>

	<div class="sticky -bottom-5 z-10 -mx-5 -mb-5 flex justify-end gap-2 border-t border-rule bg-paper/95 px-5 py-3 backdrop-blur sm:-bottom-6 sm:-mx-6 sm:-mb-6 sm:px-6">
		<Button variant="ghost" onclick={oncancel} class="min-h-11">{t('common.cancel')}</Button>
		<Button type="submit" loading={busy} class="min-h-11 px-6">{t('common.save')}</Button>
	</div>
</form>
