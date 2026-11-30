<script lang="ts">
	import { onDestroy, onMount, tick, untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ItemRow from './ItemRow.svelte';
	import {
		call,
		clock,
		closeToDeadline,
		dueLabel,
		outside,
		photoForm,
		problemText,
		proofOf,
		readProblem,
		shrinkPhoto,
		writeProblem,
		type Row,
		type Task
	} from './todo.ts';

	// Inside one list: the items to tick, saved a moment after each change, then Finish. Managers sign off here too.
	let {
		task,
		canSignOff,
		showLocation = false,
		now,
		onsaved,
		ondone
	}: { task: Task; canSignOff: boolean; showLocation?: boolean; now: number; onsaved: (task: Task) => void; ondone: () => void } = $props();

	const first = untrack(() => task);
	const taskId = first.id; // kept: a last save can run after the sheet has closed
	let rows = $state<Row[]>(first.items.map((i) => ({ ...i, ...readProblem(i) })));
	let note = $state(first.note ?? '');
	let missing = $state<string[]>([]);
	let saveState = $state<'idle' | 'pending' | 'saving' | 'saved' | 'failed'>('idle');
	let error = $state('');
	let finishing = $state(false);
	let signing = $state(false);
	let uploading = $state<Record<string, boolean>>({});
	let photoErrors = $state<Record<string, string>>({});

	const editable = $derived(task.status === 'open');
	const doneCount = $derived(rows.filter((r) => r.done).length);
	const waitingSignOff = $derived(!editable && !!task.needs_signoff && !task.signed_off_at);
	// The photo deadline, counted from the rows here (they get their photos before the list is saved again).
	const proof = $derived(proofOf({ ...task, items: rows }, now));

	// ---- saving as they go ------------------------------------------------------------------------------------------

	const changed = new Set<string>();
	let noteChanged = false;
	let timer: ReturnType<typeof setTimeout> | undefined;
	let inflight: Promise<unknown> | null = null;

	function touched(id: string) {
		changed.add(id);
		if (missing.includes(id)) missing = missing.filter((x) => x !== id);
		schedule();
	}

	function schedule(wait = 900) {
		saveState = 'pending';
		clearTimeout(timer);
		timer = setTimeout(() => save(), wait);
	}

	function payload(row: Row) {
		const off = outside(row);
		const problem = !!off || row.reported;
		return {
			id: row.id,
			done: row.done,
			reading: row.reading.slice(0, 60),
			problem,
			problem_note: problem ? writeProblem(off?.server ?? '', row.action) : ''
		};
	}

	/** Send what changed since the last save. Only one request at a time; later changes wait their turn. */
	async function save(): Promise<boolean> {
		clearTimeout(timer);
		while (inflight) await inflight;
		if (!changed.size && !noteChanged) return true;
		const ids = new Set(changed);
		const withNote = noteChanged;
		changed.clear();
		noteChanged = false;
		saveState = 'saving';
		const request = call(
			api.POST('/api/tasks/{id}/progress/', {
				params: { path: { id: taskId } },
				body: { items: rows.filter((r) => ids.has(r.id)).map(payload), note: withNote ? note : '', complete: false }
			})
		);
		inflight = request;
		const res = await request;
		inflight = null;
		if (res.data) {
			onsaved(res.data);
			saveState = changed.size || noteChanged ? 'pending' : 'saved';
			error = '';
			return true;
		}
		ids.forEach((id) => changed.add(id));
		noteChanged ||= withNote;
		saveState = 'failed';
		error = problemText(res);
		return false;
	}

	async function finish() {
		finishing = true;
		error = '';
		if (!(await save())) {
			finishing = false;
			return;
		}
		const res = await call(api.POST('/api/tasks/{id}/progress/', { params: { path: { id: taskId } }, body: { items: [], note: '', complete: true } }));
		finishing = false;
		if (res.data) {
			onsaved(res.data);
			missing = [];
			ondone();
			return;
		}
		const left = (res.error as { missing?: string[] } | null)?.missing;
		if (left?.length) {
			missing = rows.filter((r) => left.includes(r.text)).map((r) => r.id);
			error = t(missing.length === 1 ? 'cl.missing_one' : 'cl.missing_many', { count: missing.length });
			await tick();
			document.querySelector('[data-missing]')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
			return;
		}
		error = problemText(res);
	}

	async function signOff() {
		signing = true;
		const res = await call(api.POST('/api/tasks/{id}/sign-off/', { params: { path: { id: taskId } } }));
		signing = false;
		if (res.data) onsaved(res.data);
		else error = problemText(res);
	}

	async function upload(row: Row, file: File) {
		uploading[row.id] = true;
		photoErrors[row.id] = '';
		const photo = await shrinkPhoto(file);
		const res = await call(
			api.POST('/api/tasks/{id}/photo/', {
				params: { path: { id: taskId }, query: { item: row.id } },
				body: { photo: '' },
				bodySerializer: () => photoForm(photo)
			})
		);
		uploading[row.id] = false;
		if (!res.data) {
			const closed = (res.error as { code?: string } | null)?.code === 'proof_closed';
			photoErrors[row.id] = closed && proof ? t('proof.closed_worker', { time: proof.by }) : problemText(res);
			return;
		}
		const fresh = res.data.items.find((i) => i.id === row.id);
		if (fresh) {
			row.photo_url = fresh.photo_url;
			row.photo_by_name = fresh.photo_by_name;
			row.photo_at = fresh.photo_at;
			row.photo_late = fresh.photo_late;
		}
		// A photo was what this step needed: tick it.
		if (!row.done && (!row.reading_label || row.reading.trim())) {
			row.done = true;
			touched(row.id);
		}
		onsaved({ ...res.data, items: res.data.items.map((i) => ({ ...i, done: rows.find((r) => r.id === i.id)?.done ?? i.done })) });
	}

	// Save straight away when the phone is put down or the app is left.
	function onvisibility() {
		if (document.visibilityState === 'hidden' && (changed.size || noteChanged)) save();
	}
	onMount(() => {
		document.addEventListener('visibilitychange', onvisibility);
		return () => document.removeEventListener('visibilitychange', onvisibility);
	});
	onDestroy(() => {
		if (changed.size || noteChanged) save();
	});
</script>

<div class="flex flex-col gap-4">
	<div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate">
		{#if task.due_at}<span>{dueLabel(task)}</span>{/if}
		{#if proof?.missing && editable}
			{#if proof.closed}
				<span class="font-bold text-danger">{t('proof.time_over', { time: proof.by })}</span>
			{:else}
				<span class={closeToDeadline(proof) ? 'font-bold text-warning' : ''}
					>{t('proof.photos_by', { time: proof.by })}{closeToDeadline(proof) ? ` · ${t('proof.min_left', { n: proof.minutesLeft ?? 0 })}` : ''}</span
				>
			{/if}
		{/if}
		{#if showLocation}<span>{task.location_name}</span>{/if}
		{#if task.overdue}<span class="font-bold text-danger">{t('cl.chip.overdue')}</span>{/if}
		{#if task.late}<span class="font-bold text-warning">{t('cl.chip.late')}</span>{/if}
		{#if task.needs_signoff && editable}<span>{t('cl.needs_signoff_note')}</span>{/if}
	</div>

	{#if task.link && editable}
		<!-- A licence renewal: it closes by itself once the new expiry date is in. -->
		<div class="flex flex-col gap-3 rounded-xl bg-wash p-4 ring-1 ring-rule">
			<p class="text-sm leading-relaxed text-ink-2">{t('lic.todo.panel')}</p>
			<Button href={task.link} class="min-h-12 w-full sm:w-fit">{t('lic.todo.open')}</Button>
		</div>
	{/if}

	{#if !editable}
		<Notice kind="success">
			{task.done_by_name ? t('todo.done_by', { name: task.done_by_name, time: clock(task.done_at) }) : t('todo.done')}
			{#if task.signed_off_at}
				<br />{t('cl.signed_off_by', { name: task.signed_off_by_name || '—', time: clock(task.signed_off_at) })}
			{:else if waitingSignOff}
				<br />{t('cl.waiting_manager')}
			{/if}
		</Notice>
		{#if waitingSignOff && canSignOff}
			<Button loading={signing} onclick={signOff} class="min-h-12 w-full">{t('cl.sign_off')}</Button>
		{/if}
	{/if}

	{#if error}<Notice kind="danger">{error}</Notice>{/if}

	{#if editable && rows.length > 1}
		<div class="flex items-center gap-3">
			<div class="h-2 flex-1 overflow-hidden rounded-full bg-surface" aria-hidden="true">
				<div class="h-full rounded-full bg-success transition-[width] duration-300" style="width:{(doneCount / rows.length) * 100}%"></div>
			</div>
			<span class="text-sm font-semibold text-ink-2 tabular">{t('cl.n_of_m', { done: doneCount, total: rows.length })}</span>
		</div>
	{/if}

	{#if !task.link}
	<ul class="flex flex-col gap-2.5">
		{#each rows as row, i (row.id)}
			<ItemRow
				bind:row={rows[i]}
				index={i}
				{editable}
				missing={missing.includes(row.id)}
				uploading={uploading[row.id]}
				photoError={photoErrors[row.id]}
				{proof}
				canAddLate={canSignOff}
				onchange={() => touched(row.id)}
				onphoto={(file) => upload(rows[i], file)}
			/>
		{/each}
	</ul>
	{/if}

	{#if editable && !task.link}
		<div class="flex flex-col gap-1.5">
			<label for="task-note" class="text-sm font-semibold text-ink-2">{t('cl.note')} <span class="font-normal text-slate">({t('common.optional')})</span></label>
			<textarea
				id="task-note"
				class="input"
				rows="2"
				bind:value={note}
				oninput={() => {
					noteChanged = true;
					schedule(1500);
				}}
			></textarea>
		</div>

		<div class="sticky -bottom-5 z-10 -mx-5 -mb-5 border-t border-rule bg-paper/95 px-5 py-3 backdrop-blur sm:-bottom-6 sm:-mx-6 sm:-mb-6 sm:px-6">
			<div class="flex items-center gap-3">
				<p class="min-w-0 flex-1 text-sm text-slate" aria-live="polite">
					{#if saveState === 'saving' || saveState === 'pending'}{t('common.saving')}
					{:else if saveState === 'saved'}✓ {t('cl.saved')}
					{:else if saveState === 'failed'}<button type="button" class="min-h-11 font-semibold text-danger underline" onclick={() => save()}>{t('cl.not_saved')}</button>
					{:else}{t('cl.saves_itself')}{/if}
				</p>
				<Button loading={finishing} onclick={finish} class="min-h-12 px-6 text-base">{t('cl.finish')}</Button>
			</div>
		</div>
	{:else if task.note}
		<p class="rounded-xl bg-wash px-3 py-2 text-sm text-ink-2"><span class="font-semibold">{t('cl.note')}:</span> {task.note}</p>
	{/if}
</div>
