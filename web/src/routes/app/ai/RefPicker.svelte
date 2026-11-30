<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';

	// A searchable pick-list (supplier, category, outlet, role...): type to narrow it, arrow keys or tap to choose.
	// The input shows the chosen name; focusing it clears the text to search, with the chosen name as the placeholder.
	type Choice = { id: string; label: string; hint: string };
	let {
		id,
		value = $bindable(''),
		choices,
		required = false,
		invalid = false,
		disabled = false,
		onchange
	}: {
		id: string;
		value?: string;
		choices: Choice[];
		required?: boolean;
		invalid?: boolean;
		disabled?: boolean;
		onchange?: () => void;
	} = $props();

	let open = $state(false);
	let query = $state('');
	let active = $state(0);
	let listEl = $state<HTMLUListElement>();

	const chosen = $derived(choices.find((c) => c.id === value));
	const NONE: Choice = { id: '', label: '', hint: '' };
	const shown = $derived.by(() => {
		const q = query.trim().toLowerCase();
		const hits = q ? choices.filter((c) => c.label.toLowerCase().includes(q) || c.hint.toLowerCase().includes(q)) : choices;
		const list = hits.slice(0, 60);
		return !required && !q && value ? [NONE, ...list] : list;
	});

	function show() {
		if (disabled) return;
		open = true;
		query = '';
		active = Math.max(0, shown.findIndex((c) => c.id === value));
	}

	function choose(c: Choice) {
		const changed = c.id !== value;
		value = c.id;
		open = false;
		query = '';
		if (changed) onchange?.();
	}

	function onkeydown(e: KeyboardEvent) {
		if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
			e.preventDefault();
			if (!open) return show();
			const n = shown.length;
			if (!n) return;
			active = (active + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
			listEl?.querySelector(`#${CSS.escape(`${id}-o${active}`)}`)?.scrollIntoView({ block: 'nearest' });
		} else if (e.key === 'Enter') {
			if (!open) return;
			e.preventDefault();
			const c = shown[active];
			if (c) choose(c);
		} else if (e.key === 'Escape' && open) {
			e.preventDefault();
			open = false;
			query = '';
		}
	}
</script>

<div class="relative">
	<input
		{id}
		class="input pr-9"
		role="combobox"
		autocomplete="off"
		aria-autocomplete="list"
		aria-expanded={open}
		aria-controls="{id}-list"
		aria-activedescendant={open && shown[active] ? `${id}-o${active}` : undefined}
		aria-invalid={invalid ? 'true' : undefined}
		{disabled}
		placeholder={open ? chosen?.label || t('add.search') : t('add.choose')}
		value={open ? query : (chosen?.label ?? '')}
		onfocus={show}
		onclick={() => !open && show()}
		oninput={(e) => {
			query = e.currentTarget.value;
			open = true;
			active = 0;
		}}
		onblur={() => {
			open = false;
			query = '';
		}}
		{onkeydown}
	/>
	<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 text-slate" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
		><circle cx="8.75" cy="8.75" r="4.75" /><path d="m12.5 12.5 3.75 3.75" /></svg
	>
	{#if open}
		<!-- mousedown would move focus off the input before the tap lands; keep it there -->
		<ul
			bind:this={listEl}
			id="{id}-list"
			role="listbox"
			class="absolute inset-x-0 top-full z-30 mt-1 max-h-64 overflow-y-auto overscroll-contain rounded-xl bg-paper p-1 shadow-xl ring-1 ring-rule"
			onmousedown={(e) => e.preventDefault()}
		>
			{#each shown as c, i (c.id || '__none')}
				<li
					id="{id}-o{i}"
					role="option"
					aria-selected={c.id === value}
					class="flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-lg px-3 py-2 text-sm {i === active ? 'bg-surface' : ''} {c.id === value ? 'font-bold' : ''}"
					onclick={() => choose(c)}
					onmousemove={() => (active = i)}
				>
					<span class="min-w-0 [overflow-wrap:anywhere]">{c.id ? c.label : t('add.none_choice')}</span>
					{#if c.hint}<span class="max-w-[40%] shrink-0 text-right text-xs text-slate">{c.hint}</span>{/if}
				</li>
			{:else}
				<li class="px-3 py-2.5 text-sm text-slate">{choices.length ? t('add.no_match') : t('add.none_yet')}</li>
			{/each}
		</ul>
	{/if}
</div>
