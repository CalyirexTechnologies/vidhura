<script lang="ts">
	import { page } from '$app/state';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Mark from '#lib/ui/Mark.svelte';

	// DRAFT legal text (spec §16.20). Must be reviewed by a lawyer before launch. English only for now.
	const docs: Record<string, { title: string; sections: [string, string][] }> = {
		terms: {
			title: 'Terms of Service',
			sections: [
				['Who we are', 'This service, Vidhura, is provided by its operator ("we"). By creating an account or a business on it, you agree to these terms.'],
				['Your account', 'You sign in with your mobile number. Keep your phone and counter PINs safe; you are responsible for activity under your business. You may add up to 5 owners to a business.'],
				['Your business data', 'Your business data (sales, customers, staff, stock) belongs to you. We process it only to provide the service. You can export it at any time.'],
				['Your customers', 'You are responsible for having your customers’ consent before sending them marketing messages, and for the accuracy of the invoices and tax details you issue.'],
				['Credits and plans', 'Some features use credits (for example AI chats, voice and WhatsApp offers). Plans, prices and credit rates are shown in the app and may change with notice.'],
				['Acceptable use', 'Do not use the service for unlawful purposes, spam, or to access other businesses’ data.'],
				['Suspension', 'We may suspend an account that breaks these terms or does not pay. Suspended data is kept so it can be restored or exported.'],
				['Liability', 'The service is provided as is. Our liability is limited to the fees you paid in the last 3 months.'],
				['Changes', 'When these terms change, we will ask you to accept the new version in the app.']
			]
		},
		privacy: {
			title: 'Privacy Policy',
			sections: [
				['What we collect', 'Your name and mobile number, and the business details you enter. For your customers and staff: the data your business enters, such as names, phone numbers and purchase history.'],
				['Why', 'To sign you in, run the features you use, send messages you ask us to send, keep your account secure, and bill you. We do not sell personal data.'],
				['Consent', 'Marketing messages go only to customers who have given consent, recorded with its source and time. Anyone can withdraw consent at any time.'],
				['Where it is stored', 'On servers in India for production use. Each business’s data is kept separate from every other business at the database level.'],
				['Who can see it', 'The people your business gives a role to, according to that role. Our support staff can view your business only after an owner approves a time-limited support session.'],
				['How long', 'For as long as your account is active, then as required by law (for example tax records). You can ask us to delete personal data you no longer need.'],
				['Your rights', 'Under India’s Digital Personal Data Protection Act you can access, correct and erase your personal data and withdraw consent.'],
				['Contact', 'Grievance officer: [name and email to be added before launch].']
			]
		}
	};
	const doc = $derived(docs[page.params.doc ?? ''] ?? docs.terms);
</script>

<svelte:head><title>{doc.title}</title></svelte:head>

<div class="min-h-dvh bg-wash px-4 py-8 sm:px-10">
	<article class="mx-auto max-w-2xl rounded-2xl bg-paper p-6 ring-1 ring-rule sm:p-10">
		<div class="mb-6 flex items-center gap-2"><Mark size={28} /><span class="font-extrabold">{t('app.name')}</span></div>
		<p class="mb-2 rounded-lg bg-warning-100 px-3 py-2 text-sm font-semibold text-warning">Draft, to be reviewed by a lawyer before launch.</p>
		<h1 class="mb-6 text-3xl font-extrabold">{doc.title}</h1>
		{#each doc.sections as [heading, body] (heading)}
			<h2 class="mt-5 mb-1 text-lg font-extrabold">{heading}</h2>
			<p class="text-ink-2">{body}</p>
		{/each}
	</article>
</div>
