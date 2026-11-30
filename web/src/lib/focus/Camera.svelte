<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { FocusSession } from './session.svelte.ts';

	// The camera on the Focus screen ("scan this bill"): the live picture, Take, Choose a photo instead, and Close.
	// The photo is read into drafts the same way as adding by photo; nothing is saved until the person says yes.
	let { session }: { session: FocusSession } = $props();

	let video = $state<HTMLVideoElement>();
	let picker = $state<HTMLInputElement>();
	const view = $derived(session.camera);

	$effect(() => {
		const stream = session.cameraStream;
		if (!video) return;
		video.srcObject = stream;
		if (stream) video.play().catch(() => {});
	});

	// The picture as it is now, as a JPEG (what Take and "take it" read).
	$effect(() => {
		session.setGrab(async () => {
			const v = video;
			if (!v || !v.videoWidth) return null;
			const canvas = document.createElement('canvas');
			canvas.width = v.videoWidth;
			canvas.height = v.videoHeight;
			canvas.getContext('2d')?.drawImage(v, 0, 0, canvas.width, canvas.height);
			return new Promise<Blob | null>((resolve) => canvas.toBlob((b) => resolve(b), 'image/jpeg', 0.9));
		});
		return () => session.setGrab(null);
	});

	function chosen(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (file) void session.readPhoto(file, file.name, true);
	}
</script>

{#if view}
	<div class="focus-cam" role="dialog" aria-modal="false" aria-label={t('focus.cam.title')}>
		<article class="fcard w-full max-w-[34rem]">
			<header class="flex items-center gap-3 px-5 pt-4 pb-3">
				<h2 class="fcard-eyebrow min-w-0 flex-1">{t('focus.cam.title')}</h2>
				<button class="focus-icon-btn shrink-0" onclick={() => session.closeCamera()} aria-label={t('focus.cam.close')} title={t('focus.cam.close')}>
					<svg viewBox="0 0 24 24" class="size-[1.05rem]" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"
						><path d="M7 7l10 10M17 7 7 17" /></svg
					>
				</button>
			</header>
			<div class="px-5 pb-5">
				<div class="relative aspect-[4/3] w-full overflow-hidden rounded-2xl bg-black/60 ring-1 ring-white/10">
					<!-- svelte-ignore a11y_media_has_caption -->
					<video bind:this={video} class="size-full object-cover {view.status === 'ready' ? '' : 'opacity-0'}" playsinline muted></video>
					{#if view.status !== 'ready'}
						<div class="absolute inset-0 grid place-items-center px-6 text-center">
							{#if view.status === 'starting' || view.status === 'reading'}
								<p class="flex items-center gap-2 text-sm text-[var(--focus-ink-2)]" role="status">
									<span class="focus-spin" aria-hidden="true"></span>
									{view.status === 'reading' ? t('focus.cam.reading') : t('focus.cam.starting')}
								</p>
							{:else}
								<p class="text-sm leading-snug text-[var(--focus-ink-2)]" role="alert">{view.error || t('focus.cam.blocked')}</p>
							{/if}
						</div>
					{/if}
				</div>
				{#if view.status === 'ready'}
					<p class="mt-3 text-center text-[0.8125rem] text-[var(--focus-mute)]">{t('focus.cam.hint')}</p>
				{/if}
				<div class="mt-3 flex flex-col gap-2 sm:flex-row">
					{#if view.status === 'ready'}
						<button class="focus-yes flex-1" onclick={() => session.snap()}>{t('focus.cam.take')}</button>
					{:else if view.status === 'failed'}
						<button class="focus-yes flex-1" onclick={() => session.openCamera()}>{t('focus.cam.again')}</button>
					{/if}
					{#if view.status !== 'reading'}
						<button class="focus-no flex-1" onclick={() => picker?.click()}>{t('focus.cam.pick')}</button>
					{/if}
				</div>
				<input bind:this={picker} type="file" accept="image/*,application/pdf" class="sr-only" tabindex="-1" aria-hidden="true" onchange={chosen} data-focus-photo />
			</div>
		</article>
	</div>
{/if}
