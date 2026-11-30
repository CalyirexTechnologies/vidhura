<script lang="ts">
	// Add with Vidhura is now part of Ask Vidhura: old links (and ?batch= from earlier chats, Focus and drafts) open the
	// drafts there. Done in the browser, so it works the same in development and in the built app.
	import { goto } from '$app/navigation';
	import { page } from '$app/state';

	$effect(() => {
		const batch = page.url.searchParams.get('batch');
		goto(batch ? `/app/ai?batch=${encodeURIComponent(batch)}` : '/app/ai', { replaceState: true });
	});
</script>
