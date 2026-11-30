<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { kindLabel, placeName, WIDE, type Card, type Options } from './drafts.svelte.ts';
	import Control from './Control.svelte';
	import LinesEditor from './LinesEditor.svelte';

	// One draft Vidhura prepared: what it is, what to check, and its form. Approve saves it for real; Discard drops it.
	// `place` keeps ids apart when the same draft shows twice (in the chat and in the Waiting sheet).
	let { card, options, place = 'c' }: { card: Card; options: Options; place?: string } = $props();

	const d = $derived(card.draft);
	const base = $derived(`${place}${d.id.slice(0, 8)}`);
	const fields = $derived(card.kind?.fields ?? []);
	const busy = $derived(!!card.busy);
	const title = $derived(card.title);
	const kindName = $derived(kindLabel(d.kind, d.kind_label));
	const isImage = $derived(/\.(png|jpe?g|webp|gif|heic)$/i.test(d.source_name ?? '') || /\.(png|jpe?g|webp)(\?|$)/i.test(d.file_url));
	const source = $derived(
		d.source === 'voice'
			? t('add.source.voice')
			: d.source === 'chat'
				? t('add.source.chat')
				: d.source === 'file'
					? d.source_name
						? t('add.source.file', { name: d.source_name })
						: t('add.source.file_plain')
					: t('add.source.text')
	);
	let showFile = $state(false);
	const save = () => card.save();
</script>

