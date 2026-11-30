<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import ProofTab from './ProofTab.svelte';
	import ScoreCard from './ScoreCard.svelte';
	import TaskCard from './TaskCard.svelte';
	import TaskPanel from './TaskPanel.svelte';
	import { call, problemText, splitNote, type Score, type ScoreProblem, type Task } from './todo.ts';

	let tasks = $state<Task[]>([]);
	let loading = $state(true);
	let loadError = $state('');
	let score = $state<Score | null>(null);
	let open = $state(false);
	let currentId = $state('');
	let signing = $state<Record<string, boolean>>({});
	let flash = $state('');
	let cardError = $state('');
	let addOpen = $state(false);
	let adding = $state(false);
	let addError = $state('');
	let newTask = $state({ title: '', location: '', due: '' });

	const current = $derived(tasks.find((x) => x.id === currentId) ?? null);
	const canManage = $derived(app.can('tasks.items.manage'));
	// Owners and managers also get the Proof photos tab: every photo for a day, by list.
	const canSeeProof = $derived(app.can('tasks.items.view') || canManage);
	let chosen = $state(page.url.searchParams.get('tab') ?? '');
	const tab = $derived<'list' | 'proof'>(canSeeProof && chosen === 'proof' ? 'proof' : 'list');
	/** Ticks so the photo countdowns move without a reload. */
	let now = $state(Date.now());
	const canScore = $derived(app.can('tasks.items.view') || app.can('tasks.logs.view'));
	const locations = $derived(app.session?.locations ?? []);
	const showLocation = $derived(locations.length > 1 && !app.location);
	const problems = $derived(score?.problems_today ?? []);

	const groups = $derived([
		{ key: 'overdue', title: t('todo.overdue'), items: tasks.filter((x) => x.status === 'open' && x.overdue) },
		{ key: 'open', title: t('todo.open'), items: tasks.filter((x) => x.status === 'open' && !x.overdue) },
		{ key: 'done', title: t('todo.done'), items: tasks.filter((x) => x.status !== 'open') }
	]);

	async function load() {
		const res = await call(api.GET('/api/tasks/', { params: { query: { location: app.location || undefined } } }));
		if (res.data) {
			tasks = res.data;
			loadError = '';
		} else if (!tasks.length) {
			loadError = problemText(res);
		}
		loading = false;
		if (canScore) loadScore();
	}

	async function loadScore() {
		const res = await call(api.GET('/api/tasks/score/', { params: { query: { days: 7 } } }));
		if (res.data) score = res.data as unknown as Score;
	}

	let scoreTimer: ReturnType<typeof setTimeout> | undefined;
	function saved(task: Task) {
		tasks = tasks.map((x) => (x.id === task.id ? task : x));
		if (canScore) {
			clearTimeout(scoreTimer);
			scoreTimer = setTimeout(loadScore, 1500);
		}
	}

	function choose(next: 'list' | 'proof') {
		chosen = next;
		const url = new URL(page.url.href);
		if (next === 'list') url.searchParams.delete('tab');
		else url.searchParams.set('tab', next);
		goto(url, { replace: true, shallow: true });
		if (next === 'list') load();
	}

	function onTabKey(event: KeyboardEvent) {
		if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
		event.preventDefault();
		const next = tab === 'list' ? 'proof' : 'list';
		choose(next);
		document.getElementById(`todo-tab-${next}`)?.focus();
	}

	function openTask(task: Task) {
		currentId = task.id;
		open = true;
	}

	function finished(task: Task) {
		open = false;
		flash = t(task.needs_signoff ? 'cl.finished_signoff' : 'cl.finished', { title: task.title });
		setTimeout(() => (flash = ''), 6000);
	}

	async function signOff(task: Task) {
		signing[task.id] = true;
		cardError = '';
		const res = await call(api.POST('/api/tasks/{id}/sign-off/', { params: { path: { id: task.id } } }));
		signing[task.id] = false;
		if (res.data) saved(res.data);
		else cardError = problemText(res);
	}

	/** The open task a problem belongs to, so the manager can look at it. */
	function taskFor(p: ScoreProblem): Task | undefined {
		return tasks.find((x) => x.title === p.checklist && x.items.some((i) => i.text === p.item && i.problem));
	}

	async function addTask(event: SubmitEvent) {
		event.preventDefault();
		adding = true;
		addError = '';
		let due: string | null = null;
		if (newTask.due) {
			const [h, m] = newTask.due.split(':').map(Number);
			const at = new Date();
			at.setHours(h || 0, m || 0, 0, 0); // today, on this device's clock
			due = at.toISOString();
		}
		const res = await call(
			api.POST('/api/tasks/', {
				body: { title: newTask.title, location: newTask.location || app.location || locations[0]?.id, due_at: due, priority: 'normal' }
			})
		);
		adding = false;
		if (!res.data) {
			addError = problemText(res);
			return;
		}
		addOpen = false;
		newTask = { title: '', location: '', due: '' };
		await load();
	}

	$effect(() => {
		if (!app.session) return;
		void app.location;
		untrack(load);
	});

	onMount(() => {
		const timer = setInterval(() => app.session && tab === 'list' && load(), 30_000); // cleanup tasks arrive from the floor board
		const ticker = setInterval(() => (now = Date.now()), 15_000);
		return () => {
			clearInterval(timer);
			clearInterval(ticker);
			clearTimeout(scoreTimer);
		};
	});
