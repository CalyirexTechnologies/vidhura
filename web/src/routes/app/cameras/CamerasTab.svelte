<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import AudienceBadge from './AudienceBadge.svelte';
	import CameraSheet from './CameraSheet.svelte';
	import LoadError from './LoadError.svelte';
	import TestBadge from './TestBadge.svelte';
	import { ago, areaLabel, creditsText, everyLabel, isTestCamera, ruleCount, type Camera } from './cameras.ts';

	// Set up cameras (managers): any CCTV, phone or shared screen that sends frames from this page.
	let {
		cameras,
		loading,
		error,
		adding = $bindable(false),
		onreload,
		onsaved
	}: { cameras: Camera[]; loading: boolean; error: string; adding?: boolean; onreload: () => void; onsaved: (camera: Camera) => void } = $props();

	let editing = $state<Camera | null>(null);
	let sheetOpen = $state(false);

	function edit(camera: Camera | null) {
		editing = camera;
		sheetOpen = true;
	}

	// "Add a camera" from another tab opens the sheet here.
	$effect(() => {
		if (adding) {
			adding = false;
			edit(null);
		}
	});
</script>

<div class="mb-4 flex flex-wrap items-center justify-between gap-3">
	<p class="max-w-xl text-sm text-slate">{t('cam.list.intro')}</p>
	<Button onclick={() => edit(null)}>{t('cam.add')}</Button>
</div>

{#if error}<div class="mb-4"><LoadError message={error} onretry={onreload} /></div>{/if}

{#if loading && !cameras.length}
	<div class="flex flex-col gap-2" aria-busy="true" aria-label={t('common.loading')}>
		{#each [0, 1] as i (i)}<div class="h-20 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
	</div>
{:else if !cameras.length && !error}
	<p class="rounded-2xl bg-paper p-6 text-slate ring-1 ring-rule">{t('cam.list.empty')}</p>
{:else}
	<ul class="grid gap-2 xl:grid-cols-2">
		{#each cameras as camera (camera.id)}
			<li>
				<button type="button" class="flex w-full items-start justify-between gap-3 rounded-2xl bg-paper p-4 text-left ring-1 ring-rule transition hover:ring-rule-2" onclick={() => edit(camera)}>
					<span class="min-w-0">
						<span class="flex flex-wrap items-center gap-2">
							<span class="font-extrabold">{camera.name}</span>
							<AudienceBadge audience={camera.audience ?? 'managers'} />
							{#if isTestCamera(camera)}<TestBadge small />{/if}
							{#if camera.is_active === false}<span class="rounded-full bg-surface px-2 py-0.5 text-xs font-bold text-slate">{t('cam.list.off')}</span>{/if}
						</span>
						<span class="mt-0.5 block text-sm text-slate">{camera.location_name} · {areaLabel(camera.area ?? 'tables')} · {everyLabel(camera.check_every_sec ?? 300)}{camera.credits_per_hour ? ` · ${t('cam.live.cost', { credits: creditsText(camera.credits_per_hour) })}` : ''}</span>
						{#if ruleCount(camera)}<span class="mt-1 block text-sm text-ink-2">{t('cam.live.rules_n', { n: String(ruleCount(camera)) })}{camera.has_test_video ? ` · ${t('cam.video.ready')}` : ''}</span>{/if}
						<span class="mt-1 block text-xs text-slate">{camera.last_checked_at ? t('cam.tiles.checked', { ago: ago(camera.last_checked_at) }) : t('cam.tiles.never')}</span>
					</span>
					<span class="shrink-0 rounded-lg px-2 py-1 text-sm font-bold text-accent-txt">{t('common.edit')}</span>
				</button>
			</li>
		{/each}
	</ul>
{/if}

<CameraSheet bind:open={sheetOpen} camera={editing} {onsaved} />
