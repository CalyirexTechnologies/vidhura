<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { ItemDraft } from './checklists.ts';

	// One step of a checklist being edited: what to do, and whether it needs a reading, a photo or how-to words.
	let {
		item = $bindable(),
		index,
		count,
		error = '',
		onmove,
		onremove
	}: { item: ItemDraft; index: number; count: number; error?: string; onmove: (by: number) => void; onremove: () => void } = $props();

	const id = $derived(`step-${item.key}`);
	const toggles = $derived([
		{ key: 'reading', on: item.reading, label: t('cl.edit.t_reading') },
		{ key: 'photo_required', on: item.photo_required, label: t('cl.edit.t_photo') },
		{ key: 'critical', on: item.critical, label: t('cl.critical') },
		{ key: 'help', on: item.help, label: t('cl.edit.t_help') }
	] as const);

	function flip(key: 'reading' | 'photo_required' | 'critical' | 'help') {
		item[key] = !item[key];
		if (key === 'reading' && item.reading) queueMicrotask(() => document.getElementById(`${id}-label`)?.focus());
		if (key === 'help' && item.help) queueMicrotask(() => document.getElementById(`${id}-help`)?.focus());
	}

	const iconBtn = 'grid size-11 shrink-0 place-items-center rounded-lg text-slate transition hover:bg-surface hover:text-ink disabled:opacity-30 disabled:hover:bg-transparent';
</script>

<li class="rounded-xl bg-wash p-3 ring-1 {error ? 'ring-danger' : 'ring-rule'}">
	<div class="flex items-center gap-2">
		<span class="w-5 shrink-0 text-center text-sm font-bold text-slate tabular" aria-hidden="true">{index + 1}</span>
		<input
			id="{id}-text"
			class="input min-h-11"
			bind:value={item.text}
			maxlength="200"
			placeholder={t('cl.edit.step_placeholder')}
			aria-label={t('cl.edit.step_n', { n: index + 1 })}
		/>
		<button type="button" class={iconBtn} aria-label={t('cl.edit.remove_step', { n: index + 1 })} onclick={onremove}>
			<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
				><path d="M5 7h14M10 11v6M14 11v6M6 7l1 12a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-12M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" /></svg
			>
		</button>
	</div>

	<div class="mt-2 flex items-start gap-2 pl-7">
		<div class="flex flex-1 flex-wrap gap-1.5" role="group" aria-label={t('cl.edit.step_extras', { n: index + 1 })}>
			{#each toggles as tg (tg.key)}
				<button
					type="button"
					aria-pressed={tg.on}
					onclick={() => flip(tg.key)}
					class="inline-flex min-h-11 items-center gap-1.5 rounded-full px-3 text-sm font-semibold ring-1 transition
						{tg.on ? (tg.key === 'critical' ? 'bg-danger text-paper ring-danger' : 'bg-ink text-paper ring-ink') : 'bg-paper text-ink-2 ring-rule-2 hover:ring-slate'}"
				>
					{#if tg.on}
						<svg viewBox="0 0 20 20" class="size-3.5" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
							><path d="m5 10.5 3.2 3.2L15 7" /></svg
						>
					{/if}
					{tg.label}
				</button>
			{/each}
		</div>
		<div class="flex shrink-0">
			<button type="button" class={iconBtn} disabled={index === 0} aria-label={t('cl.edit.move_up', { n: index + 1 })} onclick={() => onmove(-1)}>
				<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
					><path d="M10 15V5m-4.5 4.5L10 5l4.5 4.5" /></svg
				>
			</button>
			<button type="button" class={iconBtn} disabled={index === count - 1} aria-label={t('cl.edit.move_down', { n: index + 1 })} onclick={() => onmove(1)}>
				<svg viewBox="0 0 20 20" class="size-5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
					><path d="M10 5v10m-4.5-4.5L10 15l4.5-4.5" /></svg
				>
			</button>
		</div>
	</div>

	{#if item.reading}
		<div class="mt-3 grid grid-cols-2 gap-2 pl-7">
			<div class="col-span-2 flex flex-col gap-1">
				<label for="{id}-label" class="text-sm font-semibold text-ink-2">{t('cl.edit.reading_label')}</label>
				<input id="{id}-label" class="input" bind:value={item.reading_label} maxlength="60" placeholder={t('cl.edit.reading_label_eg')} />
			</div>
			<div class="flex flex-col gap-1">
				<label for="{id}-min" class="text-sm font-semibold text-ink-2">{t('cl.edit.safe_from')}</label>
				<input id="{id}-min" class="input tabular" inputmode="decimal" bind:value={item.reading_min} placeholder="1" autocomplete="off" />
			</div>
			<div class="flex flex-col gap-1">
				<label for="{id}-max" class="text-sm font-semibold text-ink-2">{t('cl.edit.safe_to')}</label>
				<input id="{id}-max" class="input tabular" inputmode="decimal" bind:value={item.reading_max} placeholder="4" autocomplete="off" />
			</div>
			<p class="col-span-2 text-xs text-slate">{t('cl.edit.range_hint')}</p>
		</div>
	{/if}

	{#if item.help}
		<div class="mt-3 flex flex-col gap-1 pl-7">
			<label for="{id}-help" class="text-sm font-semibold text-ink-2">{t('cl.edit.help_label')}</label>
			<textarea id="{id}-help" class="input" rows="2" maxlength="200" bind:value={item.help_text} placeholder={t('cl.edit.help_eg')}></textarea>
		</div>
	{/if}

	{#if item.critical}<p class="mt-2 pl-7 text-xs text-danger">{t('cl.edit.critical_hint')}</p>{/if}
	{#if error}<p class="mt-2 pl-7 text-sm font-semibold text-danger" role="alert">{error}</p>{/if}
</li>
