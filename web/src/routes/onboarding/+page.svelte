<script lang="ts">
	// Sign-up, one question per screen: find the business on Google (or fill it in), check the details, say what kind
	// of business it is, say who you are; then watch Vidhura set it up and see the first three things to do.
	// "Not listed" adds one screen after the kind: name it, pick the modules, say what customers and items are called.
	// Wide screens: a framed card with the steps in a left rail. Phones: a thin progress bar and buttons at the foot.
	import { goto } from '$app/navigation';
	import { onMount, tick } from 'svelte';
	import { cubicOut } from 'svelte/easing';
	import { fly } from 'svelte/transition';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { newKey } from '#lib/api/idempotency.ts';
	import type { components } from '#lib/api/schema.ts';
	import { formatNumber } from '#lib/format.ts';
	import { LANGS, i18n, isLang, t, tFirst } from '#lib/i18n/index.svelte.ts';
	import { CUSTOM_TEMPLATE, moduleLabel, templateLabel } from '#lib/labels.ts';
	import { app } from '#lib/state.svelte.ts';
	import BusinessMark from '#lib/ui/BusinessMark.svelte';
	import Field from '#lib/ui/Field.svelte';
	import LanguageSwitcher from '#lib/ui/LanguageSwitcher.svelte';
	import Mark from '#lib/ui/Mark.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Finish from './Finish.svelte';
	import PlaceCard from './PlaceCard.svelte';
	import PlaceSearch from './PlaceSearch.svelte';
	import Rail from './Rail.svelte';
	import StatePicker from './StatePicker.svelte';
	import VoicePanel, { type Ended, type Review } from './VoicePanel.svelte';
	import { areaOf, type PlaceDetails, type PlaceHit, type PlaceSearch as SearchBody } from './places.ts';
	import { canVoice } from './voice.ts';

	/**
	 * GET /api/templates/: the kinds of business. Typed here because the API schema's `TemplateOut` name is also used by
	 * the checklist templates, and the generated type now describes those instead.
	 */
	type Template = { key: string; label: string; description: string; available: boolean; vocabulary: Record<string, string>; modules?: string[] };
	type State = components['schemas']['StateOut'];
	type ModuleChoice = components['schemas']['ModuleChoice'];
	type Step = 'find' | 'details' | 'type' | 'tools' | 'you' | 'done';
	/** The owner's own words for a "Not listed" business; empty keeps the usual word. */
	type Words = { customers: string; items: string; catalog: string; resources: string };
	type Loc = {
		name: string;
		address_line1: string;
		address_line2: string;
		city: string;
		pincode: string;
		state_code: string;
		phone: string;
		gstin: string;
		latitude: number | null;
		longitude: number | null;
	};

	const BLANK: Loc = { name: '', address_line1: '', address_line2: '', city: '', pincode: '', state_code: '29', phone: '', gstin: '', latitude: null, longitude: null };
	const DRAFT_KEY = 'eq.onboarding.v2';
	const STEPS: Step[] = ['find', 'details', 'type', 'you'];
	const WORD_KEYS = ['customers', 'items', 'catalog', 'resources'] as const;
	const NO_WORDS: Words = { customers: '', items: '', catalog: '', resources: '' };
	/** The always-on modules, everyday ones first. */
	const CORE_ORDER = ['sales', 'payments', 'customers', 'catalog', 'money', 'reports', 'ai', 'people', 'tasks', 'resources', 'business', 'audit'];
	const coreRank = (key: string) => (CORE_ORDER.includes(key) ? CORE_ORDER.indexOf(key) : CORE_ORDER.length);
	/** The fields folded under "Address, phone and GSTIN". */
	const MORE_FIELDS = ['address_line1', 'address_line2', 'pincode', 'phone', 'gstin'] as const;

	let step = $state<Step>('find');
	let templates = $state<Template[]>([]);
	let states = $state<State[]>([]);
	let yourName = $state('');
	let acceptTerms = $state(false);
	let businessName = $state('');
	let template = $state('');
	let location = $state<Loc>({ ...BLANK });
	/** Every module, for the "Not listed" screen. */
	let moduleChoices = $state<ModuleChoice[]>([]);
	/** "Not listed": what they run (Cinema), the modules they switched on (null until first chosen) and their words. */
	let kind = $state('');
	let picked = $state<string[] | null>(null);
	let words = $state<Words>({ ...NO_WORDS });
	let query = $state('');
	/** The business as Google knows it, once picked. */
	let place = $state<PlaceDetails | null>(null);
	/** Show the form (always, when nothing was found on Google). */
	let editing = $state(false);
	let moreOpen = $state(false);
	let google = $state<'checking' | 'on' | 'off'>('checking');
	let googleNote = $state('');
	// One Google session per search-and-pick; a new one starts after a place is opened (Google's billing rule).
	let session = $state(newKey());
	let picking = $state<string | null>(null);
	let busy = $state(false);
	let error = $state('');
	let fields = $state<FieldErrors>({});
	let created = $state<{ id: string; name: string } | null>(null);
	let hasBusinesses = $state(false);
	/** The finish checklist has ticked everything off. */
	let finished = $state(false);
	/** Sign-up by voice: the panel is open; what to say when it closed; the read-back card; outlets they have. */
	let voiceOn = $state(false);
	let voiceNote = $state('');
	let voiceReview = $state<Review | null>(null);
	let outletCount = $state(1);
	let hits = $state<PlaceHit[]>([]);
	let placeSearch = $state<PlaceSearch>();
	const voiceSupported = canVoice();

	// Keep the setup draft for this browser tab, so a refresh never loses what was typed.
	try {
		const draft = JSON.parse(sessionStorage.getItem(DRAFT_KEY) ?? 'null');
		if (draft && draft.step !== 'done') {
			step = STEPS.includes(draft.step) || draft.step === 'tools' ? draft.step : 'find';
			query = draft.query ?? '';
			businessName = draft.businessName ?? '';
			template = draft.template ?? '';
			kind = draft.kind ?? '';
			picked = Array.isArray(draft.picked) ? draft.picked : null;
			words = { ...NO_WORDS, ...(draft.words ?? {}) };
			location = { ...BLANK, ...(draft.location ?? {}) };
			place = draft.place ?? null;
			editing = !!draft.editing;
		}
	} catch {
		// storage unavailable: start fresh
	}
	$effect(() => {
		if (step === 'done') return;
		const draft = { step, query, businessName, template, location: { ...location }, place, editing, kind, picked, words: { ...words } };
		try {
			sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
		} catch {
			// best effort only
		}
	});

	const custom = $derived(template === CUSTOM_TEMPLATE);
	const baseSteps = $derived<Step[]>(google === 'off' && !place ? ['details', 'type', 'you'] : STEPS);
	const steps = $derived<Step[]>(custom ? baseSteps.flatMap((s): Step[] => (s === 'type' ? ['type', 'tools'] : [s])) : baseSteps);
	/** The rail and the progress bar also show the finish. */
	const railSteps = $derived<Step[]>([...steps, 'done']);
	const at = $derived(step === 'done' ? railSteps.length - 1 : Math.max(0, steps.indexOf(step)));
	const chosen = $derived(templates.find((x) => x.key === template));
	const suggested = $derived(place ? templates.find((x) => x.key === place?.suggested_template) : undefined);
	/** The kinds that can be picked get a tile each; the ones still being built are named in one line under them. */
	const offered = $derived(templates.filter((x) => x.available && x.key !== CUSTOM_TEMPLATE));
	/** "Not listed": a slimmer row under the tiles, for everything else. */
	const notListed = $derived(templates.find((x) => x.key === CUSTOM_TEMPLATE && x.available));
	const soon = $derived(templates.filter((x) => !x.available));
	/** Modules that can be switched on at sign-up (built ones); the core ones are always included. */
	const pickable = $derived(moduleChoices.filter((m) => !m.core && m.available));
	const included = $derived(moduleChoices.filter((m) => m.core).sort((a, b) => coreRank(a.key) - coreRank(b.key)));
	const showForm = $derived(!place || editing);
	const canBack = $derived(step === 'you' || step === 'tools' || step === 'type' || (step === 'details' && steps.includes('find')));
	const valid = $derived(
		step === 'details'
			? !!businessName.trim() && !!location.city.trim() && !!location.state_code
			: step === 'type'
				? templates.some((x) => x.key === template && x.available)
				: step === 'tools'
					? !!kind.trim()
					: step === 'you'
						? !!yourName.trim() && acceptTerms
						: true
	);
	const still = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
	const enter = () => ({ y: 10, opacity: 0, duration: still() ? 0 : 260, easing: cubicOut });

	onMount(async () => {
		const me = await app.loadMe();
		if (!me) return goto('/login', { replace: true });
		hasBusinesses = me.businesses.length > 0;
		yourName ||= me.user.name ?? '';
		acceptTerms = !!me.user.terms_accepted;
		checkGoogle();
		const [tpl, st, mods] = await Promise.all([api.GET('/api/templates/'), api.GET('/api/meta/states/'), api.GET('/api/meta/modules/')]);
		templates = (tpl.data as unknown as Template[] | undefined) ?? [];
		states = st.data ?? [];
		moduleChoices = mods.data ?? [];
		if (picked === null && template === CUSTOM_TEMPLATE) picked = startingModules();
		if (template && !templates.some((x) => x.key === template && x.available)) template = '';
	});

	/** An empty search costs nothing and says whether Google is set up; without it, go straight to the form. */
	async function checkGoogle() {
		try {
			const { data, response } = await api.GET('/api/integrations/google/places/', { params: { query: { q: '', session } } });
			if (response.ok && (data as unknown as SearchBody | undefined)?.available) {
				google = 'on';
				return;
			}
		} catch {
			// unreachable: same as not set up
		}
		google = 'off';
		if (step === 'find') goManual();
	}

	function clearProblems() {
		error = '';
		fields = {};
	}

	function go(next: Step) {
		step = next;
		window.scrollTo({ top: 0 });
	}

	function goManual(note = '') {
		clearProblems();
		googleNote = note;
		place = null;
		editing = true;
		go('details');
	}

	/** "Not this one": forget the place Google gave and what it filled in, so the wrong business never carries over. */
	function searchAgain() {
		clearProblems();
		googleNote = '';
		if (place) {
			place = null;
			editing = false;
			businessName = '';
			template = '';
			location = { ...BLANK, state_code: location.state_code || BLANK.state_code };
		}
		go('find');
	}

	async function pick(hit: PlaceHit) {
		if (picking) return;
		picking = hit.place_id;
		clearProblems();
		try {
			const { data, error: err, response } = await api.GET('/api/integrations/google/places/{place_id}/', {
				params: { path: { place_id: hit.place_id }, query: { session } }
			});
			if (response.status === 503) return goManual(t('onb.find.unavailable'));
			if (!response.ok || !data) {
				error = readError(err).message || t('common.error');
				return;
			}
			prefill(data as unknown as PlaceDetails);
			session = newKey();
			go('details');
		} catch {
			goManual(t('onb.find.unavailable'));
		} finally {
			picking = null;
		}
	}

	function prefill(found: PlaceDetails) {
		place = found;
		editing = false;
		googleNote = '';
		businessName = found.name.slice(0, 120);
		const kind = found.suggested_template;
		if (!templates.length || templates.some((x) => x.key === kind && x.available)) template = kind;
		else template = '';
		location = {
			...location,
			name: areaOf(found),
			address_line1: found.address_line1 ?? '',
			address_line2: found.address_line2 ?? '',
			city: found.city || location.city,
			pincode: found.pincode ?? '',
			state_code: found.state_code || location.state_code,
			phone: found.phone ?? '',
			latitude: found.latitude ?? null,
			longitude: found.longitude ?? null
		};
	}

	async function showProblems() {
		await tick();
		document.querySelector<HTMLElement>('[aria-invalid="true"], #onb-type-problem, #onb-problem')?.focus();
	}

	const isMoreField = (key: string) => MORE_FIELDS.some((f) => key === `location.${f}`);

	function checkDetails(): boolean {
		const f: FieldErrors = {};
		const needed = t('onb.needed');
		// A sensible default: the outlet is called after its city when no area is given.
		if (!location.name.trim() && location.city.trim()) location.name = location.city.trim();
		if (!businessName.trim()) f.name = needed;
		if (!location.name.trim()) f['location.name'] = needed;
		if (!location.city.trim()) f['location.city'] = needed;
		if (!location.state_code) f['location.state_code'] = needed;
		if (location.pincode.trim() && !/^\d{6}$/.test(location.pincode.trim())) f['location.pincode'] = t('onb.loc.pincode_bad');
		fields = f;
		if (!Object.keys(f).length) return true;
		// Something Google did not give (a city, say): open the form so it can be filled in.
		editing = true;
		if (Object.keys(f).some(isMoreField)) moreOpen = true;
		error = t('onb.check');
		showProblems();
		return false;
	}

	function checkType(): boolean {
		if (templates.some((x) => x.key === template && x.available)) return true;
		fields = { template: t('onb.type.needed') };
		showProblems();
		return false;
	}

	function chooseTemplate(key: string) {
		template = key;
		if (key === CUSTOM_TEMPLATE && picked === null) picked = startingModules();
		if (fields.template) fields = { ...fields, template: '' };
	}

	/** What "Not listed" starts with switched on: the template's own suggestion, as far as it can be picked. */
	function startingModules(): string[] {
		const suggested = templates.find((x) => x.key === CUSTOM_TEMPLATE)?.modules ?? [];
		return moduleChoices.length ? suggested.filter((k) => pickable.some((m) => m.key === k)) : [...suggested];
	}

	function toggleModule(key: string) {
		const now = picked ?? [];
		picked = now.includes(key) ? now.filter((k) => k !== key) : [...now, key];
	}

	function checkTools(): boolean {
		if (kind.trim()) return true;
		fields = { business_kind: t('onb.tools.kind_needed') };
		showProblems();
		return false;
	}

	/** Only the words they typed; an empty box keeps the usual word. */
	function ownWords(): Partial<Words> {
		return Object.fromEntries(WORD_KEYS.map((k) => [k, words[k].trim()]).filter(([, v]) => v));
	}

	function next(event: SubmitEvent) {
		event.preventDefault();
		clearProblems();
		if (step === 'details' && checkDetails()) go('type');
		else if (step === 'type' && checkType()) go(custom ? 'tools' : 'you');
		else if (step === 'tools' && checkTools()) go('you');
	}

	function back() {
		clearProblems();
		if (step === 'you') go(custom ? 'tools' : 'type');
		else if (step === 'tools') go('type');
		else if (step === 'type') go('details');
		else if (step === 'details' && steps.includes('find')) searchAgain();
	}

	async function create(event?: SubmitEvent) {
		event?.preventDefault();
		if (busy) return;
		clearProblems();
		if (!yourName.trim()) {
			fields = { your_name: t('onb.needed') };
			return showProblems();
		}
		if (!acceptTerms) {
			error = t('onboarding.terms_required');
			return showProblems();
		}
		busy = true;
		try {
			const me = await api.PATCH('/api/me/', { body: { name: yourName.trim(), accept_terms: true } });
			if (!me.response.ok) {
				const parsed = readError((me as { error?: unknown }).error);
				fields = parsed.fields.name ? { your_name: parsed.fields.name } : {};
				error = parsed.message || (fields.your_name ? '' : t('common.error'));
				return;
			}
			const coord = (n: number | null) => (n === null || n === undefined || Number.isNaN(Number(n)) ? null : Number(n).toFixed(6));
			const { data, error: err } = await api.POST('/api/businesses/', {
				body: {
					name: businessName.trim(),
					template,
					language: i18n.lang,
					google_place_id: place?.place_id ?? '',
					...(custom ? { business_kind: kind.trim(), modules: picked ?? startingModules(), vocabulary: ownWords() } : {}),
					location: {
						name: location.name.trim(),
						address_line1: location.address_line1.trim(),
						address_line2: location.address_line2.trim(),
						city: location.city.trim(),
						pincode: location.pincode.trim(),
						state_code: location.state_code,
						phone: location.phone.trim(),
						gstin: location.gstin.trim().toUpperCase(),
						latitude: coord(location.latitude),
						longitude: coord(location.longitude)
					}
				}
			});
			if (err || !data) {
				const parsed = readError(err);
				fields = parsed.fields;
				error = parsed.message || (Object.keys(parsed.fields).length ? t('onb.check') : t('common.error'));
				// A problem with the business or its address is fixed on the details step, the kind on its own step.
				const keys = Object.keys(parsed.fields);
				if (keys.some((k) => k === 'name' || k.startsWith('location.'))) {
					editing = true;
					if (keys.some(isMoreField)) moreOpen = true;
					go('details');
				} else if (keys.includes('template')) go('type');
				else if (keys.some((k) => k === 'business_kind' || k === 'modules' || k.startsWith('vocabulary'))) go('tools');
				return showProblems();
			}
			try {
				sessionStorage.removeItem(DRAFT_KEY);
			} catch {
				// nothing to clear
			}
			await app.loadMe();
			await app.selectTenant(data.id);
			created = data;
			go('done');
		} catch {
			error = t('onb.offline');
		} finally {
			busy = false;
		}
	}

	const typeLabel = (tpl: Template) => tFirst([`onb.type.label.${tpl.key}`, `template.${tpl.key}`], tpl.label);
	const typeDescription = (tpl: Template) => tFirst([`onb.type.desc.${tpl.key}`, `template.${tpl.key}.desc`], tpl.description);
	/** The kind as it shows on the card and in Settings: their own words for a "Not listed" business. */
	const kindLabel = $derived(chosen ? (custom && kind.trim()) || typeLabel(chosen) : '');

	const title = $derived(
		step === 'find'
			? t('onb.find.title')
			: step === 'details'
				? place && !editing
					? t('onb.details.title_found')
					: t('onb.details.title')
				: step === 'type'
					? t('onb.type.title')
					: step === 'tools'
						? t('onb.tools.title')
						: step === 'you'
							? t('onb.you.title')
							: finished
								? t('onb.done.all_set')
								: t('onb.done.preparing', { business: created?.name ?? businessName.trim() })
	);
	const intro = $derived(
		step === 'find'
			? t('onb.find.intro')
			: step === 'details'
				? place && !editing
					? t('onb.details.intro_found')
					: t('onb.details.intro')
				: step === 'type'
					? suggested?.available
						? t('onb.type.intro_google')
						: t('onb.type.intro')
					: step === 'tools'
						? t('onb.tools.intro')
						: step === 'you'
							? t('onb.you.intro', { business: businessName.trim() })
							: finished
								? t('onb.done.all_set_intro', { business: created?.name ?? '' })
								: t('onb.done.preparing_intro')
	);
	const moreSummary = $derived([location.address_line1, location.pincode, location.gstin].map((x) => x.trim()).filter(Boolean).join(' · '));
	/** A tint of the brand orange, for chosen tiles and the backdrop. */
	const TINT = 'bg-[color-mix(in_oklab,var(--color-nav-heading)_9%,white)]';

	// ---- Sign-up by voice: the tools Vidhura calls (VoicePanel). Each fills the visible form the way a tap would and
	// returns what is filled and what is still missing, so Vidhura knows what to ask next. ----

	type Args = Record<string, unknown>;
	const LANGUAGE_NAMES: Record<string, string> = { en: 'English', hi: 'Hindi', kn: 'Kannada', te: 'Telugu' };
	const englishKind = (key: string) => templates.find((x) => x.key === key)?.label ?? key;
	const stateName = () => states.find((x) => x.code === location.state_code)?.name ?? '';
	const text = (args: Args, key: string) => (typeof args[key] === 'string' ? (args[key] as string).trim() : undefined);

	/** The outlet is called after its city when no area is given (as Continue on the details step does). */
	function settle() {
		if (!location.name.trim() && location.city.trim()) location.name = location.city.trim();
	}

	function missingNow(): string[] {
		const out: string[] = [];
		if (!businessName.trim()) out.push('business name');
		if (!location.city.trim()) out.push('city');
		if (!location.state_code) out.push('state');
		if (!templates.some((x) => x.key === template && x.available)) out.push('kind of business');
		else if (custom && !kind.trim()) out.push('what kind of business it is, in their words');
		if (!yourName.trim()) out.push("the person's own name");
		if (!acceptTerms) out.push('agreeing to the terms of service and privacy policy');
		return out;
	}

	function formNow(extra: Args = {}): Args {
		return {
			ok: true,
			...extra,
			on_screen: step,
			filled: {
				business_name: businessName.trim(),
				found_on_google: !!place,
				outlet_area: location.name.trim(),
				city: location.city.trim(),
				state: stateName(),
				address: [location.address_line1, location.address_line2].map((x) => x.trim()).filter(Boolean).join(', '),
				pincode: location.pincode.trim(),
				phone: location.phone.trim(),
				kind: template ? (custom ? `Not listed: ${kind.trim()}` : englishKind(template)) : '',
				...(custom ? { modules: picked ?? [], words: ownWords() } : {}),
				outlets: outletCount,
				your_name: yourName.trim(),
				language: LANGUAGE_NAMES[i18n.lang] ?? i18n.lang,
				terms_accepted: acceptTerms
			},
			missing: missingNow()
		};
	}

	const fail = (problem: string, note = ''): Args => ({ ...formNow(), ok: false, error: problem, ...(note ? { note } : {}) });

	async function waitFor(check: () => boolean, ms: number) {
		const until = Date.now() + ms;
		while (!check() && Date.now() < until) await new Promise((r) => setTimeout(r, 100));
	}

	function stateCode(said: string): string {
		const want = said.toLowerCase().replace(/[^a-z]/g, '');
		return states.find((x) => x.code === said || x.name.toLowerCase().replace(/[^a-z]/g, '') === want)?.code ?? '';
	}

	async function voiceSearch(args: Args): Promise<Args> {
		const words = text(args, 'query') ?? '';
		if (words.length < 3) return fail('Say the business name and area.');
		await waitFor(() => google !== 'checking', 6000);
		if (google === 'off') return fail("Google search isn't available here.", 'Ask for the name, area and city and call enter_manually.');
		if (step !== 'find') {
			if (place) searchAgain();
			else {
				clearProblems();
				go('find');
			}
		}
		await tick();
		await waitFor(() => !!placeSearch, 2000);
		if (!placeSearch) return fail("The search box isn't showing.");
		const found = await placeSearch.searchNow(words);
		if (found.status === 'unavailable') return fail("Google can't be reached right now.", 'Ask for the name, area and city and call enter_manually.');
		if (found.status === 'failed') return fail("The search didn't work this time.", 'Offer to search again, or to fill it in by hand (enter_manually).');
		const results = found.hits.slice(0, 5).map((h, i) => ({ number: i + 1, name: h.name, address: h.address }));
		return formNow({
			results,
			note: results.length
				? 'The results are on the screen. Say the best match briefly (name and area) and ask if it is theirs.'
				: 'Nothing on Google matches. Ask for anything missing (name, area, city) and call enter_manually.'
		});
	}

	async function voiceChoose(args: Args): Promise<Args> {
		const n = Math.round(Number(args.number));
		const hit = hits[n - 1];
		if (!hit) return fail(hits.length ? `There are ${hits.length} results; pick 1 to ${hits.length}.` : 'Search first (search_business).');
		await pick(hit);
		const found = place as PlaceDetails | null;
		if (!found || found.place_id !== hit.place_id) return fail(error || "Couldn't open that place on Google.", 'Offer to try again, or to fill it in by hand (enter_manually).');
		const suggestion = offered.some((x) => x.key === found.suggested_template) ? found.suggested_template : '';
		return formNow({
			google_suggests_kind: suggestion,
			note: `${found.name} from Google is on the screen. Ask if this is their business${suggestion ? `; Google says it is a ${englishKind(suggestion)}, so ask if that's right` : ''}.`
		});
	}

	function voiceDetails(args: Args, show = true): Args {
		const problems: string[] = [];
		const name = text(args, 'name');
		if (name !== undefined) businessName = name.slice(0, 120);
		const area = text(args, 'area');
		if (area !== undefined) location.name = area.slice(0, 120);
		const city = text(args, 'city');
		if (city !== undefined) location.city = city.slice(0, 80);
		const said = text(args, 'state');
		if (said) {
			const code = stateCode(said);
			if (code) location.state_code = code;
			else problems.push(`"${said}" isn't an Indian state on the list`);
		}
		const address = text(args, 'address');
		if (address !== undefined) location.address_line1 = address.slice(0, 200);
		const pin = text(args, 'pincode');
		if (pin !== undefined) {
			const digits = pin.replace(/\D/g, '');
			if (digits && digits.length !== 6) problems.push('a PIN code has 6 digits');
			else location.pincode = digits;
		}
		const phone = text(args, 'phone');
		if (phone !== undefined) location.phone = phone.replace(/[^\d+]/g, '').slice(0, 20);
		const gstin = text(args, 'gstin');
		if (gstin !== undefined) location.gstin = gstin.replace(/\s/g, '').toUpperCase().slice(0, 15);
		if ([address, pin, phone, gstin].some((x) => x)) moreOpen = true;
		if (place && !editing) editing = true;
		fields = {};
		error = '';
		if (show && step !== 'details') go('details');
		return problems.length ? fail(problems.join('; ')) : formNow();
	}

	function voiceManual(args: Args): Args {
		if (place) {
			businessName = '';
			location = { ...BLANK, state_code: location.state_code || BLANK.state_code };
		}
		goManual();
		return voiceDetails(args, false);
	}

	function voiceKind(args: Args): Args {
		const key = text(args, 'kind') ?? '';
		if (!offered.some((x) => x.key === key)) return fail(`"${key}" isn't one of the kinds.`, 'If it is none of them, use set_not_listed.');
		chooseTemplate(key);
		clearProblems();
		go('type');
		return formNow();
	}

	function voiceNotListed(args: Args): Args {
		const what = (text(args, 'business_kind') ?? '').slice(0, 60);
		if (!what) return fail('Ask what kind of business it is, in their own words.');
		if (!notListed) return fail('"Not listed" is not available.');
		chooseTemplate(CUSTOM_TEMPLATE);
		kind = what;
		const allowed = new Set(pickable.map((m) => m.key));
		if (Array.isArray(args.modules)) picked = args.modules.map(String).filter((k) => allowed.has(k));
		const said = (args.words && typeof args.words === 'object' ? args.words : {}) as Args;
		words = Object.fromEntries(WORD_KEYS.map((k) => [k, (text(said, k) ?? words[k]).slice(0, 40)])) as Words;
		clearProblems();
		go('tools');
		return formNow({ note: 'The tools they switched on are on the screen.' });
	}

	function voiceOutlets(args: Args): Args {
		outletCount = Math.max(1, Math.min(500, Math.round(Number(args.count) || 1)));
		const first = text(args, 'first_outlet_name');
		if (first) location.name = first.slice(0, 120);
		settle();
		const more = outletCount - 1;
		return formNow(
			more
				? { note: `Only the first outlet (${location.name || location.city}) is set up now; the other ${more} can be added later in Settings, Locations. Say so in a few words.` }
				: {}
		);
	}

	function voiceOwner(args: Args): Args {
		const name = (text(args, 'name') ?? '').slice(0, 120);
		if (!name) return fail('Ask for their name.');
		yourName = name;
		if (fields.your_name) fields = { ...fields, your_name: '' };
		settle();
		if (step !== 'you') go('you'); // where the name is: the person sees it land
		return formNow();
	}

	async function voiceLanguage(args: Args): Promise<Args> {
		const code = text(args, 'code') ?? '';
		if (!isLang(code)) return fail('Only English, Hindi, Kannada or Telugu.');
		await app.setLanguage(code);
		return formNow();
	}

	function voiceTerms(): Args {
		acceptTerms = true;
		if (step !== 'you') go('you');
		return formNow();
	}

	function voiceStep(args: Args): Args {
		const want = (text(args, 'step') ?? '') as Step;
		if (!steps.includes(want)) return fail(`"${want}" isn't a step here.`);
		clearProblems();
		go(want);
		return formNow();
	}

	/** What the read-back card shows. */
	function reviewRows(): Review {
		const area = location.name.trim();
		const city = location.city.trim();
		const where = [location.address_line1.trim(), area, city !== area ? city : '', stateName()].filter(Boolean).join(', ');
		const first = area || city;
		return {
			rows: [
				{ label: t('onb.voice.row.business'), value: businessName.trim() },
				{ label: t('onb.voice.row.address'), value: where },
				{ label: t('onb.voice.row.kind'), value: kindLabel },
				{ label: t('onb.voice.row.outlets'), value: outletCount > 1 ? t('onb.voice.outlets_more', { first, more: outletCount - 1 }) : first },
				{ label: t('onb.voice.row.you'), value: yourName.trim() },
				{ label: t('onb.voice.row.language'), value: LANGS.find((l) => l.code === i18n.lang)?.label ?? i18n.lang }
			]
		};
	}

	/** Everything create sends: a change after the read-back means reading it back again. */
	const snapshot = () => JSON.stringify([businessName, template, kind, picked, words, location, yourName, i18n.lang, acceptTerms, outletCount, place?.place_id ?? '']);
	let reviewedAs = $state('');
	const reviewShown = $derived(voiceReview && snapshot() === reviewedAs ? voiceReview : null);

	function voiceReviewTool(): Args {
		settle();
		const missing = missingNow();
		if (missing.length) return fail(`Still needed: ${missing.join(', ')}.`, 'Ask for these first, one at a time.');
		voiceReview = reviewRows();
		reviewedAs = snapshot();
		clearProblems();
		go('you');
		return formNow({
			note: 'The summary is on the screen with a Yes button. Read back the business name, area and city, kind, outlets, their name and the language in one or two sentences, then ask exactly: Shall I set it up?'
		});
	}

	async function voiceCreate(): Promise<Args> {
		if (!reviewShown) return fail('Read everything back first.', 'Call review, read it back, and ask: Shall I set it up?');
		if (!acceptTerms) return fail('They need to agree to the terms of service and privacy policy first.');
		await create();
		if (step === 'done' && created) {
			voiceReview = null;
			// The goodbye takes a few seconds; then the new business's Home opens even if the call stays open.
			setTimeout(openHome, 6000);
			return { ok: true, status: 'created', business: created.name, note: "Say in one short sentence that it's ready and you're opening it, and goodbye. Call no more tools." };
		}
		const problem = error || Object.values(fields).filter(Boolean).join(' ') || "That didn't work.";
		return fail(problem, 'Say what needs fixing in one short sentence and ask for it.');
	}

	const voiceToolList: Record<string, (args: Args) => Args | Promise<Args>> = {
		search_business: voiceSearch,
		choose_business: voiceChoose,
		enter_manually: voiceManual,
		set_details: (args) => voiceDetails(args),
		set_kind: voiceKind,
		set_not_listed: voiceNotListed,
		set_outlets: voiceOutlets,
		set_owner: voiceOwner,
		set_language: voiceLanguage,
		accept_terms: voiceTerms,
		go_to_step: voiceStep,
		review: voiceReviewTool,
		create_business: voiceCreate
	};
	// Once the business exists the conversation is over: no later word ("finalise", "yes") can send the page back to an
	// earlier step. The next stop is the new business's Home.
	const voiceTools: Record<string, (args: Args) => Args | Promise<Args>> = Object.fromEntries(
		Object.entries(voiceToolList).map(([name, run]) => [
			name,
			(args: Args) =>
				step === 'done' && created
					? { ok: false, error: 'The business is already set up.', note: "Say in one short sentence that it's ready and you're opening it, then stop. Call no more tools." }
					: run(args)
		])
	);
	let openingHome = false;
	/** After a spoken set-up, open the new business's Home (the business is already selected by create()). */
	function openHome() {
		if (openingHome || !created) return;
		openingHome = true;
		goto('/app', { replace: true });
	}

	function startVoice() {
		voiceNote = '';
		voiceReview = null;
		voiceOn = true;
	}

	function voiceEnded(why: Ended, retryAfter = 0) {
		voiceOn = false;
		voiceReview = null;
		voiceNote = why === 'typing' || why === 'done' ? '' : why === 'throttled' ? t('onb.voice.throttled', { seconds: retryAfter || 30 }) : t(`onb.voice.${why}`);
		if (step === 'done' && created) openHome();
	}