</script>

<PageHeader eyebrow={app.session?.tenant.name} title={t('todo.title')} intro={tab === 'proof' ? t('proof.intro') : t('cl.todo_intro')}>
	{#snippet actions()}
		{#if canManage && tab === 'list'}<Button variant="secondary" onclick={() => (addOpen = true)}>{t('todo.add')}</Button>{/if}
	{/snippet}
</PageHeader>

{#if canSeeProof}
	<div class="mb-6">
		<div class="grid grid-flow-col gap-1 rounded-xl bg-surface p-1 sm:inline-grid" role="tablist" aria-label={t('todo.title')}>
			{#each ['list', 'proof'] as const as key (key)}
				<button
					id="todo-tab-{key}"
					type="button"
					role="tab"
					aria-selected={tab === key}
					aria-controls="todo-panel"
					tabindex={tab === key ? 0 : -1}
					onclick={() => choose(key)}
					onkeydown={onTabKey}
					class="min-h-10 rounded-lg px-3 py-2 text-sm font-bold whitespace-nowrap transition sm:px-5 {tab === key ? 'bg-paper text-ink shadow-sm' : 'text-ink-2 hover:text-ink'}"
				>{t(key === 'list' ? 'proof.tab.list' : 'proof.tab.photos')}</button>
			{/each}
		</div>
	</div>
{/if}

{#if tab === 'proof'}
<div id="todo-panel" role="tabpanel" aria-labelledby="todo-tab-proof">
	<ProofTab canAdd={canManage} />
</div>
{:else}

{#if flash}
	<!-- Fixed so it is seen wherever the list was scrolled to; clear of the assistant button in the corner. -->
	<div class="pointer-events-none fixed inset-x-4 bottom-24 z-30 mx-auto flex max-w-md justify-center">
		<div class="pointer-events-auto w-full shadow-lg"><Notice kind="success">{flash}</Notice></div>
	</div>
{/if}
{#if cardError}<div class="mb-4"><Notice kind="danger">{cardError}</Notice></div>{/if}

{#if problems.length}
	<section class="mb-6 rounded-2xl bg-danger-100/60 p-4 ring-1 ring-danger/25 sm:p-5" aria-labelledby="problems-title">
		<h2 id="problems-title" class="flex items-center gap-2 font-bold text-danger">
			<svg viewBox="0 0 20 20" class="size-5 shrink-0" fill="currentColor" aria-hidden="true"
				><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
			>
			{t('cl.problems_today', { count: problems.length })}
		</h2>
		<ul class="mt-3 flex flex-col gap-2">
			{#each problems as p, i (i)}
				{@const note = splitNote(p.note)}
				{@const task = taskFor(p)}
				<li class="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl bg-paper p-3 ring-1 ring-danger/15">
					<div class="min-w-0 flex-1 basis-56">
						<p class="font-semibold">
							{p.item}
							{#if p.critical}<span class="ml-1 rounded-full bg-danger-100 px-2 py-0.5 align-middle text-[0.6875rem] font-bold tracking-wide text-danger uppercase">{t('cl.critical')}</span>{/if}
						</p>
						<p class="text-sm text-slate">{p.checklist}{note.what ? ` · ${note.what}` : ''}</p>
						{#if note.action}<p class="mt-0.5 text-sm text-ink-2"><span class="font-semibold">{t('cl.action_taken')}:</span> {note.action}</p>
						{:else if note.what}<p class="mt-0.5 text-sm font-semibold text-warning">{t('cl.no_action_yet')}</p>{/if}
					</div>
					{#if task}<Button variant="secondary" class="min-h-11" onclick={() => openTask(task)}>{t('cl.look')}</Button>{/if}
				</li>
			{/each}
		</ul>
	</section>
{/if}

<div class="grid gap-6 xl:grid-cols-[minmax(0,1fr)_21rem] xl:items-start">
	<div class="min-w-0">
		{#if loading}
			<p class="text-slate">{t('common.loading')}</p>
		{:else if loadError}
			<Notice kind="danger">{loadError} <button class="font-semibold underline" onclick={load}>{t('common.retry')}</button></Notice>
		{:else if !tasks.length}
			<p class="rounded-2xl bg-paper p-8 text-center text-slate ring-1 ring-rule">{t('todo.empty')}</p>
		{:else}
			{#each groups as group (group.key)}
				{#if group.items.length}
					<h2 class="eyebrow mt-6 mb-2 first:mt-0 {group.key === 'overdue' ? '!text-danger' : ''}">{group.title} · {group.items.length}</h2>
					<ul class="grid gap-2.5 md:grid-cols-2">
						{#each group.items as task (task.id)}
							<TaskCard
								{task}
								{showLocation}
								{now}
								canSignOff={canManage}
								signing={signing[task.id]}
								onopen={() => openTask(task)}
								onsignoff={() => signOff(task)}
							/>
						{/each}
					</ul>
				{/if}
			{/each}
		{/if}
	</div>

	{#if canScore}
		<aside class="min-w-0 xl:sticky xl:top-6">
			<ScoreCard {score} />
		</aside>
	{/if}
</div>
{/if}

<Sheet bind:open title={current?.title ?? ''}>
	{#if current}
		{#key current.id}
			<TaskPanel task={current} canSignOff={canManage} {showLocation} {now} onsaved={saved} ondone={() => current && finished(current)} />
		{/key}
	{/if}
</Sheet>

<Sheet bind:open={addOpen} title={t('todo.add')}>
	<form class="flex flex-col gap-4" onsubmit={addTask}>
		{#if addError}<Notice kind="danger">{addError}</Notice>{/if}
		<Field id="tt" label={t('todo.task_title')}><input id="tt" class="input" bind:value={newTask.title} required maxlength="160" /></Field>
		{#if locations.length > 1}
			<Field id="tl" label={t('devices.location')}>
				<select id="tl" class="input" bind:value={newTask.location}>
					{#each locations as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
				</select>
			</Field>
		{/if}
		<Field id="td" label={t('todo.due')} optional={t('common.optional')}><input id="td" type="time" class="input" bind:value={newTask.due} /></Field>
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (addOpen = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={adding}>{t('common.add')}</Button>
		</div>
	</form>
</Sheet>
