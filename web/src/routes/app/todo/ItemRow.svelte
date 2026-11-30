<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import { clock, closeToDeadline, needs, needsMinus, numericReading, outside, safeRange, type Proof, type Row } from './todo.ts';

	// One step of a checklist, built for a thumb: tap the row to tick it, type a reading on the number pad, take a
	// photo, or say something was wrong. Changes go up through onchange; the sheet saves them a moment later.
	let {
		row = $bindable(),
		index,
		editable,
		missing = false,
		uploading = false,
		photoError = '',
		proof = null,
		canAddLate = false,
		onchange,
		onphoto
	}: {
		row: Row;
		index: number;
		editable: boolean;
		missing?: boolean;
		uploading?: boolean;
		photoError?: string;
		/** The list's photo deadline, when it has one. */
		proof?: Proof | null;
		/** Owners and managers may add a proof photo after the deadline. */
		canAddLate?: boolean;
		onchange: () => void;
		onphoto: (file: File) => void;
	} = $props();

	let helpOpen = $state(false);
	let brokenPhoto = $state('');
	let hint = $state('');
	let readingInput = $state<HTMLInputElement | null>(null);
	let noteInput = $state<HTMLTextAreaElement | null>(null);

	const off = $derived(outside(row));
	const problem = $derived(!!off || row.reported);
	const range = $derived(row.reading_label ? safeRange(row) : '');
	const still = $derived(needs(row));
	const id = $derived(`item-${row.id}`);
	/** Past the photo deadline, a worker can no longer add or retake this step's proof photo. */
	const lockedOut = $derived(row.photo_required && !!proof?.closed && !canAddLate);
	const lateNow = $derived(row.photo_required && !!proof?.closed && canAddLate);

	/** Ticks itself once the reading and photo are in; unticks if the reading is wiped. */
	function settle() {
		const n = needs(row);
		if (!n.reading && !n.photo && (row.reading_label || row.photo_required)) row.done = true;
		if (n.reading && row.done) row.done = false;
	}

	function toggle() {
		if (!editable) return;
		hint = '';
		if (!row.done) {
			const n = needs(row);
			if (n.reading) {
				hint = t('cl.hint.reading_first');
				readingInput?.focus();
				return;
			}
			if (n.photo) {
				// Past the photo time the row already says so; no second message.
				if (!lockedOut) hint = t('cl.hint.photo_first');
				return;
			}
		}
		row.done = !row.done;
		onchange();
	}

	function onReading(event: Event) {
		row.reading = (event.currentTarget as HTMLInputElement).value;
		hint = '';
		settle();
		onchange();
	}

	function flipSign() {
		const v = row.reading.trim();
		row.reading = v.startsWith('-') ? v.slice(1) : `-${v}`;
		settle();
		onchange();
		readingInput?.focus();
	}

	function report(on: boolean) {
		row.reported = on;
		if (!on && !off) row.action = '';
		onchange();
		if (on) queueMicrotask(() => noteInput?.focus());
	}

	function pick(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (file) {
			hint = '';
			onphoto(file);
		}
	}

	const ring = $derived(problem ? 'bg-danger-100/50 ring-danger/50' : missing ? 'bg-paper ring-2 ring-danger' : row.done ? 'bg-paper ring-rule' : 'bg-paper ring-rule-2');
</script>