<li id="{place}-draft-{d.id}" class="scroll-mt-24 rounded-2xl bg-paper ring-1 {d.status === 'discarded' ? 'ring-rule opacity-80' : d.status === 'saved' ? 'ring-success/30' : card.problem ? 'ring-danger/30' : 'ring-rule'}">
	{#if d.status === 'discarded'}
		<p class="px-3 py-2.5 text-sm text-slate sm:px-4">
			<span class="font-semibold [overflow-wrap:anywhere]">{title}</span> · {t('add.discarded_short')}
		</p>
	{:else if d.status === 'saved'}
		<div class="flex items-center gap-3 p-3 sm:p-4">
			<span class="grid size-9 shrink-0 place-items-center rounded-full bg-success-100 text-success" aria-hidden="true">
				<svg viewBox="0 0 20 20" class="size-5" fill="currentColor"><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.58l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg>
			</span>
			<div class="min-w-0 flex-1">
				<p class="font-bold [overflow-wrap:anywhere]">{title}</p>
				<p class="text-sm font-semibold text-success">{t('add.saved_to', { place: placeName(d.kind) })}</p>
			</div>
			{#if d.href}
				<a href={d.href} class="inline-flex min-h-11 shrink-0 items-center gap-1 rounded-lg px-3 text-sm font-bold text-ink ring-1 ring-rule-2 hover:bg-wash">
					{t('add.open')}
					<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.27 5.27a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg>
				</a>
			{/if}
		</div>
	{:else}
		<!-- Not a <form>: Enter in a field must not approve the draft by accident. -->
		<div class="flex flex-col gap-4 p-3 sm:p-5">
			<div class="flex items-start gap-3">
				<div class="min-w-0 flex-1">
					<p class="mb-1.5 flex flex-wrap items-center gap-1.5">
						<span class="rounded-md bg-ink px-2 py-0.5 text-xs font-bold text-paper">{kindName}</span>
						<span class="rounded-md bg-surface px-2 py-0.5 text-xs font-semibold text-ink-2 [overflow-wrap:anywhere]">{source}</span>
						{#if card.saving}
							<span class="text-xs text-slate" role="status">{t('add.saving')}</span>
						{/if}
					</p>
					<h4 class="text-lg leading-snug font-extrabold [overflow-wrap:anywhere]">{title}</h4>
				</div>
				{#if d.file_url && isImage}
					<a href={d.file_url} target="_blank" rel="noopener" class="hidden shrink-0 sm:block" title={t('add.see_file')}>
						<img src={d.file_url} alt={t('add.file_alt')} class="size-16 rounded-xl bg-wash object-cover ring-1 ring-rule" />
					</a>
				{/if}
			</div>

			{#if d.note}
				<p class="rounded-xl bg-warning-100 px-3 py-2.5 text-sm leading-relaxed text-ink ring-1 ring-warning/15">
					<strong class="font-extrabold text-warning">{t('add.check')}</strong>
					{d.note}
				</p>
			{/if}

			{#if d.file_url}
				<div>
					{#if isImage}
						<button type="button" class="inline-flex min-h-11 items-center text-sm font-bold text-ink-2 underline decoration-rule-2 underline-offset-4 hover:decoration-ink" aria-expanded={showFile} onclick={() => (showFile = !showFile)}>
							{showFile ? t('add.hide_file') : t('add.see_file')}
						</button>
						{#if showFile}
							<a href={d.file_url} target="_blank" rel="noopener" class="mt-1 block">
								<img src={d.file_url} alt={t('add.file_alt')} class="max-h-[70vh] w-full rounded-xl bg-wash object-contain ring-1 ring-rule" />
							</a>
						{/if}
					{:else}
						<a href={d.file_url} target="_blank" rel="noopener" class="inline-flex min-h-11 items-center text-sm font-bold text-ink-2 underline decoration-rule-2 underline-offset-4 hover:decoration-ink">{t('add.see_file')}</a>
					{/if}
				</div>
			{/if}

			{#if !card.allowed}
				<Notice kind="info">
					<span class="block font-bold">{t('add.ask_manager')}</span>
					{t('add.ask_manager_hint', { kind: kindName.toLowerCase() })}
				</Notice>
			{/if}

			<div class="grid gap-x-3 gap-y-4 sm:grid-cols-2">
				{#each fields as f (f.key)}
					{@const id = `${base}-${f.key}`}
					{@const err = card.errors[f.key] ?? ''}
					{#if f.type === 'lines'}
						<LinesEditor {card} spec={f} {options} base={id} disabled={busy} />
					{:else if f.type === 'bool'}
						<div class="flex flex-col gap-1.5 self-end">
							<label class="flex min-h-11 cursor-pointer items-center gap-3 rounded-xl bg-wash px-3 py-2.5 ring-1 ring-rule">
								<input
									type="checkbox"
									class="size-5 shrink-0 accent-ink"
									disabled={busy}
									bind:checked={card.flags[f.key]}
									onchange={() => {
										card.touch(f.key);
										save();
									}}
								/>
								<span class="text-sm font-semibold text-ink-2">{f.label}</span>
							</label>
							{#if err}<p class="text-sm text-danger" role="alert">{err}</p>{/if}
						</div>
					{:else}
						<div class="flex min-w-0 flex-col gap-1.5 {WIDE.has(f.key) ? 'sm:col-span-2' : ''}">
							<label for={id} class="text-sm font-semibold text-ink-2">
								{f.label}{#if f.required}<span class="text-accent" aria-hidden="true"> *</span><span class="sr-only"> ({t('add.required')})</span>{/if}
							</label>
							<Control {id} spec={f} bind:value={card.text[f.key]} {options} invalid={!!err} disabled={busy} onedit={() => card.touch(f.key)} oncommit={save} />
							{#if err}
								<p class="flex items-start gap-1.5 text-sm text-danger" role="alert">
									<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
										><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg
									>
									{err}
								</p>
							{/if}
						</div>
					{/if}
				{/each}
			</div>

			{#if card.problem}<Notice kind="danger">{card.problem}</Notice>{/if}

			<div class="flex flex-wrap-reverse items-center justify-between gap-2">
				<Button variant="ghost" class="min-h-11" loading={card.busy === 'discard'} disabled={busy} onclick={() => card.discard()}>{t('add.discard')}</Button>
				{#if card.allowed}
					<Button class="min-h-12 flex-1 sm:flex-none sm:px-6" loading={card.busy === 'approve'} disabled={busy} onclick={() => card.approve()}>{t('add.approve')}</Button>
				{/if}
			</div>
		</div>
	{/if}
</li>
