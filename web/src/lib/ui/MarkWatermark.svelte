<script lang="ts">
	// The Vidhura star as a faint watermark on dark or orange cards: one flat shape, two tones (the lit facets a touch
	// brighter), so it reads as the brand mark rather than a generic icon. Decorative: hidden from screen readers.
	let { class: cls = '' }: { class?: string } = $props();
</script>

<svg class={cls} viewBox="0 0 100 100" aria-hidden="true">
	<polygon points="50,3 59,41 97,50 59,59 50,97 41,59 3,50 41,41" fill="#fff" opacity="0.75" />
	<polygon points="50,3 59,41 50,50" fill="#fff" />
	<polygon points="97,50 59,41 50,50" fill="#fff" />
	<polygon points="50,97 59,59 50,50" fill="#fff" />
	<polygon points="3,50 41,41 50,50" fill="#fff" />
</svg>
