<script lang="ts">
	import { formatNumber } from '#lib/format.ts';
	import { tFirst, t } from '#lib/i18n/index.svelte.ts';
	import { readLocal, writeLocal, type Step } from './types.ts';

	// The first-week checklist. Hidden once every step is done; folding it is remembered on this device.
	let { steps }: { steps: Step[] } = $props();

	const STORE = 'eq.home.start_folded';
	let open = $state(readLocal(STORE) !== '1');

	const done = $derived(steps.filter((s) => s.done).length);

	function toggle() {
		open = !open;
		writeLocal(STORE, open ? '0' : '1');
	}
</script>

{#if steps.length && done < steps.length}
	<section class="mb-8 rounded-2xl bg-paper ring-1 ring-rule" aria-labelledby="home-start">
		<button class="flex w-full items-center gap-4 p-5 text-left" aria-expanded={open} aria-controls="home-start-steps" onclick={toggle}>
			<span class="min-w-0 flex-1">
				<span id="home-start" class="block text-lg font-extrabold">{t('home.start.title')}</span>
				<span class="mt-0.5 block text-sm text-slate">{t('home.start.progress', { done: formatNumber(done), total: formatNumber(steps.length) })}</span>
				<span class="mt-2 block h-2 max-w-60 rounded-full bg-surface" aria-hidden="true"
					><span class="block h-2 rounded-full bg-success" style="width: {(done / steps.length) * 100}%"></span></span
				>
			</span>
			<svg viewBox="0 0 20 20" class="size-5 shrink-0 text-slate transition {open ? 'rotate-180' : ''}" fill="currentColor" aria-hidden="true"
				><path d="M4.2 7.2a.75.75 0 0 1 1.06 0L10 11.94l4.74-4.74a.75.75 0 1 1 1.06 1.06l-5.27 5.27a.75.75 0 0 1-1.06 0L4.2 8.26a.75.75 0 0 1 0-1.06Z" /></svg
			>
		</button>
		{#if open}
			<ol id="home-start-steps" class="grid gap-2 px-5 pb-5 sm:grid-cols-2">
				{#each steps as step (step.key)}
					{@const title = tFirst([`home.start.${step.key}`], step.title)}
					<li>
						{#if step.done}
							<p class="flex items-center gap-3 rounded-xl px-4 py-3 text-slate">
								<svg viewBox="0 0 20 20" class="size-5 shrink-0 text-success" fill="currentColor" aria-hidden="true"
									><path
										d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z"
									/></svg
								>
								<span class="min-w-0">{title}<span class="sr-only"> ({t('home.start.done')})</span></span>
							</p>
						{:else}
							<a href={step.href} class="flex items-center gap-3 rounded-xl bg-wash px-4 py-3 font-semibold transition hover:bg-surface">
								<span class="size-5 shrink-0 rounded-full ring-2 ring-rule-2 ring-inset" aria-hidden="true"></span>
								<span class="min-w-0 flex-1">{title}</span>
								<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
									><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
								>
							</a>
						{/if}
					</li>
				{/each}
			</ol>
		{/if}
	</section>
{/if}
