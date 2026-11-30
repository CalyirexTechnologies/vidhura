<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';

	// Where bills come in: tap to choose many photos or PDFs, drag them in, or (on phones) take a photo.
	// Once some bills are on the screen it shrinks to a slim "Add more bills" row.
	let { compact = false, onfiles }: { compact?: boolean; onfiles: (files: File[]) => void } = $props();

	let over = $state(false);
	let depth = 0;

	const hasFiles = (e: DragEvent) => [...(e.dataTransfer?.types ?? [])].includes('Files');

	function take(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const files = [...(input.files ?? [])];
		input.value = '';
		if (files.length) onfiles(files);
	}

	function ondragenter(e: DragEvent) {
		if (!hasFiles(e)) return;
		e.preventDefault();
		depth++;
		over = true;
	}

	function ondragover(e: DragEvent) {
		if (!hasFiles(e)) return;
		e.preventDefault();
		if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
	}

	function ondragleave() {
		depth = Math.max(0, depth - 1);
		if (!depth) over = false;
	}

	function ondrop(e: DragEvent) {
		e.preventDefault();
		e.stopPropagation();
		depth = 0;
		over = false;
		const files = [...(e.dataTransfer?.files ?? [])];
		if (files.length) onfiles(files);
	}
</script>

{#snippet cameraButton(extra: string)}
	<label class="inline-flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-xl bg-paper px-4 text-sm font-bold text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2)] transition hover:bg-wash focus-within:ring-4 focus-within:ring-accent/20 sm:hidden {extra}">
		<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"
			><path d="M7.4 3.5a1 1 0 0 0-.86.5l-.7 1.2H4A2 2 0 0 0 2 7.2v7.3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.2a2 2 0 0 0-2-2h-1.84l-.7-1.2a1 1 0 0 0-.86-.5H7.4ZM10 14a3.2 3.2 0 1 1 0-6.4 3.2 3.2 0 0 1 0 6.4Z" /></svg
		>
		{t('bills.drop.camera')}
		<input type="file" accept="image/*" capture="environment" class="sr-only" onchange={take} />
	</label>
{/snippet}

{#if compact}
	<div class="flex flex-col gap-2 sm:flex-row">
		<label
			class="flex min-h-14 flex-1 cursor-pointer items-center gap-3 rounded-2xl border-2 border-dashed px-4 py-3 transition focus-within:ring-4 focus-within:ring-accent/20 {over
				? 'border-accent bg-accent-100'
				: 'border-rule-2 bg-paper hover:border-ink-2/40 hover:bg-wash'}"
			{ondragenter}
			{ondragover}
			{ondragleave}
			{ondrop}
		>
			<span class="grid size-9 shrink-0 place-items-center rounded-full bg-ink text-paper" aria-hidden="true">
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor"><path d="M10.75 4.75a.75.75 0 0 0-1.5 0v4.5h-4.5a.75.75 0 0 0 0 1.5h4.5v4.5a.75.75 0 0 0 1.5 0v-4.5h4.5a.75.75 0 0 0 0-1.5h-4.5v-4.5Z" /></svg>
			</span>
			<span class="min-w-0">
				<span class="block font-bold">{over ? t('bills.drop.release') : t('bills.drop.more')}</span>
				<span class="hidden text-sm text-slate sm:block">{t('bills.drop.more_hint')}</span>
			</span>
			<input type="file" accept="image/*,application/pdf" multiple class="sr-only" onchange={take} />
		</label>
		{@render cameraButton('')}
	</div>
{:else}
	<div class="flex flex-col gap-2">
		<label
			class="group flex cursor-pointer flex-col items-center gap-3 rounded-3xl border-2 border-dashed px-5 py-9 text-center transition focus-within:ring-4 focus-within:ring-accent/20 sm:py-14 {over
				? 'border-accent bg-accent-100'
				: 'border-rule-2 bg-paper hover:border-ink-2/40'}"
			{ondragenter}
			{ondragover}
			{ondragleave}
			{ondrop}
		>
			<span class="grid size-14 place-items-center rounded-2xl bg-wash text-ink-2 ring-1 ring-rule transition group-hover:bg-surface" aria-hidden="true">
				<svg viewBox="0 0 24 24" class="size-7" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"
					><path d="M7 3.75h7.25l4 4v11.5c0 .55-.45 1-1 1H7c-.55 0-1-.45-1-1V4.75c0-.55.45-1 1-1Z" /><path d="M14 3.75V8h4.25" /><path d="M12.1 17.25v-6M9.6 13.6l2.5-2.5 2.5 2.5" /></svg
				>
			</span>
			<span class="text-lg font-extrabold sm:text-xl">{over ? t('bills.drop.release') : t('bills.drop.title')}</span>
			<span class="max-w-md text-sm leading-relaxed text-slate">{t('bills.drop.hint')}</span>
			<span class="mt-1 inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-ink px-5 text-sm font-bold text-paper shadow-sm transition group-hover:bg-ink-2">
				{t('bills.drop.choose')}
			</span>
			<span class="hidden text-xs text-slate sm:block">{t('bills.drop.or_drag')}</span>
			<input type="file" accept="image/*,application/pdf" multiple class="sr-only" onchange={take} />
		</label>
		{@render cameraButton('w-full')}
	</div>
{/if}
