<script lang="ts" module>
	/** `acting`: an action is being carried out (a bill settled, a QR made, a confirmed change saved). */
	export type OrbState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'acting';
</script>

<script lang="ts">
	import { onMount } from 'svelte';
	import OrbCanvas from './OrbCanvas.svelte';

	// Vidhura's orb: a liquid glass sphere drawn on the GPU. A dark core, a warm iridescent film at the edges that
	// splits into fringes like light through glass, and bright streaks that swirl over the surface. It breathes when
	// idle, swells with the person's voice while listening, swirls faster while thinking and pulses with Vidhura's own
	// voice while speaking. Every change of state eases in. Without WebGL the 2D orb (OrbCanvas) is drawn instead.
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
	let fallback = $state(false);

	type Look = { scale: number; wobble: number; swirl: number; flow: number; glow: number; think: number };
	const LOOKS: Record<OrbState, Look> = {
		idle: { scale: 0.92, wobble: 0.035, swirl: 0.35, flow: 0.45, glow: 0.45, think: 0 },
		listening: { scale: 1.0, wobble: 0.05, swirl: 0.6, flow: 0.7, glow: 0.7, think: 0 },
		thinking: { scale: 0.9, wobble: 0.045, swirl: 2.4, flow: 1.6, glow: 0.6, think: 1 },
		speaking: { scale: 0.98, wobble: 0.045, swirl: 0.85, flow: 0.9, glow: 0.65, think: 0 },
		// Doing something: tighter and brighter, the folds sweeping round fast, a step beyond thinking.
		acting: { scale: 0.94, wobble: 0.03, swirl: 3.4, flow: 2.1, glow: 0.95, think: 0.7 }
	};

	const VERT = `attribute vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }`;

	const FRAG = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
uniform vec2 u_res;
uniform float u_time, u_swirl, u_scale, u_wobble, u_level, u_think, u_glow;

// 3D simplex noise (Ashima Arts / Stefan Gustavson, MIT).
vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 mod289(vec4 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 permute(vec4 x) { return mod289(((x * 34.0) + 1.0) * x); }
vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }
float snoise(vec3 v) {
	const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
	const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
	vec3 i = floor(v + dot(v, C.yyy));
	vec3 x0 = v - i + dot(i, C.xxx);
	vec3 g = step(x0.yzx, x0.xyz);
	vec3 l = 1.0 - g;
	vec3 i1 = min(g.xyz, l.zxy);
	vec3 i2 = max(g.xyz, l.zxy);
	vec3 x1 = x0 - i1 + C.xxx;
	vec3 x2 = x0 - i2 + C.yyy;
	vec3 x3 = x0 - D.yyy;
	i = mod289(i);
	vec4 p = permute(permute(permute(i.z + vec4(0.0, i1.z, i2.z, 1.0)) + i.y + vec4(0.0, i1.y, i2.y, 1.0))
		+ i.x + vec4(0.0, i1.x, i2.x, 1.0));
	float n_ = 0.142857142857;
	vec3 ns = n_ * D.wyz - D.xzx;
	vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
	vec4 x_ = floor(j * ns.z);
	vec4 y_ = floor(j - 7.0 * x_);
	vec4 x = x_ * ns.x + ns.yyyy;
	vec4 y = y_ * ns.x + ns.yyyy;
	vec4 h = 1.0 - abs(x) - abs(y);
	vec4 b0 = vec4(x.xy, y.xy);
	vec4 b1 = vec4(x.zw, y.zw);
	vec4 s0 = floor(b0) * 2.0 + 1.0;
	vec4 s1 = floor(b1) * 2.0 + 1.0;
	vec4 sh = -step(h, vec4(0.0));
	vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
	vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
	vec3 p0 = vec3(a0.xy, h.x);
	vec3 p1 = vec3(a0.zw, h.y);
	vec3 p2 = vec3(a1.xy, h.z);
	vec3 p3 = vec3(a1.zw, h.w);
	vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
	p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
	vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
	m = m * m;
	return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
}

// The film's colours, round and round: deep indigo, crimson, the brand's red-orange, orange, amber, pearl.
vec3 seg(vec3 a, vec3 b, float f) { return mix(a, b, smoothstep(0.0, 1.0, f)); }
vec3 ramp(float x) {
	x = fract(x) * 6.0;
	vec3 c0 = vec3(0.13, 0.08, 0.36);
	vec3 c1 = vec3(0.66, 0.07, 0.27);
	vec3 c2 = vec3(0.89, 0.18, 0.07);
	vec3 c3 = vec3(1.00, 0.47, 0.17);
	vec3 c4 = vec3(1.00, 0.78, 0.44);
	vec3 c5 = vec3(1.00, 0.95, 0.88);
	if (x < 1.0) return seg(c0, c1, x);
	if (x < 2.0) return seg(c1, c2, x - 1.0);
	if (x < 3.0) return seg(c2, c3, x - 2.0);
	if (x < 4.0) return seg(c3, c4, x - 3.0);
	if (x < 5.0) return seg(c4, c5, x - 4.0);
	return seg(c5, c0, x - 5.0);
}

