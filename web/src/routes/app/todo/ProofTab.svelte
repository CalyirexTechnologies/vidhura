<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { fade } from 'svelte/transition';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import {
		call,
		clock,
		dayLabel,
		photoForm,
		problemText,
		shiftDay,
		shrinkPhoto,
		todayKey,
		type ProofDay,
		type ProofItem,
		type ProofState,
		type ProofTask
	} from './todo.ts';

	// Owners and managers: every proof photo for one day at the chosen outlet, list by list, with who took it, when,
	// and whether it was on time. Tap a photo to see it big. Managers can add a missing one (it shows as added later).
	let { canAdd = false }: { canAdd?: boolean } = $props();

	const today = todayKey();
	let day = $state(today);
	let data = $state<ProofDay | null>(null);
	let loading = $state(true);
	let error = $state('');
	let broken = $state<Record<string, boolean>>({});
	let adding = $state<Record<string, boolean>>({});
	let addErrors = $state<Record<string, string>>({});
	let viewing = $state(-1);
	let closeButton = $state<HTMLButtonElement | null>(null);
	let opener: HTMLElement | null = null;

	const locations = $derived(app.session?.locations ?? []);
	const showLocation = $derived(locations.length > 1 && !app.location);
	const photos = $derived((data?.tasks ?? []).flatMap((task) => task.items.filter((item) => item.photo_url).map((item) => ({ task, item }))));
	const current = $derived(viewing >= 0 ? (photos[viewing] ?? null) : null);

	const STATES: ProofState[] = ['on_time', 'late', 'added_later', 'missing', 'waiting'];
	const BADGE: Record<ProofState, string> = {
		on_time: 'bg-success-100 text-success',
		late: 'bg-warning-100 text-warning',
		added_later: 'bg-info-100 text-info',
		missing: 'bg-danger-100 text-danger',
		waiting: 'bg-surface text-ink-2'
	};

	let seq = 0;
	async function load() {
		const mine = ++seq;
		loading = true;
		const res = await call(api.GET('/api/tasks/proof/', { params: { query: { date: day, location: app.location || undefined } } }));
		if (mine !== seq) return; // a newer day was picked meanwhile
		loading = false;
		if (res.data) {
			data = res.data;
			error = '';
			broken = {};
		} else {
			error = problemText(res);
		}
	}

	$effect(() => {
		if (!app.session || !day) return;
		void app.location;
		untrack(load);
	});

	/** "Suresh B, 9:12 am", or "Added later by Ravi · Mon, 23 Nov 10:05 am" when it came on another day. */
	function who(item: ProofItem): string {
		const at = item.photo_at ? new Date(item.photo_at) : null;
		const when = at ? (todayKey(at) === day ? clock(item.photo_at) : `${dayLabel(todayKey(at))} ${clock(item.photo_at)}`) : '';
		if (item.state === 'added_later') return `${t('proof.added_later_by', { name: item.photo_by_name || '—' })}${when ? ` · ${when}` : ''}`;
		return item.photo_by_name ? t('proof.taken_by', { name: item.photo_by_name, time: when }) : when;
	}

	function meta(task: ProofTask): string {
		const parts = [showLocation ? task.location_name : '', task.proof_by ? t('proof.photos_by', { time: clock(task.proof_by) }) : ''];
		parts.push(
			task.status === 'open'
				? t('proof.not_finished')
				: task.done_by_name
					? t('todo.done_by', { name: task.done_by_name, time: clock(task.done_at) })
					: t('todo.done')
		);
		return parts.filter(Boolean).join(' · ');
	}

	async function show(item: ProofItem, event: Event) {
		opener = event.currentTarget as HTMLElement;
		viewing = photos.findIndex((p) => p.item.id === item.id);
		await tick();
		closeButton?.focus();
	}

	function hide() {
		viewing = -1;
		opener?.focus();
	}

	function step(by: number) {
		if (photos.length) viewing = (viewing + by + photos.length) % photos.length;
	}

	function onkeydown(event: KeyboardEvent) {
		if (!current) return;
		if (event.key === 'Escape') hide();
		else if (event.key === 'ArrowRight') step(1);
		else if (event.key === 'ArrowLeft') step(-1);
	}

	async function add(task: ProofTask, item: ProofItem, event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		adding[item.id] = true;
		addErrors[item.id] = '';
		const photo = await shrinkPhoto(file);
		const res = await call(
			api.POST('/api/tasks/{id}/photo/', {
				params: { path: { id: task.id }, query: { item: item.id } },
				body: { photo: '' },
				bodySerializer: () => photoForm(photo)
			})
		);
		adding[item.id] = false;
		if (!res.data) {
			addErrors[item.id] = problemText(res);
			return;
		}
		await load();
	}
