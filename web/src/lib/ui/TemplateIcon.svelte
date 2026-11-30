<script lang="ts">
	// A simple line icon for each kind of business: a cup (café / restaurant), scissors (salon / spa), a bag (kirana /
	// general store), a cake (bakery & sweets), a hanger (clothing / boutique), a dumbbell (gym / fitness studio), a
	// wrench (services) and a grid with a plus ("Not listed": pick your own tools). Anything else gets a shopfront.
	let { template, class: extra = 'size-5' }: { template: string; class?: string } = $props();
</script>

<svg viewBox="0 0 24 24" class={extra} fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
	{#if template === 'cafe'}
		<path d="M4.5 10h11.5v3.5a5.5 5.5 0 0 1-5.5 5.5h-.5a5.5 5.5 0 0 1-5.5-5.5V10Z" />
		<path d="M16 11h1.25a2.75 2.75 0 0 1 0 5.5H15.4" />
		<path d="M8 3.5c-.7.9-.7 1.85 0 2.75M11.5 3.5c-.7.9-.7 1.85 0 2.75" />
		<path d="M3.5 21h14" />
	{:else if template === 'salon'}
		<circle cx="6.5" cy="17.25" r="2.75" />
		<circle cx="17.5" cy="17.25" r="2.75" />
		<path d="M8.4 15.2 17.5 3.75M15.6 15.2 6.5 3.75" />
	{:else if template === 'retail'}
		<path d="M5 8.25h14l-1.1 11.1a1.5 1.5 0 0 1-1.5 1.35H7.6a1.5 1.5 0 0 1-1.5-1.35L5 8.25Z" />
		<path d="M8.75 10.5V7a3.25 3.25 0 0 1 6.5 0v3.5" />
	{:else if template === 'bakery'}
		<path d="M4.5 20.25h15" />
		<path d="M5.5 20.25V15a1.5 1.5 0 0 1 1.5-1.5h10a1.5 1.5 0 0 1 1.5 1.5v5.25" />
		<path d="M5.5 16.75c1.08.9 2.17.9 3.25 0s2.17-.9 3.25 0 2.17.9 3.25 0 2.17-.9 3.25 0" />
		<path d="M7.5 13.5V11h9v2.5" />
		<path d="M12 11V8.25" />
		<path d="M12 6.25c-.75-.55-.75-1.55 0-2.5.75.95.75 1.95 0 2.5Z" />
	{:else if template === 'boutique'}
		<path d="M12 8.75V7.6a1.95 1.95 0 1 0-1.95-1.95" />
		<path d="M12 8.75 3.6 15.4a1.25 1.25 0 0 0 .78 2.23h15.24a1.25 1.25 0 0 0 .78-2.23L12 8.75Z" />
	{:else if template === 'gym'}
		<path d="M8.5 12h7" />
		<rect x="5.75" y="7" width="2.75" height="10" rx="1" />
		<rect x="15.5" y="7" width="2.75" height="10" rx="1" />
		<path d="M5.75 9.5H4.5a1 1 0 0 0-1 1v3a1 1 0 0 0 1 1h1.25M18.25 9.5h1.25a1 1 0 0 1 1 1v3a1 1 0 0 1-1 1h-1.25" />
	{:else if template === 'services'}
		<path
			d="M20.5 7.25a4.25 4.25 0 0 1-5.6 4.03l-7.6 7.6a2.12 2.12 0 0 1-3-3l7.6-7.6a4.25 4.25 0 0 1 5.38-5.38l-2.78 2.78.3 2.42 2.42.3 2.78-2.78c.33.5.5 1.03.5 1.63Z"
		/>
	{:else if template === 'custom'}
		<rect x="4" y="4" width="6.5" height="6.5" rx="1.5" />
		<rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" />
		<rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" />
		<path d="M16.75 13.75v6M13.75 16.75h6" />
	{:else}
		<path d="M4 9.5 5.5 4h13L20 9.5" />
		<path d="M4 9.5a2.67 2.67 0 0 0 5.33 0 2.67 2.67 0 0 0 5.34 0 2.67 2.67 0 0 0 5.33 0" />
		<path d="M5.25 12v8h13.5v-8M10 20v-4.5h4V20" />
	{/if}
</svg>