void main() {
	float m0 = min(u_res.x, u_res.y);
	vec2 uv = (gl_FragCoord.xy - 0.5 * u_res) / (0.5 * m0);
	float t = u_time;
	float px = 2.0 / m0;

	// The edge: a circle bent by slow noise, so it reads as liquid; a voice adds a fine ripple.
	float R = 0.74 * u_scale * (1.0 + 0.07 * u_level);
	float d = length(uv);
	vec2 dir = d > 0.0 ? uv / d : vec2(1.0, 0.0);
	float bend = snoise(vec3(dir * 0.9, t * 0.25)) * 0.8 + snoise(vec3(dir * 1.6 + 3.1, t * 0.4)) * 0.2;
	float ang = atan(uv.y, uv.x);
	float r = R * (1.0 + u_wobble * 2.0 * bend + u_level * 0.035 * sin(ang * 7.0 - t * 5.0));
	float inside = 1.0 - smoothstep(r - px * 1.5, r + px * 1.5, d);

	vec3 col = vec3(0.0);
	if (inside > 0.0) {
		vec2 q = uv / r;
		float z = sqrt(max(1.0 - dot(q, q), 0.0));
		vec3 n = normalize(vec3(q, z));
		// Spin the inner field about the vertical axis; thinking spins it faster.
		float s = u_swirl;
		float cs = cos(s * 0.35), sn = sin(s * 0.35);
		vec3 p = vec3(cs * n.x - sn * n.z, n.y, sn * n.x + cs * n.z);
		// Liquid flow inside: slow, large-scale noise, so the glass bends in a few broad folds.
		vec3 w = p * 0.8 + vec3(0.0, 0.0, t * 0.16);
		float n1 = snoise(w);
		float n2 = snoise(w * 1.25 + 5.2 - t * 0.1);
		// Deep, slow folds: where the glass turns away, the film lights up, so colour sweeps in from the rim in sheets.
		vec3 pn = normalize(n + vec3(n1, n2, 0.0) * (0.58 + 0.12 * u_think));
		float fres = pow(1.0 - clamp(pn.z, 0.0, 1.0), 1.6);
		float rim = pow(1.0 - z, 2.0);

		// Thin film: the colour moves with the angle and the flow; red, green and blue sit slightly apart (dispersion).
		float film = fres * 1.6 + n1 * 0.25 + s * 0.03 + u_level * 0.2;
		vec3 iri = vec3(ramp(film - 0.035).r, ramp(film).g, ramp(film + 0.035).b);
		vec3 core = vec3(0.016, 0.013, 0.03) + vec3(0.07, 0.02, 0.03) * smoothstep(0.0, 1.0, n1) * 0.6;
		// A contrast curve keeps the heart dark and the folds bright, like the glass in the brief.
		col = mix(core, iri, smoothstep(0.14, 0.92, fres * 1.6 + rim * 0.4));

		// Light caught in the glass: two broad, soft sheets that sweep round with the swirl, brightest near the rim.
		float fold = sin(dot(p, vec3(0.78, 0.5, 0.36)) * 2.3 + n1 * 1.7 + s * 0.9);
		float sheet = smoothstep(0.4, 1.0, fold) * (0.3 + 0.7 * rim) * (0.85 + 0.4 * u_think);
		col += mix(vec3(1.0, 0.93, 0.86), ramp(film + 0.2), 0.62) * sheet * 0.68;
		float fold2 = sin(dot(p, vec3(-0.42, 0.88, 0.22)) * 3.0 + n2 * 1.5 - s * 0.7);
		col += ramp(film + 0.45) * smoothstep(0.5, 1.0, fold2) * (0.3 + 0.7 * rim) * 0.9;

		// A small sharp highlight from the upper left.
		vec3 L = normalize(vec3(-0.5, 0.6, 0.65));
		col += vec3(1.0) * pow(max(dot(reflect(-L, pn), vec3(0.0, 0.0, 1.0)), 0.0), 42.0) * 0.55;
		col *= 0.95 + u_glow * 0.35 + u_level * 0.4;
	}

	// A faint warm halo, brighter with a voice.
	float halo = exp(-max(d - r, 0.0) * 14.0) * (1.0 - inside) * (0.08 + u_glow * 0.16 + u_level * 0.4);
	vec3 haloCol = vec3(0.93, 0.33, 0.12);
	float a = inside + (1.0 - inside) * clamp(halo, 0.0, 1.0);
	gl_FragColor = vec4(col * inside + haloCol * halo * (1.0 - inside), a);
}
`;

	function compile(gl: WebGLRenderingContext, type: number, src: string): WebGLShader | null {
		const sh = gl.createShader(type);
		if (!sh) return null;
		gl.shaderSource(sh, src);
		gl.compileShader(sh);
		if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
			console.warn('Orb shader:', gl.getShaderInfoLog(sh));
			return null;
		}
		return sh;
	}

	onMount(() => {
		const el = canvas!;
		const gl = el.getContext('webgl', { premultipliedAlpha: true, alpha: true, antialias: false }) as WebGLRenderingContext | null;
		if (!gl) {
			fallback = true;
			return;
		}
		const vs = compile(gl, gl.VERTEX_SHADER, VERT);
		const fs = compile(gl, gl.FRAGMENT_SHADER, FRAG);
		const prog = gl.createProgram();
		if (!vs || !fs || !prog) {
			fallback = true;
			return;
		}
		gl.attachShader(prog, vs);
		gl.attachShader(prog, fs);
		gl.linkProgram(prog);
		if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
			fallback = true;
			return;
		}
		gl.useProgram(prog);
		const buf = gl.createBuffer();
		gl.bindBuffer(gl.ARRAY_BUFFER, buf);
		gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
		const loc = gl.getAttribLocation(prog, 'p');
		gl.enableVertexAttribArray(loc);
		gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
		const u = (name: string) => gl.getUniformLocation(prog, name);
		const U = {
			res: u('u_res'),
			time: u('u_time'),
			swirl: u('u_swirl'),
			scale: u('u_scale'),
			wobble: u('u_wobble'),
			level: u('u_level'),
			think: u('u_think'),
			glow: u('u_glow')
		};

		let lost = false;
		let closing = false;
		el.addEventListener('webglcontextlost', (e) => {
			e.preventDefault();
			lost = true;
			if (closing) return;
			fallback = true; // the 2D orb takes over
		});

		const cur: Look = { ...LOOKS[mode] };
		let time = Math.random() * 40; // each visit starts at a different moment of the flow
		let swirl = 0;
		let lvl = 0;
		let last = performance.now();
		let raf = 0;
		let size = 0;

		function fit() {
			const dpr = Math.min(window.devicePixelRatio || 1, 2);
			const css = el.clientWidth;
			const want = Math.max(64, Math.round(css * dpr));
			if (want !== size) {
				size = want;
				el.width = want;
				el.height = want;
				gl!.viewport(0, 0, want, want);
			}
		}

		function frame(now: number) {
			raf = requestAnimationFrame(frame);
			if (lost) return;
			const dt = Math.min(0.05, (now - last) / 1000);
			last = now;
			const target = LOOKS[mode];
			const ease = 1 - Math.exp(-dt * 3.2);
			for (const k of Object.keys(cur) as (keyof Look)[]) cur[k] += (target[k] - cur[k]) * ease;
			const raw = mode === 'listening' || mode === 'speaking' ? Math.min(1, Math.max(0, level())) : 0;
			// Quick to rise with a voice, slower to fall, so it reads as breathing with the words.
			lvl += (raw - lvl) * (1 - Math.exp(-dt * (raw > lvl ? 14 : 5)));
			const motion = still ? 0 : 1;
			time += dt * cur.flow * motion;
			swirl += dt * cur.swirl * motion;
			const breathe = still ? 0 : Math.sin(now / 1000 * 1.15) * 0.018;
			fit();
			gl!.clearColor(0, 0, 0, 0);
			gl!.clear(gl!.COLOR_BUFFER_BIT);
			gl!.uniform2f(U.res, size, size);
			gl!.uniform1f(U.time, time);
			gl!.uniform1f(U.swirl, swirl);
			gl!.uniform1f(U.scale, cur.scale + breathe);
			gl!.uniform1f(U.wobble, cur.wobble * (still ? 0.4 : 1));
			gl!.uniform1f(U.level, lvl);
			gl!.uniform1f(U.think, cur.think);
			gl!.uniform1f(U.glow, cur.glow);
			gl!.drawArrays(gl!.TRIANGLES, 0, 3);
		}
		raf = requestAnimationFrame(frame);
		return () => {
			closing = true;
			cancelAnimationFrame(raf);
			gl.getExtension('WEBGL_lose_context')?.loseContext();
		};
	});
</script>

{#if fallback}
	<OrbCanvas {mode} {level} {still} />
{:else}
	<canvas bind:this={canvas} class="block size-full" aria-hidden="true"></canvas>
{/if}
