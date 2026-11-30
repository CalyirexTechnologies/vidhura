<script lang="ts">
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import { t } from '#lib/i18n/index.svelte.ts';

	// The way into Focus mode from the app's top bar: a small living orb (and "Focus" on wide screens).
	// It opens /focus with the screen it came from, so ✕ in Focus comes back here. Shortcut: Ctrl/Cmd+Shift+F.
	const href = $derived(`/focus?from=${encodeURIComponent(`${page.url.pathname}${page.url.search}`).replace(/%2F/gi, '/')}`);

	let keys = $state('Ctrl Shift F');
	onMount(() => {
		if (/Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent)) keys = '⇧⌘F';
	});
</script>

<a
	{href}
	class="group relative inline-flex size-11 shrink-0 items-center justify-center gap-2 rounded-full bg-band text-on-dark shadow-[0_1px_2px_rgb(28_25_23/0.18),0_6px_16px_-8px_rgb(227_46_18/0.55)] ring-1 ring-white/10 transition ring-inset hover:bg-[#35312c] active:scale-[0.97] sm:size-9 lg:w-auto lg:pr-3.5 lg:pl-2"
	aria-label={t('focus.open_button')}
	aria-keyshortcuts="Control+Shift+F Meta+Shift+F"
	title={t('focus.shortcut', { keys })}
>
	<span class="focus-mini-orb" aria-hidden="true"></span>
	<span class="hidden text-sm font-semibold lg:inline">{t('focus.open_button')}</span>
</a>

<style>
	/* The same liquid glass as Focus mode's orb, small: a dark heart with a warm iridescent rim turning slowly. */
	.focus-mini-orb {
		position: relative;
		width: 1.125rem;
		height: 1.125rem;
		overflow: hidden;
		border-radius: 9999px;
		background: #120c10;
		box-shadow:
			0 0 10px rgb(255 110 50 / 0.55),
			0 0 2px rgb(255 200 150 / 0.7);
		animation: focus-breathe 3.2s ease-in-out infinite;
	}
	.focus-mini-orb::before {
		content: '';
		position: absolute;
		inset: -25%;
		background: conic-gradient(from 0deg, #e32e12, #ff7a2f, #ffc870, #fff2e0, #a8124a, #2a1a5e, #e32e12);
		animation: focus-spin 6s linear infinite;
	}
	.focus-mini-orb::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: inherit;
		background:
			radial-gradient(circle at 34% 30%, rgb(255 255 255 / 0.9) 0 7%, transparent 17%),
			radial-gradient(circle at 52% 54%, #120c10 0 36%, rgb(18 12 16 / 0.55) 56%, transparent 76%);
	}
	@keyframes focus-spin {
		to {
			transform: rotate(1turn);
		}
	}
	@keyframes focus-breathe {
		50% {
			transform: scale(1.08);
			box-shadow:
				0 0 16px rgb(255 110 50 / 0.8),
				0 0 3px rgb(255 200 150 / 0.9);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.focus-mini-orb,
		.focus-mini-orb::before {
			animation: none;
		}
	}
</style>
