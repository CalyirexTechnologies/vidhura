<script lang="ts">
	import { onMount } from 'svelte';
	import type { OrbState } from './Orb.svelte';

	// The fallback orb (2D canvas) for devices without WebGL: a living, liquid sphere in the brand's red-orange and amber. It breathes when idle, swells with
	// the person's voice while listening, swirls while thinking and pulses with Vidhura's own voice while speaking.
	// Drawn on a canvas at the screen's refresh rate; every change of state eases in, never jumps.
	let {
		mode = 'idle',
		level = () => 0,
		still = false
	}: {
		mode?: OrbState;
		/** Loudness now, 0 to 1: the microphone while listening, Vidhura's voice while speaking. */
		level?: () => number;
		/** prefers-reduced-motion: the orb glows and dims but does not move. */
		still?: boolean;
	} = $props();

	let canvas = $state<HTMLCanvasElement>();

	type Look = { scale: number; wobble: number; swirl: number; glow: number; think: number; ripple: number; drift: number };
	const LOOKS: Record<OrbState, Look> = {
		idle: { scale: 0.94, wobble: 0.028, swirl: 0.32, glow: 0.55, think: 0, ripple: 0, drift: 0.25 },
		listening: { scale: 1.04, wobble: 0.04, swirl: 0.55, glow: 0.75, think: 0, ripple: 1, drift: 0.45 },
		thinking: { scale: 0.9, wobble: 0.03, swirl: 2.3, glow: 0.62, think: 1, ripple: 0, drift: 1.6 },
		speaking: { scale: 1, wobble: 0.035, swirl: 0.8, glow: 0.7, think: 0, ripple: 0.35, drift: 0.6 },
		acting: { scale: 0.94, wobble: 0.03, swirl: 3.2, glow: 0.9, think: 0.8, ripple: 0, drift: 2.2 }
	};

	type Particle = { angle: number; radius: number; speed: number; size: number; phase: number };

	onMount(() => {
		const el = canvas!;
		const ctx = el.getContext('2d');
		if (!ctx) return;
		let raf = 0;
		let last = performance.now();
		let time = 0;
		let swirlTime = 0;
		let lvl = 0;
		const cur: Look = { ...LOOKS[mode] };
		let width = 0;
		let backing = 0;
		const particles: Particle[] = Array.from({ length: 34 }, (_, i) => ({
			angle: (i / 34) * Math.PI * 2 + Math.random() * 0.4,
			radius: 1.14 + Math.random() * 0.5,
			speed: 0.08 + Math.random() * 0.18,
			size: 0.6 + Math.random() * 1.3,
			phase: Math.random() * Math.PI * 2
		}));

		function fit() {
			const css = el.clientWidth;
			const dpr = Math.min(window.devicePixelRatio || 1, 2);
			// Resize the backing store only for a real change; CSS scales it smoothly in between (the orb is soft).
			if (!backing || Math.abs(css * dpr - backing) / backing > 0.18) {
				backing = Math.max(64, Math.round(css * dpr));
				el.width = backing;
				el.height = backing;
			}
			width = backing;
		}

		/** The orb's edge: a circle bent by a few slow waves, so it reads as liquid rather than a disc. */
		function edge(cx: number, cy: number, r: number, wobble: number, t: number, bump: number) {
			const n = 96;
			const pts: [number, number][] = [];
			for (let i = 0; i < n; i++) {
				const a = (i / n) * Math.PI * 2;
				const k =
					0.55 * Math.sin(2 * a + t * 0.9) +
					0.3 * Math.sin(3 * a - t * 1.25 + 1.7) +
					0.15 * Math.sin(5 * a + t * 2.1 + 0.4) +
					bump * Math.sin(7 * a - t * 3.2);
				const rr = r * (1 + wobble * k);
				pts.push([cx + Math.cos(a) * rr, cy + Math.sin(a) * rr]);
			}
			ctx!.beginPath();
			const mid = (p: [number, number], q: [number, number]): [number, number] => [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
			let m = mid(pts[n - 1], pts[0]);
			ctx!.moveTo(m[0], m[1]);
			for (let i = 0; i < n; i++) {
				const p = pts[i];
				m = mid(p, pts[(i + 1) % n]);
				ctx!.quadraticCurveTo(p[0], p[1], m[0], m[1]);
			}
			ctx!.closePath();
		}

		function radial(x: number, y: number, r0: number, r1: number, stops: [number, string][]) {
			const g = ctx!.createRadialGradient(x, y, r0, x, y, r1);
			for (const [o, c] of stops) g.addColorStop(o, c);
			return g;
		}

		function frame(now: number) {
			raf = requestAnimationFrame(frame);
			const dt = Math.min(0.05, (now - last) / 1000);
			last = now;
			fit();
			const target = LOOKS[mode];
			const ease = 1 - Math.exp(-dt * 3.2);
			for (const key of Object.keys(cur) as (keyof Look)[]) cur[key] += (target[key] - cur[key]) * ease;
			// Loudness: quick to rise, slow to fall, like a VU meter.
			const raw = Math.max(0, Math.min(1, level() || 0));
			lvl += (raw - lvl) * (raw > lvl ? 0.45 : 0.08);
			const motion = still ? 0 : 1;
			time += dt * motion;
			swirlTime += dt * cur.swirl * motion;

			const w = width;
			const cx = w / 2;
			const cy = w / 2;
			const breath = still ? 0 : Math.sin(time * 1.55) * 0.022 * (1 - cur.think * 0.5);
			const voice = mode === 'listening' || mode === 'speaking' ? lvl : 0;
			const R = w * 0.255 * (cur.scale + breath + voice * 0.16 * motion + (still ? voice * 0.04 : 0));
			const wobble = (cur.wobble + voice * 0.1) * motion;

			ctx!.clearRect(0, 0, w, w);
			ctx!.globalCompositeOperation = 'lighter';

			// 1. The halo: warm light spilling onto the stage.
			const halo = cur.glow * (0.75 + voice * 0.5);
			ctx!.fillStyle = radial(cx, cy, R * 0.5, R * 1.95, [
				[0, `rgba(255, 110, 50, ${0.34 * halo})`],
				[0.45, `rgba(227, 46, 18, ${0.16 * halo})`],
				[1, 'rgba(227, 46, 18, 0)']
			]);
			ctx!.fillRect(0, 0, w, w);

			// 2. Listening (and a little while speaking): soft rings travel outward with the voice.
			if (cur.ripple > 0.02 && !still) {
				for (let i = 0; i < 3; i++) {
					const p = (time * 0.55 + i / 3) % 1;
					const rr = R * (1.04 + p * 0.78);
					const a = (1 - p) * (1 - p) * cur.ripple * (0.1 + voice * 0.55);
					ctx!.strokeStyle = `rgba(255, 170, 110, ${a})`;
					ctx!.lineWidth = Math.max(1, w * 0.004) * (1 - p * 0.6);
					ctx!.beginPath();
					ctx!.arc(cx, cy, rr, 0, Math.PI * 2);
					ctx!.stroke();
				}
			}

			// 3. The body: deep red at the rim, amber inside, cream where the light hits.
			ctx!.globalCompositeOperation = 'source-over';
			edge(cx, cy, R, wobble, time, voice * 0.05 * motion);
			ctx!.fillStyle = radial(cx - R * 0.24, cy - R * 0.3, 0, R * 1.32, [
				[0, '#fff4e6'],
				[0.16, '#ffc98a'],
				[0.42, '#ff7d3f'],
				[0.72, '#e32e12'],
				[1, '#5e1004']
			]);
			ctx!.fill();

			// 4. Inside: light and colour move like liquid (clipped to the body).
			ctx!.save();
			edge(cx, cy, R * 0.995, wobble, time, voice * 0.05 * motion);
			ctx!.clip();
			const s = swirlTime;
			ctx!.globalCompositeOperation = 'screen';
			const ax = cx + Math.cos(s * 1.1) * R * 0.36;
			const ay = cy + Math.sin(s * 1.1) * R * 0.3;
			ctx!.fillStyle = radial(ax, ay, 0, R * 0.78, [
				[0, `rgba(255, 196, 110, ${0.55 + voice * 0.25})`],
				[1, 'rgba(255, 196, 110, 0)']
			]);
			ctx!.fillRect(cx - R * 1.2, cy - R * 1.2, R * 2.4, R * 2.4);
			const bx = cx + Math.cos(-s * 0.8 + 2.4) * R * 0.42;
			const by = cy + Math.sin(-s * 0.8 + 2.4) * R * 0.38;
			ctx!.fillStyle = radial(bx, by, 0, R * 0.62, [
				[0, 'rgba(255, 92, 60, 0.55)'],
				[1, 'rgba(255, 92, 60, 0)']
			]);
			ctx!.fillRect(cx - R * 1.2, cy - R * 1.2, R * 2.4, R * 2.4);
			ctx!.globalCompositeOperation = 'multiply';
			const dx = cx + Math.cos(s * 0.6 + 4.1) * R * 0.5;
			const dy = cy + Math.sin(s * 0.6 + 4.1) * R * 0.5;
			ctx!.fillStyle = radial(dx, dy, 0, R * 0.7, [
				[0, 'rgba(150, 22, 8, 0.55)'],
				[1, 'rgba(150, 22, 8, 0)']
			]);
			ctx!.fillRect(cx - R * 1.2, cy - R * 1.2, R * 2.4, R * 2.4);
			// Thinking: a sheen sweeps round and round.
			if (cur.think > 0.02 && 'createConicGradient' in ctx!) {
				ctx!.globalCompositeOperation = 'screen';
				const g = ctx!.createConicGradient(time * 3.4, cx, cy);
				const a = 0.32 * cur.think;
				g.addColorStop(0, `rgba(255, 236, 210, ${a})`);
				g.addColorStop(0.18, 'rgba(255, 236, 210, 0)');
				g.addColorStop(0.5, `rgba(255, 170, 90, ${a * 0.6})`);
				g.addColorStop(0.68, 'rgba(255, 170, 90, 0)');
				g.addColorStop(1, `rgba(255, 236, 210, ${a})`);
				ctx!.fillStyle = g;
				ctx!.fillRect(cx - R * 1.2, cy - R * 1.2, R * 2.4, R * 2.4);
			}
			ctx!.restore();

			// 5. Glass: a bright rim on the lit side and a soft highlight.
			ctx!.globalCompositeOperation = 'source-over';
			edge(cx, cy, R, wobble, time, voice * 0.05 * motion);
			const rim = ctx!.createLinearGradient(cx - R, cy - R, cx + R, cy + R);
			rim.addColorStop(0, 'rgba(255, 232, 205, 0.55)');
			rim.addColorStop(0.5, 'rgba(255, 232, 205, 0.05)');
			rim.addColorStop(1, 'rgba(255, 140, 90, 0.18)');
			ctx!.strokeStyle = rim;
			ctx!.lineWidth = Math.max(1, w * 0.003);
			ctx!.stroke();
			ctx!.save();
			ctx!.translate(cx - R * 0.34, cy - R * 0.4);
			ctx!.rotate(-0.62);
			ctx!.scale(1, 0.58);
			ctx!.fillStyle = radial(0, 0, 0, R * 0.34, [
				[0, 'rgba(255, 255, 255, 0.5)'],
				[1, 'rgba(255, 255, 255, 0)']
			]);
			ctx!.beginPath();
			ctx!.arc(0, 0, R * 0.34, 0, Math.PI * 2);
			ctx!.fill();
			ctx!.restore();

			// 6. Thinking: two comets orbit the orb.
			if (cur.think > 0.02 && !still) {
				ctx!.globalCompositeOperation = 'lighter';
				const ring = R * 1.3;
				for (const [offset, dir] of [
					[0, 1],
					[Math.PI, 1]
				] as const) {
					const head = time * 2.6 * dir + offset;
					const segments = 22;
					for (let i = 0; i < segments; i++) {
						const a0 = head - (i / segments) * 1.7;
						const a1 = head - ((i + 1) / segments) * 1.7;
						const fade = (1 - i / segments) ** 1.6;
						ctx!.strokeStyle = `rgba(255, ${170 + i * 2}, ${100 + i * 3}, ${0.75 * fade * cur.think})`;
						ctx!.lineWidth = Math.max(1, w * 0.007) * (1 - (i / segments) * 0.7);
						ctx!.lineCap = 'round';
						ctx!.beginPath();
						ctx!.arc(cx, cy, ring, a1, a0);
						ctx!.stroke();
					}
				}
			}

			// 7. Dust: specks of light drift around it, faster when thinking, pushed out by a voice.
			if (!still) {
				ctx!.globalCompositeOperation = 'lighter';
				for (const p of particles) {
					p.angle += dt * p.speed * cur.drift * (p.radius > 1.4 ? -1 : 1);
					const pr = R * (p.radius + voice * 0.35 + Math.sin(time * 0.8 + p.phase) * 0.04);
					const x = cx + Math.cos(p.angle) * pr;
					const y = cy + Math.sin(p.angle) * pr;
					const twinkle = 0.5 + 0.5 * Math.sin(time * 2 + p.phase);
					const a = (0.18 + twinkle * 0.35) * (0.55 + cur.glow * 0.6) * (1.6 - p.radius * 0.55);
					ctx!.fillStyle = `rgba(255, 196, 150, ${Math.max(0, a)})`;
					ctx!.beginPath();
					ctx!.arc(x, y, (p.size * w) / 420, 0, Math.PI * 2);
					ctx!.fill();
				}
			}
			ctx!.globalCompositeOperation = 'source-over';
		}

		raf = requestAnimationFrame(frame);
		return () => cancelAnimationFrame(raf);
	});
</script>

<canvas bind:this={canvas} class="block size-full" aria-hidden="true"></canvas>
