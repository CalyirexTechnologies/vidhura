import adapter from '@sveltejs/adapter-node';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

// The local API to forward to. VIDHURA_API lets a steady copy (vite preview on :4173) talk to a backend that doesn't
// auto-reload (runserver --noreload on :8001) while development carries on against :8000. Local addresses only.
const api = process.env.VIDHURA_API || 'http://127.0.0.1:8000';

// SvelteKit 3: configuration goes to the sveltekit() plugin (svelte.config.js is no longer used).
export default defineConfig({
	plugins: [tailwindcss(), sveltekit({ adapter: adapter() })],
	server: {
		port: 5173,
		strictPort: true,
		// A phone on the same Tailscale network opens the app over HTTPS (its microphone needs HTTPS): <machine>.<tailnet>.ts.net.
		allowedHosts: ['.ts.net'],
		// Same-origin API in development: the browser talks to :5173, Vite forwards /api to Django.
		// It points at the LOCAL backend only. Never at production.
		proxy: {
			'/api': { target: api, changeOrigin: false },
			'/media': { target: api, changeOrigin: false }
		}
	}
});