<li class="rounded-2xl p-2 ring-1 transition {ring}" id={id} data-missing={missing || undefined}>
	<button
		type="button"
		onclick={toggle}
		disabled={!editable}
		aria-pressed={row.done}
		class="flex min-h-12 w-full items-start gap-3 rounded-xl p-2 text-left transition enabled:hover:bg-ink/[0.03] disabled:cursor-default"
	>
		<span
			class="mt-0.5 grid size-7 shrink-0 place-items-center rounded-full ring-2 transition
				{row.done ? (problem ? 'bg-danger text-paper ring-danger' : 'bg-success text-paper ring-success') : 'bg-paper ring-rule-2'}"
			aria-hidden="true"
		>
			{#if row.done}
				<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"
					><path d="m5 10.5 3.2 3.2L15 7" /></svg
				>
			{/if}
		</span>
		<span class="min-w-0 flex-1">
			<span class="sr-only">{index + 1}.</span>
			<span class="text-[1.0625rem] leading-snug font-semibold {row.done && !problem ? 'text-ink-2' : ''}">{row.text}</span>
			{#if row.critical}
				<span class="ml-1 inline-flex translate-y-[-1px] items-center gap-1 rounded-full bg-danger-100 px-2 py-0.5 align-middle text-[0.6875rem] font-bold tracking-wide text-danger uppercase">
					<svg viewBox="0 0 20 20" class="size-3" fill="currentColor" aria-hidden="true"
						><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
					>{t('cl.critical')}
				</span>
			{/if}
			{#if row.done && !editable && row.reading}<span class="sr-only">{row.reading_label}: {row.reading}</span>{/if}
		</span>
	</button>

	<div class="flex flex-col gap-3 pr-2 pb-1 pl-12">
		{#if row.help_text}
			<div>
				<button
					type="button"
					class="-ml-1 inline-flex min-h-11 items-center gap-1 rounded-lg px-1 text-sm font-semibold text-ink-2 hover:text-ink"
					aria-expanded={helpOpen}
					aria-controls="{id}-help"
					onclick={() => (helpOpen = !helpOpen)}
				>
					<svg viewBox="0 0 20 20" class="size-4 transition {helpOpen ? 'rotate-90' : ''}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"
						><path d="m8 5 5 5-5 5" /></svg
					>
					{t('cl.how_to')}
				</button>
				{#if helpOpen}<p id="{id}-help" class="mt-1 rounded-lg bg-wash px-3 py-2 text-sm leading-relaxed text-ink-2">{row.help_text}</p>{/if}
			</div>
		{/if}

		{#if row.reading_label}
			<div>
				<label for="{id}-reading" class="text-sm font-semibold text-ink-2">{row.reading_label}</label>
				<div class="mt-1 flex items-stretch gap-2">
					{#if editable && needsMinus(row)}
						<button
							type="button"
							class="grid min-h-12 w-12 shrink-0 place-items-center rounded-lg bg-paper text-xl font-bold shadow-[inset_0_0_0_1px_var(--color-rule-2)] hover:bg-wash"
							aria-label={t('cl.minus')}
							onclick={flipSign}>−</button
						>
					{/if}
					<input
						bind:this={readingInput}
						id="{id}-reading"
						class="input min-h-12 max-w-[11rem] text-lg font-semibold tabular"
						inputmode={numericReading(row) ? 'decimal' : 'text'}
						enterkeyhint="done"
						autocomplete="off"
						value={row.reading}
						oninput={onReading}
						disabled={!editable}
						aria-invalid={off ? 'true' : undefined}
						aria-describedby={range ? `${id}-range` : undefined}
					/>
				</div>
				{#if range}<p id="{id}-range" class="mt-1 text-sm text-slate">{range}</p>{/if}
			</div>
		{/if}

		{#if off}
			<p class="flex items-start gap-1.5 text-sm font-semibold text-danger" role="alert">
				<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
					><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
				>
				{off.shown}
			</p>
		{/if}

		{#if problem}
			<div class="flex flex-col gap-1.5">
				<label for="{id}-note" class="text-sm font-semibold text-ink-2">{off ? t('cl.what_did_you_do') : t('cl.whats_wrong')}</label>
				{#if editable}
					<textarea
						bind:this={noteInput}
						id="{id}-note"
						class="input"
						rows="2"
						maxlength="140"
						placeholder={off ? t('cl.what_did_you_do_eg') : t('cl.whats_wrong_eg')}
						bind:value={row.action}
						oninput={onchange}
					></textarea>
				{:else}
					<p id="{id}-note" class="text-sm text-ink-2">{row.action || '—'}</p>
				{/if}
				{#if row.critical && editable}<p class="text-sm text-danger">{t('cl.critical_told')}</p>{/if}
			</div>
		{/if}

		{#if row.photo_required || problem || row.photo_url}
			<div class="flex flex-wrap items-center gap-3">
				{#if row.photo_url && brokenPhoto !== row.photo_url}
					<a href={row.photo_url} target="_blank" rel="noopener" class="shrink-0" aria-label={t('cl.photo_open', { item: row.text })}>
						<img src={row.photo_url} alt="" class="size-16 rounded-lg object-cover ring-1 ring-rule" onerror={() => (brokenPhoto = row.photo_url)} />
					</a>
					{#if row.photo_late || row.photo_by_name}
						<span class="text-sm {row.photo_late ? 'font-semibold text-info' : 'text-slate'}">
							{row.photo_late ? t('proof.added_later_by', { name: row.photo_by_name || '—' }) : t('proof.taken_by', { name: row.photo_by_name, time: clock(row.photo_at) })}
						</span>
					{/if}
				{:else if row.photo_url}
					<!-- The photo is saved but can't be shown here (the link may have run out): say so instead of a broken image. -->
					<span class="grid size-16 shrink-0 place-items-center rounded-lg bg-wash px-1 text-center text-[0.6875rem] leading-tight font-semibold text-ink-2 ring-1 ring-rule">
						<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
							><path d="m5 10.5 3.2 3.2L15 7" /></svg
						>
						{t('cl.photo_saved')}
					</span>
				{/if}
				{#if editable && lockedOut}
					{#if !row.photo_url}
						<p class="flex items-start gap-1.5 text-sm font-semibold text-danger" role="status">
							<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"
								><circle cx="10" cy="10" r="7.25" /><path d="M10 6v4.25l2.75 1.75" /></svg
							>
							{t('proof.closed_worker', { time: proof?.by ?? '' })}
						</p>
					{/if}
				{:else if editable}
					<label
						class="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg bg-paper px-4 text-sm font-semibold shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition focus-within:outline-2 focus-within:outline-ink hover:bg-wash
							{uploading ? 'pointer-events-none opacity-60' : ''}"
					>
						<input type="file" accept="image/*" capture="environment" class="sr-only" onchange={pick} disabled={uploading} />
						{#if uploading}
							<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
							{t('cl.photo_uploading')}
						{:else}
							<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"
								><path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2l1.5-2h6l1.5 2h2A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5v-9Z" /><circle cx="12" cy="13" r="3.5" /></svg
							>
							{row.photo_url ? t('cl.photo_retake') : row.photo_required ? t('cl.photo_take') : t('cl.photo_add')}
						{/if}
					</label>
					{#if row.photo_required && !row.photo_url && !uploading}
						{#if proof && !proof.closed}
							<span class="text-sm {closeToDeadline(proof) ? 'font-semibold text-warning' : 'text-slate'}">
								{t('proof.by', { time: proof.by })}{closeToDeadline(proof) ? ` · ${t('proof.min_left', { n: proof.minutesLeft ?? 0 })}` : ''}
							</span>
						{:else if !lateNow}
							<span class="text-sm text-slate">{t('cl.photo_needed')}</span>
						{/if}
					{/if}
				{/if}
			</div>
			{#if editable && lateNow && !row.photo_url}<p class="text-sm text-info">{t('proof.closed_manager', { time: proof?.by ?? '' })}</p>{/if}
			{#if photoError}<p class="text-sm text-danger" role="alert">{photoError}</p>{/if}
		{/if}

		{#if hint}<p class="text-sm font-semibold text-warning" role="status">{hint}</p>{/if}

		{#if missing && editable}
			<p class="text-sm font-semibold text-danger">
				{still.reading ? t('cl.missing.reading') : still.photo ? t('cl.missing.photo') : still.tick ? t('cl.missing.tick') : ''}
			</p>
		{/if}

		{#if editable}
			<div class="-mt-1 flex justify-end">
				{#if row.reported}
					<button type="button" class="min-h-11 rounded-lg px-2 text-sm font-semibold text-slate hover:text-ink" onclick={() => report(false)}>{t('cl.unreport')}</button>
				{:else if !off}
					<button type="button" class="inline-flex min-h-11 items-center gap-1.5 rounded-lg px-2 text-sm font-semibold text-slate hover:text-danger" onclick={() => report(true)}>
						<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
							><path d="M5 17V4m0 0h8.5l-1.5 3 1.5 3H5" /></svg
						>
						{t('cl.report')}
					</button>
				{/if}
			</div>
		{/if}
	</div>
</li>
