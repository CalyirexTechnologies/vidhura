<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import type { Category } from './catalog.ts';

	type Draft = { name: string; color: string; tax_inclusive: boolean; target: string; is_active: boolean };

	let { categories, onsaved }: { categories: Category[]; onsaved: (message: string) => void } = $props();

	// Calm tile colours for the billing screen.
	const COLOURS = ['#E2A33B', '#D8664F', '#C9577E', '#8C6BC8', '#4F7FD1', '#2F9BA8', '#4E9A62', '#8A8580'];
	const canCost = $derived(app.can('catalog.cost.view'));

	let open = $state(false);
	let editing = $state<Category | null>(null);
	let draft = $state<Draft>({ name: '', color: '', tax_inclusive: true, target: '', is_active: true });
	let fields = $state<FieldErrors>({});
	let formError = $state('');
	let busy = $state(false);

	export function start(c: Category | null) {
		editing = c;
		draft = c
			? {
					name: c.name,
					color: c.color ?? '',
					tax_inclusive: c.tax_inclusive ?? true,
					target: c.cost_target_pct === null || c.cost_target_pct === undefined ? '' : String(c.cost_target_pct),
					is_active: c.is_active ?? true
				}
			: { name: '', color: '', tax_inclusive: true, target: '', is_active: true };
		fields = {};
		formError = '';
		open = true;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const name = draft.name.trim();
		const target = editing;
		const errors: FieldErrors = {};
		if (categories.some((c) => c.id !== target?.id && c.name.trim().toLowerCase() === name.toLowerCase())) {
			errors.name = t('catalog.cat.duplicate');
		}
		let pct: number | null = null;
		if (canCost && draft.target.trim()) {
			pct = /^\d{1,3}$/.test(draft.target.trim()) ? Number(draft.target.trim()) : NaN;
			if (!(pct >= 1 && pct <= 100)) errors.cost_target_pct = t('catalog.cat.target_bad');
		}
		if (Object.keys(errors).length) {
			fields = errors;
			return;
		}

		const body = {
			name,
			color: draft.color,
			tax_inclusive: draft.tax_inclusive,
			is_active: draft.is_active,
			// Only roles that see costs set the target; others leave it as it is.
			...(canCost ? { cost_target_pct: pct } : {})
		};
		busy = true;
		const res = target
			? await api.PATCH('/api/catalog/categories/{id}/', { params: { path: { id: target.id } }, body }).catch(() => null)
			: await api
					.POST('/api/catalog/categories/', { body: { ...body, position: Math.max(0, ...categories.map((c) => (c.position ?? 0) + 1)) } })
					.catch(() => null);
		busy = false;
		const status = res?.response.status;
		if (!res?.data) {
			const parsed = readError(res?.error);
			fields = parsed.fields;
			formError =
				status === 403
					? t('catalog.not_allowed')
					: parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		open = false;
		onsaved(t(target ? 'catalog.saved' : 'catalog.added', { name: res.data.name }));
	}
</script>

<Sheet bind:open title={editing ? t('catalog.cat.edit') : t('catalog.cat.add')}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if formError}<Notice kind="danger">{formError}</Notice>{/if}
		<Field id="cat-name" label={t('catalog.cat.name')} error={fields.name}>
			<input id="cat-name" class="input" maxlength="80" bind:value={draft.name} aria-invalid={fields.name ? 'true' : undefined} required />
		</Field>
		<fieldset>
			<legend class="mb-2 text-sm font-semibold text-ink-2">{t('catalog.cat.colour')}</legend>
			<div class="flex flex-wrap gap-2">
				<button
					type="button"
					aria-pressed={!draft.color}
					aria-label={t('catalog.cat.no_colour')}
					title={t('catalog.cat.no_colour')}
					onclick={() => (draft.color = '')}
					class="grid size-9 place-items-center rounded-full bg-paper text-slate ring-1 ring-rule-2 {!draft.color ? 'outline-2 outline-offset-2 outline-ink' : ''}"
				>
					<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.75" aria-hidden="true"><path d="M5 15 15 5" /></svg>
				</button>
				{#each COLOURS as colour, i (colour)}
					<button
						type="button"
						aria-pressed={draft.color.toLowerCase() === colour.toLowerCase()}
						aria-label={t('catalog.cat.colour_n', { n: i + 1 })}
						onclick={() => (draft.color = colour)}
						class="size-9 rounded-full {draft.color.toLowerCase() === colour.toLowerCase() ? 'outline-2 outline-offset-2 outline-ink' : ''}"
						style:background-color={colour}
					></button>
				{/each}
			</div>
			{#if fields.color}<p class="mt-1 text-sm text-danger" role="alert">{fields.color}</p>{/if}
		</fieldset>
		{#if canCost}
			<Field id="cat-target" label={t('catalog.cat.target')} optional={t('common.optional')} hint={t('catalog.cat.target_hint')} error={fields.cost_target_pct}>
				<div class="flex items-center gap-2">
					<input
						id="cat-target"
						class="input w-24 tabular"
						inputmode="numeric"
						maxlength="3"
						autocomplete="off"
						bind:value={draft.target}
						aria-invalid={fields.cost_target_pct ? 'true' : undefined}
					/>
					<span class="font-semibold text-slate" aria-hidden="true">%</span>
				</div>
			</Field>
		{/if}
		<label class="flex items-center gap-2 text-sm font-semibold">
			<input type="checkbox" class="size-4 accent-ink" bind:checked={draft.tax_inclusive} />
			{t('catalog.cat.inclusive')}
		</label>
		<label class="flex items-center gap-2 text-sm font-semibold">
			<input type="checkbox" class="size-4 accent-ink" bind:checked={draft.is_active} />
			{t('catalog.cat.active')}
		</label>
		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{t('common.save')}</Button>
		</div>
	</form>
</Sheet>
