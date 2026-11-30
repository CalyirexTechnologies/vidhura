<script lang="ts">
	import { untrack } from 'svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	// Clocking in from a phone: a quick front-camera photo, then the parent finds the location and saves.
	// The camera runs only while this sheet is open; every track is stopped when it closes.
	let {
		open = $bindable(false),
		busy = false,
		step = '',
		error = '',
		onconfirm
	}: { open?: boolean; busy?: boolean; step?: string; error?: string; onconfirm: (photo: string) => void } = $props();

	const MAX_WIDTH = 320;

	let video = $state<HTMLVideoElement | null>(null);
	let stream = $state.raw<MediaStream | null>(null);
	let photo = $state('');
	let cameraError = $state('');
	let starting = $state(false);
	let ready = $state(false);

	function stopCamera() {
		stream?.getTracks().forEach((track) => track.stop());
		stream = null;
		ready = false;
	}

	async function startCamera() {
		cameraError = '';
		ready = false;
		if (!navigator.mediaDevices?.getUserMedia) {
			cameraError = t('att.cam.unsupported');
			return;
		}
		starting = true;
		try {
			const s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false });
			if (!open) {
				s.getTracks().forEach((track) => track.stop()); // closed while the browser was asking
				return;
			}
			stream = s;
		} catch (e) {
			const name = e instanceof DOMException ? e.name : '';
			cameraError = name === 'NotAllowedError' || name === 'SecurityError' ? t('att.cam.denied') : t('att.cam.failed');
		} finally {
			starting = false;
		}
	}

	// Open -> start the camera with a fresh photo; close -> stop every track.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			photo = '';
			startCamera();
		});
		return stopCamera;
	});

	// Attach the live stream whenever both the <video> and the stream exist.
	$effect(() => {
		if (!video || !stream) return;
		video.srcObject = stream;
		video.play().catch(() => {});
	});

	function take() {
		if (!video || !video.videoWidth) return;
		const scale = Math.min(1, MAX_WIDTH / video.videoWidth);
		const canvas = document.createElement('canvas');
		canvas.width = Math.round(video.videoWidth * scale);
		canvas.height = Math.round(video.videoHeight * scale);
		const ctx = canvas.getContext('2d');
		if (!ctx) return;
		ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
		photo = canvas.toDataURL('image/jpeg', 0.6);
	}
</script>

<Sheet bind:open title={t('att.cam.title')}>
	<div class="flex flex-col gap-4">
		{#if cameraError}
			<Notice kind="warning">{cameraError}</Notice>
			{#if error}<Notice kind="danger">{error}</Notice>{/if}
			{#if busy && step}<p class="text-center text-sm font-semibold text-ink-2" role="status">{step}</p>{/if}
			<div class="flex flex-wrap justify-end gap-2">
				<Button variant="secondary" onclick={startCamera}>{t('common.retry')}</Button>
				<Button loading={busy} onclick={() => onconfirm('')}>{t('att.cam.without_photo')}</Button>
			</div>
		{:else}
			<div class="relative mx-auto aspect-[3/4] w-full max-w-xs overflow-hidden rounded-2xl bg-band">
				<!-- The preview is mirrored like a mirror; the saved photo is not. -->
				<video
					bind:this={video}
					class="size-full -scale-x-100 object-cover {photo ? 'hidden' : ''}"
					autoplay
					playsinline
					muted
					onloadeddata={() => (ready = true)}
				></video>
				{#if photo}<img src={photo} alt={t('att.cam.preview')} class="size-full -scale-x-100 object-cover" />{/if}
				{#if starting || (!ready && !photo)}
					<p class="absolute inset-0 grid place-items-center p-4 text-center text-sm font-semibold text-on-dark">{t('att.cam.starting')}</p>
				{/if}
			</div>

			<p class="text-center text-sm text-slate">{t('att.cam.consent')}</p>

			{#if error}<Notice kind="danger">{error}</Notice>{/if}
			{#if busy && step}<p class="text-center text-sm font-semibold text-ink-2" role="status">{step}</p>{/if}

			{#if photo}
				<div class="grid grid-cols-2 gap-2">
					<Button variant="secondary" disabled={busy} onclick={() => (photo = '')}>{t('att.cam.retake')}</Button>
					<Button loading={busy} onclick={() => onconfirm(photo)}>{error ? t('common.retry') : t('att.clock_in')}</Button>
				</div>
			{:else}
				<Button class="min-h-12 w-full text-base" disabled={!ready} onclick={take}>{t('att.cam.take')}</Button>
			{/if}
		{/if}
	</div>
</Sheet>