</script>

<svelte:window {onkeydown} />

<div class="mb-5 flex flex-wrap items-center gap-1.5">
	<button
		type="button"
		class="grid size-11 shrink-0 place-items-center rounded-lg bg-paper text-ink-2 shadow-[inset_0_0_0_1px_var(--color-rule-2)] hover:bg-wash hover:text-ink"
		aria-label={t('proof.prev')}
		onclick={() => (day = shiftDay(day, -1))}
	>
		<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m12 5-5 5 5 5" /></svg>
	</button>
	<label for="proof-day" class="sr-only">{t('proof.day')}</label>
	<input id="proof-day" type="date" class="input min-h-11 w-[10.5rem] tabular" max={today} bind:value={day} />
	<button
		type="button"
		class="grid size-11 shrink-0 place-items-center rounded-lg bg-paper text-ink-2 shadow-[inset_0_0_0_1px_var(--color-rule-2)] enabled:hover:bg-wash enabled:hover:text-ink disabled:opacity-40"
		aria-label={t('proof.next')}
		disabled={day >= today}
		onclick={() => (day = shiftDay(day, 1))}
	>
		<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m8 5 5 5-5 5" /></svg>
	</button>
	{#if day !== today}
		<button type="button" class="min-h-11 rounded-lg px-3 text-sm font-bold text-accent-txt hover:bg-paper" onclick={() => (day = today)}>{t('proof.today')}</button>
	{/if}
	{#if loading && data}<span class="ml-1 size-4 animate-spin rounded-full border-2 border-slate border-r-transparent" aria-hidden="true"></span>{/if}
</div>

{#if error}
	<Notice kind="danger">{error} <button class="font-semibold underline" onclick={load}>{t('common.retry')}</button></Notice>
{:else if !data}
	<p class="text-slate">{t('common.loading')}</p>
{:else if !data.tasks.length}
	<div class="rounded-2xl bg-paper p-8 text-center ring-1 ring-rule">
		<p class="font-semibold">{t('proof.none')}</p>
		<p class="mx-auto mt-1 max-w-md text-sm text-slate">{t('proof.none_hint')}</p>
	</div>
{:else}
	<ul class="mb-5 flex flex-wrap gap-2" aria-label={dayLabel(day)}>
		{#each STATES as s (s)}
			{#if data.totals[s]}
				<li class="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm font-bold {BADGE[s]}">
					{t(`proof.state.${s}`)}<span class="tabular">{data.totals[s]}</span>
				</li>
			{/if}
		{/each}
	</ul>

	<div class="grid gap-4 transition-opacity xl:grid-cols-2 xl:items-start {loading ? 'opacity-60' : ''}">
		{#each data.tasks as task (task.id)}
			<section class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="proof-{task.id}">
				<div class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5">
					<h3 id="proof-{task.id}" class="text-lg font-bold">{task.title}</h3>
					<p class="text-sm text-slate">{meta(task)}</p>
				</div>
				<ul class="mt-3 grid grid-cols-2 gap-x-3 gap-y-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-3">
					{#each task.items as item (item.id)}
						<li class="flex min-w-0 flex-col gap-1.5">
							{#if item.photo_url && !broken[item.id]}
								<button
									type="button"
									class="group block aspect-[4/3] w-full overflow-hidden rounded-xl bg-wash ring-1 ring-rule"
									aria-label={t('proof.open', { item: item.text })}
									onclick={(e) => show(item, e)}
								>
									<img src={item.photo_url} alt="" loading="lazy" class="size-full object-cover transition duration-200 group-hover:scale-[1.03]" onerror={() => (broken[item.id] = true)} />
								</button>
							{:else if item.photo_url}
								<!-- Signed links last 15 minutes; a page left open needs fresh ones. -->
								<button type="button" class="grid aspect-[4/3] w-full place-items-center rounded-xl bg-wash p-2 text-center text-xs font-semibold text-ink-2 ring-1 ring-rule hover:bg-surface" onclick={load}>
									<span>{t('proof.expired')}<br /><span class="text-accent-txt underline">{t('proof.reload')}</span></span>
								</button>
							{:else}
								<div
									class="grid aspect-[4/3] w-full place-items-center rounded-xl border-2 border-dashed p-2 text-center
										{item.state === 'missing' ? 'border-danger/40 bg-danger-100/50 text-danger' : 'border-rule-2 bg-wash text-slate'}"
								>
									<span class="flex flex-col items-center gap-1 text-sm font-semibold">
										<svg viewBox="0 0 24 24" class="size-6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"
											><path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2l1.5-2h6l1.5 2h2A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5v-9Z" /><circle cx="12" cy="13" r="3.5" /></svg
										>
										{#if task.proof_by}{t(item.state === 'missing' ? 'proof.was_due' : 'proof.by', { time: clock(task.proof_by) })}
										{:else}{t(`proof.state.${item.state}`)}{/if}
									</span>
								</div>
							{/if}
							<p class="line-clamp-2 text-sm leading-snug font-semibold">{item.text}</p>
							<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
								<span class="rounded-full px-2 py-0.5 text-xs font-bold {BADGE[item.state]}">{t(`proof.state.${item.state}`)}</span>
								{#if !item.photo_required}<span class="text-xs text-slate">{t('proof.optional')}</span>{/if}
							</div>
							{#if item.photo_url}<p class="text-xs leading-snug text-slate">{who(item)}</p>{/if}
							{#if canAdd && item.state === 'missing'}
								<label
									class="inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-lg bg-paper px-3 text-sm font-semibold shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition focus-within:outline-2 focus-within:outline-ink hover:bg-wash
										{adding[item.id] ? 'pointer-events-none opacity-60' : ''}"
								>
									<input type="file" accept="image/*" capture="environment" class="sr-only" disabled={adding[item.id]} onchange={(e) => add(task, item, e)} />
									{#if adding[item.id]}
										<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{t('cl.photo_uploading')}
									{:else}
										{t('proof.add')}
									{/if}
								</label>
							{/if}
							{#if addErrors[item.id]}<p class="text-xs text-danger" role="alert">{addErrors[item.id]}</p>{/if}
						</li>
					{/each}
				</ul>
			</section>
		{/each}
	</div>
{/if}

{#if current}
	<div class="fixed inset-0 z-50 flex flex-col bg-band text-on-dark" role="dialog" aria-modal="true" aria-label={current.item.text} transition:fade={{ duration: 140 }}>
		<div class="flex items-start gap-3 p-3 sm:p-4">
			<div class="min-w-0 flex-1">
				<p class="leading-snug font-bold">{current.item.text}</p>
				<p class="text-sm text-on-dark-2">
					{current.task.title}{showLocation ? ` · ${current.task.location_name}` : ''} · {who(current.item)}
				</p>
				<span class="mt-1.5 inline-block rounded-full px-2 py-0.5 text-xs font-bold {BADGE[current.item.state]}">{t(`proof.state.${current.item.state}`)}</span>
			</div>
			<button
				bind:this={closeButton}
				type="button"
				class="grid size-11 shrink-0 place-items-center rounded-full text-on-dark hover:bg-on-dark/10"
				aria-label={t('common.close')}
				onclick={hide}
			>
				<svg viewBox="0 0 24 24" class="size-6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg>
			</button>
		</div>
		<div class="relative flex min-h-0 flex-1 items-center justify-center px-3 pb-3 sm:px-16">
			<img src={current.item.photo_url} alt={current.item.text} class="size-full object-contain" />
			{#if photos.length > 1}
				<button
					type="button"
					class="absolute top-1/2 left-2 grid size-11 -translate-y-1/2 place-items-center rounded-full bg-band/70 text-on-dark ring-1 ring-dark-edge hover:bg-band"
					aria-label={t('proof.prev_photo')}
					onclick={() => step(-1)}
				>
					<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m12 5-5 5 5 5" /></svg>
				</button>
				<button
					type="button"
					class="absolute top-1/2 right-2 grid size-11 -translate-y-1/2 place-items-center rounded-full bg-band/70 text-on-dark ring-1 ring-dark-edge hover:bg-band"
					aria-label={t('proof.next_photo')}
					onclick={() => step(1)}
				>
					<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m8 5 5 5-5 5" /></svg>
				</button>
			{/if}
		</div>
		{#if photos.length > 1}<p class="pb-4 text-center text-sm text-on-dark-mute tabular">{t('proof.of_n', { i: viewing + 1, n: photos.length })}</p>{/if}
	</div>
{/if}
