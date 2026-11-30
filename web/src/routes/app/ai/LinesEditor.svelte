<script lang="ts">
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import { readNumber, type Card, type Options, type Spec } from './drafts.svelte.ts';
	import Control from './Control.svelte';

	// The lines of a purchase: each one a stock item, quantity, amount and GST. Lines can be added and removed.
	let { card, spec, options, base, disabled = false }: { card: Card; spec: Spec; options: Options; base: string; disabled?: boolean } = $props();

	const sub = $derived(spec.sub ?? []);
	const rows = $derived(card.lines[spec.key] ?? []);
	const money = (text: string | undefined) => {
		const n = readNumber(text ?? '');
		return n === null || Number.isNaN(n) ? 0 : Math.round(n * 100);
	};
	const total = $derived(
		rows.reduce((s, r) => s + sub.filter((f) => f.type === 'money').reduce((m, f) => m + money(r.text[f.key]), 0), 0)
	);
	const listError = $derived(card.errors[spec.key] ?? '');
	const save = () => card.save();
</script>

<fieldset class="flex min-w-0 flex-col gap-2.5 sm:col-span-2">
	<legend class="mb-1.5 text-sm font-semibold text-ink-2">
		{spec.label}{#if spec.required}<span class="text-accent" aria-hidden="true"> *</span><span class="sr-only"> ({t('add.required')})</span>{/if}
	</legend>
	{#each rows as row, i (row.key)}
		{@const printed = typeof row.extra.printed_name === 'string' ? row.extra.printed_name : ''}
		<div class="rounded-xl bg-wash/70 p-3 ring-1 ring-rule">
			<div class="mb-2 flex items-start justify-between gap-2">
				<p class="min-w-0 pt-1 text-sm font-bold text-ink-2">
					{t('add.line', { n: i + 1 })}
					{#if printed}<span class="block font-normal text-slate [overflow-wrap:anywhere]">{t('add.line_printed', { name: printed })}</span>{/if}
				</p>
				<button
					type="button"
					class="-mt-1 -mr-1 grid size-11 shrink-0 place-items-center rounded-lg text-slate transition hover:bg-danger-100 hover:text-danger disabled:opacity-50"
					aria-label={t('add.remove_line', { n: i + 1 })}
					{disabled}
					onclick={() => card.removeLine(spec, row.key)}
				>
					<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
						><path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" /></svg
					>
				</button>
			</div>
			<div class="grid grid-cols-3 gap-2 sm:grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))]">
				{#each sub as f (f.key)}
					{@const id = `${base}-${row.key}-${f.key}`}
					{@const path = `${spec.key}.${i}.${f.key}`}
					{@const err = card.errors[path] ?? ''}
					<div class="flex min-w-0 flex-col gap-1 {f.type.startsWith('ref:') ? 'col-span-3 sm:col-span-1' : ''}">
						<label for={id} class="truncate text-xs font-semibold text-ink-2">
							{f.label}{#if f.required}<span class="text-accent" aria-hidden="true"> *</span>{/if}
						</label>
						<Control {id} spec={f} bind:value={row.text[f.key]} {options} invalid={!!err} {disabled} compact onedit={() => card.touch(path)} oncommit={save} />
						{#if err}<p class="text-xs text-danger" role="alert">{err}</p>{/if}
					</div>
				{/each}
			</div>
		</div>
	{/each}
	{#if listError}<p class="text-sm text-danger" role="alert">{listError}</p>{/if}
	<div class="flex flex-wrap items-center justify-between gap-2">
		<Button variant="secondary" class="min-h-11" {disabled} onclick={() => card.addLine(spec)}>{t('add.add_line')}</Button>
		{#if rows.length}<p class="text-sm font-bold tabular">{t('add.lines_total', { amount: rupees(total) })}</p>{/if}
	</div>
</fieldset>
