// What several marketing tabs share: who can be messaged (audiences, with the price of one message), the offers, and
// the email list. One instance lives on the Marketing page, so nothing carries over to another business.
import { api } from '#lib/api/client.ts';
import { run, sayProblem, type Audience, type AudienceKey, type Contact, type Contacts, type EmailAudience, type Offer } from './marketing.ts';

type Load = 'idle' | 'loading' | 'ready' | 'error';

export class MarketingData {
	audiences = $state<Audience[]>([]);
	price = $state(0);
	audiencesState = $state<Load>('idle');
	audiencesError = $state('');
	offers = $state<Offer[]>([]);
	offersState = $state<Load>('idle');
	offersError = $state('');
	contacts = $state<Contacts | null>(null);
	contactsState = $state<Load>('idle');
	contactsError = $state('');

	#audiences: Promise<void> | null = null;
	#offers: Promise<void> | null = null;
	#contacts: Promise<void> | null = null;

	/** Customers who said yes to offers, and all customers. */
	optedIn = $derived(this.audiences[0]?.opted_in ?? 0);
	customers = $derived(this.audiences[0]?.customers ?? 0);
	activeOffers = $derived(this.offers.filter((o) => o.is_active !== false));

	audience(key: AudienceKey | '' | null | undefined): Audience | undefined {
		return key ? this.audiences.find((a) => a.key === key) : undefined;
	}

	/** Whether emails really go out; until email is connected they are kept as previews. */
	emailReady = $derived(this.contacts?.email_ready ?? false);
	emailAudiences = $derived<EmailAudience[]>(this.contacts?.audiences ?? []);
	subscribed = $derived(this.contacts?.subscribed ?? 0);

	emailAudience(key: AudienceKey | '' | null | undefined): EmailAudience | undefined {
		return key ? this.emailAudiences.find((a) => a.key === key) : undefined;
	}

	offer(id: string | null | undefined): Offer | undefined {
		return id ? this.offers.find((o) => o.id === id) : undefined;
	}

	/** Resolves once the audiences are in (or failed); a second caller waits for the same request. */
	loadAudiences(force = false): Promise<void> {
		if (this.#audiences) return this.#audiences;
		if (!force && this.audiencesState === 'ready') return Promise.resolve();
		this.audiencesState = 'loading';
		this.#audiences = run(api.GET('/api/marketing/audiences/')).then((res) => {
			this.#audiences = null;
			if (res.data) {
				const body = res.data as unknown as { audiences: Audience[]; message_price_paise: number };
				this.audiences = body.audiences;
				this.price = body.message_price_paise ?? 0;
				this.audiencesState = 'ready';
				this.audiencesError = '';
			} else {
				this.audiencesState = 'error';
				this.audiencesError = sayProblem(res.problem);
			}
		});
		return this.#audiences;
	}

	loadOffers(force = false): Promise<void> {
		if (this.#offers) return this.#offers;
		if (!force && this.offersState === 'ready') return Promise.resolve();
		this.offersState = 'loading';
		this.#offers = run(api.GET('/api/marketing/offers/')).then((res) => {
			this.#offers = null;
			if (res.data) {
				this.offers = res.data;
				this.offersState = 'ready';
				this.offersError = '';
			} else {
				this.offersState = 'error';
				this.offersError = sayProblem(res.problem);
			}
		});
		return this.#offers;
	}

	/** The email list and its audiences (GET /marketing/contacts/). */
	loadContacts(force = false): Promise<void> {
		if (this.#contacts) return this.#contacts;
		if (!force && this.contactsState === 'ready') return Promise.resolve();
		this.contactsState = 'loading';
		this.#contacts = run(api.GET('/api/marketing/contacts/')).then((res) => {
			this.#contacts = null;
			if (res.data) {
				this.contacts = res.data as unknown as Contacts;
				this.contactsState = 'ready';
				this.contactsError = '';
			} else {
				this.contactsState = 'error';
				this.contactsError = sayProblem(res.problem);
			}
		});
		return this.#contacts;
	}

	/** An email just added by hand: on the list straight away, counts fixed by the next load. */
	putContact(contact: Contact): void {
		if (!this.contacts) return;
		const list = this.contacts.contacts.filter((c) => c.id !== contact.id);
		this.contacts.contacts = [contact, ...list];
	}

	/** Put a saved offer in place (or add it, newest first). */
	putOffer(offer: Offer): void {
		const i = this.offers.findIndex((o) => o.id === offer.id);
		if (i === -1) this.offers = [offer, ...this.offers];
		else this.offers[i] = offer;
	}
}