</script>

<svelte:head><title>{t('onb.page_title')} · {t('app.name')}</title></svelte:head>

{#snippet chevron(dir: 'left' | 'right')}
	<svg viewBox="0 0 20 20" class="size-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
		><path d={dir === 'left' ? 'm12 5-5 5 5 5' : 'm8 5 5 5-5 5'} /></svg
	>
{/snippet}

{#snippet mic(extra: string)}
	<svg viewBox="0 0 24 24" class={extra} fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
		><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M6 11a6 6 0 0 0 12 0M12 17v3" /></svg
	>
{/snippet}

{#snippet checkCircle(extra: string)}
	<svg viewBox="0 0 20 20" class={extra} fill="currentColor" aria-hidden="true"
		><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm3.7 6.2-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.75.75 0 1 1 1.06-1.06l1.47 1.47 3.97-3.97a.75.75 0 1 1 1.06 1.06Z" /></svg
	>
{/snippet}

<!-- Back (a quiet pill) and Continue (a filled pill). Continue looks unavailable until the step is complete, but a tap
     still says what is missing. At the foot of the screen on phones, at the foot of the card on wider screens. -->
{#snippet footer(label: string, accent = false)}
	<div
		class="sticky bottom-0 z-10 -mx-4 mt-auto border-t border-rule/70 bg-paper/90 px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] backdrop-blur-md md:static md:mx-0 md:border-0 md:bg-transparent md:px-0 md:pt-10 md:pb-10 md:backdrop-blur-none"
	>
		<div class="flex items-center gap-3">
			{#if canBack}
				<button
					type="button"
					class="inline-flex min-h-12 shrink-0 items-center gap-1 rounded-full bg-paper pr-5 pl-4 text-sm font-semibold text-ink-2 ring-1 ring-rule-2 transition hover:bg-wash hover:text-ink disabled:opacity-50"
					onclick={back}
					disabled={busy}
				>
					{@render chevron('left')}
					{t('common.back')}
				</button>
			{/if}
			<button
				type="submit"
				class="ml-auto inline-flex min-h-12 flex-1 items-center justify-center gap-2 rounded-full px-7 text-[0.9375rem] font-semibold text-paper shadow-[0_1px_2px_rgb(28_25_23/0.15),0_8px_20px_-10px_rgb(28_25_23/0.5)] transition active:scale-[0.98] md:flex-none
					{accent ? 'bg-accent hover:bg-accent-600' : 'bg-ink hover:bg-ink-2'} {valid ? '' : 'opacity-45 shadow-none'}"
				aria-disabled={!valid || busy}
			>
				{#if busy}<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>{/if}
				{label}
				{#if !busy}{@render chevron('right')}{/if}
			</button>
		</div>
	</div>
{/snippet}

<div class="relative isolate min-h-dvh {voiceOn ? 'overflow-x-clip' : 'overflow-x-hidden'} bg-wash">
	<!-- Backdrop: warm tints of the brand orange fading to cream. -->
	<div class="pointer-events-none absolute inset-0 -z-10 overflow-hidden" aria-hidden="true">
		<div class="absolute -top-56 -left-40 size-[44rem] rounded-full bg-[color-mix(in_oklab,var(--color-nav-heading)_22%,transparent)] blur-[120px]"></div>
		<div class="absolute top-1/3 -right-56 size-[38rem] rounded-full bg-[color-mix(in_oklab,var(--color-accent-200)_60%,transparent)] blur-[130px]"></div>
		<div class="absolute -bottom-40 left-1/4 size-[36rem] rounded-full bg-warning-100/80 blur-[120px]"></div>
	</div>

	<div class="mx-auto flex min-h-dvh w-full max-w-6xl flex-col md:px-6 md:py-6 lg:px-10 lg:py-10">
		<!-- With the voice panel, clip (not hide) so the panel can stay in view while the form scrolls. -->
		<div class="flex flex-1 flex-col {voiceOn ? 'md:overflow-clip' : 'md:overflow-hidden'} md:rounded-[1.75rem] md:bg-paper md:shadow-[0_30px_80px_-30px_rgb(28_25_23/0.35)] md:ring-1 md:ring-rule/80">
			<header class="flex items-center justify-between gap-3 px-4 pt-[calc(0.75rem+env(safe-area-inset-top))] pb-2 md:border-b md:border-rule md:px-7 md:py-4">
				<div class="flex items-center gap-2.5"><Mark size={30} /><span class="font-bold tracking-[-0.01em]">{t('app.name')}</span></div>
				<div class="flex items-center gap-1">
					{#if voiceSupported && !voiceOn && step !== 'done' && step !== steps[0] && templates.length}
						<button
							type="button"
							onclick={startVoice}
							class="inline-flex h-9 items-center gap-1.5 rounded-full px-3 text-sm font-semibold text-ink-2 ring-1 ring-rule-2 transition hover:bg-surface hover:text-ink"
							aria-label={t('onb.voice.start')}
						>
							{@render mic('size-4 shrink-0 text-nav-heading')}
							<span class="hidden sm:inline">{t('onb.voice.start')}</span><span class="sm:hidden">{t('onb.voice.start_short')}</span>
						</button>
					{/if}
					<LanguageSwitcher />
					{#if hasBusinesses && step !== 'done'}
						<a
							href="/app"
							class="grid size-11 place-items-center rounded-full text-slate transition hover:bg-surface hover:text-ink"
							aria-label={t('onb.back_to_app')}
							title={t('onb.back_to_app')}
						>
							<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"
								><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></svg
							>
						</a>
					{/if}
				</div>
			</header>

			<!-- Phones: the steps as a thin progress bar. -->
			<div class="px-4 pt-1 pb-1 {voiceOn ? 'md:px-7 lg:hidden' : 'md:hidden'}" aria-hidden="true">
				<div class="h-1 overflow-hidden rounded-full bg-rule/80">
					<div class="h-full rounded-full bg-nav-heading transition-all duration-500" style="width: {((at + 1) / railSteps.length) * 100}%"></div>
				</div>
				<p class="mt-2 text-xs font-semibold text-slate">{t('onb.step_of', { n: at + 1, total: railSteps.length })} · {t(`onb.steps.${railSteps[at]}`)}</p>
			</div>

			<div
				class="flex flex-1 flex-col {voiceOn
					? 'lg:grid lg:grid-cols-[minmax(21rem,25rem)_minmax(0,1fr)]'
					: 'md:grid md:grid-cols-[15rem_minmax(0,1fr)] lg:grid-cols-[17.5rem_minmax(0,1fr)]'}"
			>
				{#if voiceOn}
					<div class="px-4 pt-3 md:px-7 lg:bg-[#100e0c] lg:p-0">
						<VoicePanel
							tools={voiceTools}
							review={reviewShown}
							done={step === 'done'}
							stepText={t(`onb.steps.${railSteps[at]}`)}
							onyes={voiceCreate}
							onchange={() => (voiceReview = null)}
							onend={voiceEnded}
						/>
					</div>
				{:else}
					<aside class="hidden border-r border-rule bg-linear-to-b from-[color-mix(in_oklab,var(--color-nav-heading)_7%,white)] to-paper px-6 pt-9 pb-7 md:block" aria-label={t('onb.progress')}>
						<Rail steps={railSteps} {at} {place} {template} name={businessName.trim()} kind={kindLabel} />
					</aside>
				{/if}

				<main class="flex min-w-0 flex-1 flex-col px-4 pt-6 md:px-10 md:pt-12 lg:px-16">
					{#key step}
						<!-- The kinds of business get a little more room on wide screens: three tiles a row. -->
						<div class="flex w-full max-w-xl flex-1 flex-col {step === 'type' ? 'xl:max-w-2xl' : ''}" in:fly={enter()}>
							<p class="sr-only">{t('onb.step_of', { n: at + 1, total: railSteps.length })}</p>
							<h1 id="onb-title" class="text-[2.125rem] leading-[1.08] break-words sm:text-[2.75rem]">{title}</h1>
							<p class="mt-3 mb-8 text-[1.0625rem] leading-relaxed text-slate">{intro}</p>

							{#if voiceNote}<div class="mb-5"><Notice kind="info">{voiceNote}</Notice></div>{/if}
							{#if voiceSupported && !voiceOn && step === steps[0] && templates.length}
								<div class="-mt-2 mb-8 flex flex-col items-start gap-2.5 sm:flex-row sm:items-center sm:gap-4">
									<button
										type="button"
										onclick={startVoice}
										class="inline-flex min-h-12 shrink-0 items-center gap-2.5 rounded-full bg-ink pr-5 pl-1.5 text-[0.9375rem] font-semibold text-paper shadow-[0_1px_2px_rgb(28_25_23/0.15),0_8px_20px_-10px_rgb(28_25_23/0.5)] transition hover:bg-ink-2 active:scale-[0.98]"
									>
										<span class="grid size-9 place-items-center rounded-full bg-[radial-gradient(circle_at_35%_30%,#ffb27a,#e32e12_58%,#6b1d0c)] text-paper">
											{@render mic('size-[1.125rem]')}
										</span>
										{t('onb.voice.start')}
									</button>
									<p class="text-sm leading-snug text-slate">{t('onb.voice.start_hint')}</p>
								</div>
							{/if}

							{#if error}<div id="onb-problem" class="mb-5" tabindex="-1"><Notice kind="danger">{error}</Notice></div>{/if}

							{#if step === 'find'}
								<div class="pb-10">
									<PlaceSearch bind:this={placeSearch} {session} {picking} bind:query bind:hits onpick={pick} onmanual={() => goManual()} onunavailable={() => goManual(t('onb.find.unavailable'))} />
									<p class="mt-8 flex items-center gap-2 text-sm text-slate">
										<svg viewBox="0 0 20 20" class="size-4 shrink-0" fill="currentColor" aria-hidden="true"
											><path fill-rule="evenodd" d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm.75 4a.75.75 0 0 0-1.5 0v4c0 .2.08.39.22.53l2.5 2.5a.75.75 0 1 0 1.06-1.06l-2.28-2.28V6Z" clip-rule="evenodd" /></svg
										>
										{t('onb.find.reassure')}
									</p>
								</div>
							{:else if step === 'details'}
								<form class="flex flex-1 flex-col" onsubmit={next} novalidate>
									<div class="flex flex-col gap-5">
										{#if googleNote}<Notice kind="info">{googleNote}</Notice>{/if}

										{#if place && !editing}
											<PlaceCard {place} onedit={() => (editing = true)} onsearch={searchAgain} />
										{:else if place}
											<p class="flex flex-wrap items-center gap-x-2 rounded-xl bg-success-100 px-4 text-sm text-success">
												{@render checkCircle('size-4 shrink-0')}
												<span class="font-semibold">{t('onb.found.linked')}</span>
												{#if place.rating}<span class="tabular">★ {formatNumber(place.rating, 1)}</span>{/if}
												<button type="button" class="ml-auto inline-flex min-h-11 items-center font-semibold underline underline-offset-4" onclick={searchAgain}
													>{t('onb.found.not_mine')}</button
												>
											</p>
										{/if}

										{#if showForm}
											<Field id="businessName" label={t('onboarding.business_name')} error={fields.name}>
												<input id="businessName" class="input h-12 text-base" maxlength="120" autocomplete="organization" bind:value={businessName} aria-invalid={fields.name ? 'true' : undefined} />
											</Field>
											<div class="grid gap-5 sm:grid-cols-2">
												<Field id="locName" label={t('onboarding.location_name')} hint={t('onb.loc.name_hint')} error={fields['location.name']}>
													<input id="locName" class="input h-12 text-base" maxlength="120" placeholder="Indiranagar" bind:value={location.name} aria-invalid={fields['location.name'] ? 'true' : undefined} />
												</Field>
												<Field id="city" label={t('onboarding.city')} error={fields['location.city']}>
													<input id="city" class="input h-12 text-base" maxlength="80" autocomplete="address-level2" placeholder="Bengaluru" bind:value={location.city} aria-invalid={fields['location.city'] ? 'true' : undefined} />
												</Field>
											</div>
											<StatePicker {states} bind:value={location.state_code} error={fields['location.state_code']} />

											<details class="group rounded-2xl ring-1 ring-rule" bind:open={moreOpen}>
												<summary class="flex min-h-14 cursor-pointer list-none items-center justify-between gap-3 rounded-2xl px-4 text-left transition hover:bg-wash">
													<span class="min-w-0 py-2">
														<span class="block font-semibold text-ink-2">{t('onb.details.more')}</span>
														<span class="block truncate text-sm text-slate">{moreSummary && !moreOpen ? moreSummary : t('onb.details.more_hint')}</span>
													</span>
													<svg viewBox="0 0 20 20" class="size-5 shrink-0 text-slate transition group-open:rotate-180" fill="currentColor" aria-hidden="true"
														><path d="M5.2 7.2a.75.75 0 0 1 1.06 0L10 10.94l3.74-3.74a.75.75 0 1 1 1.06 1.06l-4.27 4.27a.75.75 0 0 1-1.06 0L5.2 8.26a.75.75 0 0 1 0-1.06Z" /></svg
													>
												</summary>
												<div class="flex flex-col gap-5 border-t border-rule px-4 pt-4 pb-5">
													<Field id="addr1" label={t('onb.loc.address1')} optional={t('common.optional')} error={fields['location.address_line1']}>
														<input id="addr1" class="input h-12 text-base" maxlength="200" autocomplete="address-line1" bind:value={location.address_line1} aria-invalid={fields['location.address_line1'] ? 'true' : undefined} />
													</Field>
													<Field id="addr2" label={t('onb.loc.address2')} optional={t('common.optional')} error={fields['location.address_line2']}>
														<input id="addr2" class="input h-12 text-base" maxlength="200" autocomplete="address-line2" bind:value={location.address_line2} aria-invalid={fields['location.address_line2'] ? 'true' : undefined} />
													</Field>
													<div class="grid gap-5 sm:grid-cols-2">
														<Field id="pincode" label={t('onb.loc.pincode')} optional={t('common.optional')} error={fields['location.pincode']}>
															<input id="pincode" class="input h-12 text-base tabular" inputmode="numeric" maxlength="6" autocomplete="postal-code" bind:value={location.pincode} aria-invalid={fields['location.pincode'] ? 'true' : undefined} />
														</Field>
														<Field id="phone" label={t('onb.loc.phone')} optional={t('common.optional')} error={fields['location.phone']}>
															<input id="phone" class="input h-12 text-base tabular" type="tel" inputmode="tel" maxlength="20" autocomplete="off" bind:value={location.phone} aria-invalid={fields['location.phone'] ? 'true' : undefined} />
														</Field>
													</div>
													<Field id="gstin" label={t('onboarding.gstin')} optional={t('common.optional')} hint={t('onboarding.gstin_hint')} error={fields['location.gstin']}>
														<input id="gstin" class="input h-12 text-base uppercase" bind:value={location.gstin} maxlength="15" autocomplete="off" aria-invalid={fields['location.gstin'] ? 'true' : undefined} />
													</Field>
												</div>
											</details>
										{/if}
									</div>
									{@render footer(place && !editing ? t('onb.details.yes') : t('common.next'))}
								</form>
							{:else if step === 'type'}
								<form class="flex flex-1 flex-col" onsubmit={next} novalidate>
									<fieldset>
										<legend class="sr-only">{t('onboarding.type')}</legend>
										{#if place && suggested && !suggested.available}
											<div class="mb-4"><Notice kind="info">{t('onb.type.unavailable', { type: templateLabel(suggested.key, suggested.label) })}</Notice></div>
										{/if}
										<div class="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-3">
											{#each offered as tpl (tpl.key)}
												{@const on = template === tpl.key}
												<button
													type="button"
													onclick={() => chooseTemplate(tpl.key)}
													class="relative flex min-h-40 flex-col items-start rounded-2xl p-4 text-left transition active:scale-[0.99] sm:p-5
														{on ? `${TINT} ring-2 ring-nav-heading` : 'bg-paper shadow-sm ring-1 ring-rule hover:shadow-md hover:ring-rule-2'}"
													aria-pressed={on}
												>
													<BusinessMark template={tpl.key} size="lg" />
													<span class="mt-4 block text-[1.0625rem] leading-snug font-semibold text-ink">{typeLabel(tpl)}</span>
													<span class="mt-1 block text-[0.8125rem] leading-snug text-slate">{typeDescription(tpl)}</span>
													{#if place && tpl.key === place.suggested_template}
														<span class="mt-auto pt-3"><span class="rounded-full bg-paper px-2 py-0.5 text-xs font-semibold text-accent-txt ring-1 ring-accent/20">{t('onb.type.suggested')}</span></span>
													{/if}
													{#if on}
														<span class="absolute top-3 right-3 grid size-6 place-items-center rounded-full bg-nav-heading text-paper shadow-sm" aria-hidden="true">
															<svg viewBox="0 0 20 20" class="size-3.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="m5.5 10.5 3 3 6-7" /></svg>
														</span>
													{/if}
												</button>
											{/each}
										</div>
										<!-- Not listed: one slim row under the tiles, dashed like other "add your own" places. -->
										{#if notListed}
											{@const on = custom}
											<button
												type="button"
												onclick={() => chooseTemplate(notListed.key)}
												class="relative mt-3 flex min-h-20 w-full items-center gap-4 rounded-2xl border p-4 text-left transition active:scale-[0.99] sm:mt-4 sm:px-5
													{on ? `${TINT} border-transparent ring-2 ring-nav-heading` : 'border-dashed border-rule-2 bg-paper/70 hover:bg-paper hover:shadow-sm'}"
												aria-pressed={on}
											>
												<BusinessMark template={notListed.key} />
												<span class="min-w-0 flex-1">
													<span class="block text-[1.0625rem] leading-snug font-semibold text-ink">{typeLabel(notListed)}</span>
													<span class="mt-0.5 block text-[0.8125rem] leading-snug text-slate">{typeDescription(notListed)}</span>
												</span>
												{#if on}
													<span class="grid size-6 shrink-0 place-items-center rounded-full bg-nav-heading text-paper shadow-sm" aria-hidden="true">
														<svg viewBox="0 0 20 20" class="size-3.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="m5.5 10.5 3 3 6-7" /></svg>
													</span>
												{:else}
													<span class="shrink-0 text-slate">{@render chevron('right')}</span>
												{/if}
											</button>
										{/if}
										{#if soon.length}
											<p class="mt-4 text-sm text-slate">{t('onb.type.soon', { types: soon.map(typeLabel).join(', ') })}</p>
										{/if}
										{#if fields.template}<p id="onb-type-problem" class="mt-3 text-sm text-danger" role="alert" tabindex="-1">{fields.template}</p>{/if}
									</fieldset>
									{@render footer(t('common.next'))}
								</form>
							{:else if step === 'tools'}
								<form class="flex flex-1 flex-col" onsubmit={next} novalidate>
									<div class="flex flex-col gap-8">
										<Field id="businessKind" label={t('onb.tools.kind')} hint={t('onb.tools.kind_hint')} error={fields.business_kind}>
											<input
												id="businessKind"
												class="input h-12 text-base"
												maxlength="60"
												autocomplete="off"
												placeholder={t('onb.tools.kind_placeholder')}
												bind:value={kind}
												oninput={() => {
													if (fields.business_kind && kind.trim()) fields = { ...fields, business_kind: '' };
												}}
												aria-invalid={fields.business_kind ? 'true' : undefined}
											/>
										</Field>

										<fieldset>
											<legend class="text-sm font-semibold text-ink-2">{t('onb.tools.pick')}</legend>
											<p class="mt-1 text-sm text-slate">{t('onb.tools.pick_hint')}</p>
											<ul class="mt-3 divide-y divide-rule overflow-hidden rounded-2xl bg-paper ring-1 ring-rule">
												{#each pickable as m (m.key)}
													{@const on = (picked ?? []).includes(m.key)}
													<li>
														<button
															type="button"
															role="switch"
															aria-checked={on}
															onclick={() => toggleModule(m.key)}
															class="flex min-h-16 w-full items-center gap-4 px-4 py-3 text-left transition hover:bg-wash sm:px-5"
														>
															<span class="min-w-0 flex-1">
																<span class="block font-semibold text-ink">{tFirst([`onb.tools.name.${m.key}`], moduleLabel(m))}</span>
																<span class="mt-0.5 block text-[0.8125rem] leading-snug text-slate">{tFirst([`onb.tools.about.${m.key}`], m.description)}</span>
															</span>
															<span class="relative h-7 w-12 shrink-0 rounded-full transition {on ? 'bg-nav-heading' : 'bg-rule-2'}" aria-hidden="true">
																<span class="absolute top-1 left-1 size-5 rounded-full bg-paper shadow transition {on ? 'translate-x-5' : ''}"></span>
															</span>
														</button>
													</li>
												{/each}
											</ul>
											{#if fields.modules}<p class="mt-2 text-sm text-danger" role="alert">{fields.modules}</p>{/if}
											{#if included.length}
												<div class="mt-3 rounded-2xl bg-wash px-4 py-3.5 ring-1 ring-rule sm:px-5">
													<p class="text-sm font-semibold text-ink-2">{t('onb.tools.included')}</p>
													<ul class="mt-2 flex flex-wrap gap-1.5">
														{#each included as m (m.key)}
															<li class="inline-flex items-center gap-1 rounded-full bg-paper py-1 pr-2.5 pl-1.5 text-xs font-medium text-ink-2 ring-1 ring-rule">
																{@render checkCircle('size-3.5 shrink-0 text-nav-heading')}
																{tFirst([`onb.tools.name.${m.key}`], moduleLabel(m))}
															</li>
														{/each}
													</ul>
												</div>
											{/if}
										</fieldset>

										<fieldset>
											<legend class="text-sm font-semibold text-ink-2">{t('onb.tools.words')}</legend>
											<p class="mt-1 text-sm text-slate">{t('onb.tools.words_hint')}</p>
											<div class="mt-3 grid gap-4 sm:grid-cols-2">
												{#each WORD_KEYS as key (key)}
													<Field id="word-{key}" label={t(`onb.tools.word.${key}`)} error={fields[`vocabulary.${key}`]}>
														<input
															id="word-{key}"
															class="input h-12 text-base"
															maxlength="40"
															autocomplete="off"
															placeholder={t(`onb.tools.default.${key}`)}
															bind:value={words[key]}
															aria-invalid={fields[`vocabulary.${key}`] ? 'true' : undefined}
														/>
													</Field>
												{/each}
											</div>
										</fieldset>
									</div>
									{@render footer(t('common.next'))}
								</form>
							{:else if step === 'you'}
								<form class="flex flex-1 flex-col" onsubmit={create} novalidate>
									<div class="flex flex-col gap-5">
										<div class="flex items-center gap-3.5 rounded-2xl {TINT} px-4 py-3.5 ring-1 ring-[color-mix(in_oklab,var(--color-nav-heading)_18%,white)]">
											<BusinessMark {template} />
											<p class="min-w-0 leading-tight">
												<span class="block truncate font-semibold text-ink" title={businessName.trim()}>{businessName.trim()}</span>
												<span class="mt-0.5 block truncate text-sm text-slate"
													>{[kindLabel, location.name.trim(), location.city.trim() !== location.name.trim() ? location.city.trim() : ''].filter(Boolean).join(' · ')}</span
												>
												{#if outletCount > 1}
													<span class="mt-0.5 block text-sm text-slate">{t('onb.voice.outlets_more', { first: location.name.trim() || location.city.trim(), more: outletCount - 1 })}</span>
												{/if}
											</p>
										</div>
										<Field id="yourName" label={t('onboarding.your_name')} error={fields.your_name}>
											<input id="yourName" class="input h-12 text-base" maxlength="120" bind:value={yourName} autocomplete="name" aria-invalid={fields.your_name ? 'true' : undefined} />
										</Field>
										<label class="flex min-h-12 cursor-pointer items-start gap-3 rounded-xl bg-wash p-3.5 text-sm text-ink-2 ring-1 ring-rule">
											<input type="checkbox" class="mt-px size-5 shrink-0 cursor-pointer accent-ink" bind:checked={acceptTerms} />
											<span>
												{t('onboarding.terms_before')}
												<a href="/legal/terms" target="_blank" class="font-semibold text-ink underline underline-offset-2">{t('legal.terms')}</a>
												{t('onboarding.terms_and')}
												<a href="/legal/privacy" target="_blank" class="font-semibold text-ink underline underline-offset-2">{t('legal.privacy')}</a>{t('onboarding.terms_after')}
											</span>
										</label>
									</div>
									{@render footer(busy ? t('onb.you.creating') : t('onboarding.create'), true)}
								</form>
							{:else if step === 'done' && created}
								<div class="flex flex-1 flex-col">
									<Finish {template} {place} gstin={location.gstin} bind:ready={finished} />
									<div
										class="sticky bottom-0 z-10 -mx-4 mt-auto border-t border-rule/70 bg-paper/90 px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] backdrop-blur-md md:static md:mx-0 md:border-0 md:bg-transparent md:px-0 md:pt-10 md:pb-10 md:backdrop-blur-none"
									>
										<a
											href="/app"
											class="ml-auto flex min-h-12 w-full items-center justify-center gap-2 rounded-full bg-accent px-7 text-[0.9375rem] font-semibold text-paper shadow-[0_1px_2px_rgb(28_25_23/0.12),0_8px_20px_-10px_rgb(227_46_18/0.7)] transition hover:bg-accent-600 active:scale-[0.98] md:w-fit"
										>
											{t('onb.done.open')}
											{@render chevron('right')}
										</a>
									</div>
								</div>
							{/if}
						</div>
					{/key}
				</main>
			</div>
		</div>
	</div>
</div>
