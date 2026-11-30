// Google Places while signing up (backend integrations/google.py). The API schema leaves these as plain objects.

/** One search result: GET /api/integrations/google/places/?q=&session= */
export type PlaceHit = { place_id: string; name: string; address: string };

export type PlaceSearch = { available: boolean; results: PlaceHit[] };

/** One place: GET /api/integrations/google/places/{place_id}/?session= */
export type PlaceDetails = {
	place_id: string;
	name: string;
	address_line1: string;
	address_line2: string;
	city: string;
	pincode: string;
	state_code: string;
	latitude: number | null;
	longitude: number | null;
	phone: string;
	hours: string[];
	maps_url: string;
	rating: number | null;
	rating_count: number;
	primary_type: string;
	suggested_template: string;
};

/** The location's everyday name: the area ("Basavanagudi"), else the city. */
export function areaOf(place: PlaceDetails): string {
	const parts = (place.address_line2 || '')
		.split(',')
		.map((p) => p.trim())
		.filter((p) => p && !/^\d+$/.test(p));
	return (parts.at(-1) || place.city || place.name).slice(0, 120);
}

/** Google gives the week Monday first: "Monday: 7:00 AM – 10:00 PM". Today's line, split into day and hours. */
export function hoursToday(hours: string[], now = new Date()): { day: string; times: string } | null {
	const line = hours[(now.getDay() + 6) % 7];
	return line ? splitHours(line) : null;
}

export function splitHours(line: string): { day: string; times: string } {
	const at = line.indexOf(':');
	return at === -1 ? { day: '', times: line } : { day: line.slice(0, at).trim(), times: line.slice(at + 1).trim() };
}

/** "+918026677588" -> "+91 80266 77588" for reading; anything else as it is. */
export function phoneText(phone: string): string {
	return /^\+91\d{10}$/.test(phone) ? `+91 ${phone.slice(3, 8)} ${phone.slice(8)}` : phone;
}
