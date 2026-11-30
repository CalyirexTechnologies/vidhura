<script lang="ts">
	// A drawn, map-style backdrop for "We found your business": streets, a park and water around a pin. It is art,
	// not a real map (a real map tile would be a paid call); the seed makes each place look a little different.
	let { seed = '' }: { seed?: string } = $props();

	function hash(text: string): number {
		let h = 2166136261;
		for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
		return h >>> 0;
	}
	const rand = $derived.by(() => {
		let s = hash(seed || 'vidhura') || 1;
		return () => {
			s ^= s << 13;
			s ^= s >>> 17;
			s ^= s << 5;
			return ((s >>> 0) % 1000) / 1000;
		};
	});
	const art = $derived.by(() => {
		const r = rand;
		const tilt = -14 + r() * 28;
		const mainY = 46 + r() * 14;
		const crossX = 120 + r() * 160;
		const parkX = r() > 0.5 ? 40 + r() * 70 : 290 + r() * 60;
		const parkY = 10 + r() * 30;
		const water = r() > 0.35;
		const minors = Array.from({ length: 6 }, (_, i) => ({ x: 20 + i * 70 + r() * 30, skew: -10 + r() * 20 }));
		const blocks = Array.from({ length: 14 }, () => ({ x: r() * 400, y: r() * 160, w: 18 + r() * 34, h: 12 + r() * 22 }));
		return { tilt, mainY, crossX, parkX, parkY, water, minors, blocks };
	});
</script>

<svg viewBox="0 0 400 160" preserveAspectRatio="xMidYMid slice" class="absolute inset-0 size-full" aria-hidden="true">
	<rect width="400" height="160" fill="var(--color-surface)" />
	{#each art.blocks as b, i (i)}
		<rect x={b.x} y={b.y} width={b.w} height={b.h} rx="3" fill="var(--color-rule)" opacity="0.55" />
	{/each}
	<ellipse cx={art.parkX} cy={art.parkY + 30} rx="46" ry="30" fill="var(--color-success-100)" />
	<circle cx={art.parkX - 12} cy={art.parkY + 26} r="5" fill="var(--color-success)" opacity="0.18" />
	<circle cx={art.parkX + 14} cy={art.parkY + 36} r="6" fill="var(--color-success)" opacity="0.14" />
	{#if art.water}
		<path d="M-10 150 C 80 120, 140 170, 230 138 S 360 150, 420 128 L 420 170 L -10 170 Z" fill="var(--color-info-100)" />
	{/if}
	<g stroke="var(--color-paper)" stroke-linecap="round" fill="none">
		{#each art.minors as m, i (i)}
			<line x1={m.x} y1="-10" x2={m.x + m.skew} y2="170" stroke-width="4" />
		{/each}
		<line x1="-10" y1="20" x2="410" y2="34" stroke-width="4" />
		<line x1="-10" y1="118" x2="410" y2="104" stroke-width="4" />
	</g>
	<g transform="rotate({art.tilt} 200 80)" stroke-linecap="round" fill="none">
		<line x1="-60" y1={art.mainY + 20} x2="460" y2={art.mainY + 20} stroke="var(--color-rule-2)" stroke-width="13" opacity="0.45" />
		<line x1="-60" y1={art.mainY + 20} x2="460" y2={art.mainY + 20} stroke="var(--color-paper)" stroke-width="10" />
	</g>
	<line x1={art.crossX} y1="-10" x2={art.crossX + 30} y2="170" stroke="var(--color-rule-2)" stroke-width="10" opacity="0.4" stroke-linecap="round" />
	<line x1={art.crossX} y1="-10" x2={art.crossX + 30} y2="170" stroke="var(--color-paper)" stroke-width="7.5" stroke-linecap="round" />
</svg>

<!-- The pin, with a soft pulse. -->
<div class="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-[85%]" aria-hidden="true">
	<span class="absolute top-[78%] left-1/2 size-12 -translate-x-1/2 -translate-y-1/2 animate-ping rounded-full bg-accent/25 [animation-duration:2.2s]"></span>
	<span class="absolute top-[78%] left-1/2 h-2 w-6 -translate-x-1/2 rounded-[50%] bg-ink/20 blur-[2px]"></span>
	<svg viewBox="0 0 32 40" class="relative h-12 w-10 drop-shadow-[0_6px_10px_rgb(227_46_18/0.35)]">
		<path d="M16 39c-1-1.4-14-15.1-14-24.6C2 6.9 8.3 1 16 1s14 5.9 14 13.4C30 23.9 17 37.6 16 39Z" fill="var(--color-accent)" />
		<circle cx="16" cy="14.5" r="5.5" fill="white" />
	</svg>
</div>
