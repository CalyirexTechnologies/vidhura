// Focus mode answers "yes" and "no" itself when Vidhura has just asked for approval, without another AI call.
// Only a short answer counts ("yes", "haan ji, kar do", "save them", "no, cancel it"). Anything with more to it ("change it to
// two coffees", "no, make it 2") goes to the AI as a normal message.

export type YesNo = 'yes' | 'no';

const YES = [
	'yes',
	'yeah',
	'yea',
	'yep',
	'yup',
	'ya',
	'ok',
	'okay',
	'okey',
	'sure',
	'confirm',
	'confirmed',
	'do it',
	'go ahead',
	'go on',
	'save',
	'save all',
	'save them',
	'save them all',
	'save both',
	'save the draft',
	'save as a draft',
	'save as draft',
	'save it as a draft',
	'save the draft post',
	'approve',
	'approved',
	'haan',
	'haa',
	'ha',
	'han',
	'hanji',
	'haanji',
	'theek hai',
	'thik hai',
	'theek he',
	'ठीक है',
	'ठीक',
	'हाँ',
	'हां',
	'हा',
	'हाँ जी',
	'ಹೌದು',
	'ಸರಿ',
	'ಓಕೆ',
	'అవును',
	'సరే',
	'ఓకే',
	'ओके'
];

const NO = [
	'no',
	'nope',
	'nah',
	'cancel',
	'cancel it',
	'stop',
	"don't",
	'dont',
	'do not',
	'not now',
	"don't save",
	'dont save',
	'do not save',
	'discard',
	'throw away',
	'throw it away',
	'throw them away',
	'nahi',
	'nahin',
	'nai',
	'mat',
	'rehne do',
	'rahne do',
	'नहीं',
	'नही',
	'मत',
	'रहने दो',
	'कैंसल',
	'ಬೇಡ',
	'ಬೇಡಾ',
	'ಕ್ಯಾನ್ಸಲ್',
	'వద్దు',
	'క్యాన్సిల్'
];

/** Words that may come with a yes or a no without changing it: "yes please", "haan ji kar do", "no thanks". */
const FILLER = new Set([
	// Sounds around an answer ("ah, save them": a spoken "haan" is sometimes heard as "ah").
	'ah',
	'aah',
	'oh',
	'uh',
	'um',
	'umm',
	'hmm',
	'well',
	'so',
	'please',
	'pls',
	'plz',
	'ji',
	'jee',
	'it',
	'that',
	'this',
	'sir',
	'madam',
	'maam',
	'thanks',
	'thank',
	'you',
	'now',
	'and',
	'then',
	'just',
	'fine',
	'karo',
	'kar',
	'kardo',
	'do',
	'dijiye',
	'kariye',
	'जी',
	'कर',
	'करो',
	'दो',
	'कर दो',
	'दीजिए',
	'कीजिए',
	'मा',
	'ಮಾಡಿ',
	'ಬಿಡಿ',
	'చేయి',
	'చేయండి',
	'అండి'
]);

/** Lower case, no punctuation (Indian scripts keep their vowel signs), single spaces. */
export function normalise(text: string): string {
	return text
		.toLowerCase()
		.replace(/[’‘`]/g, "'")
		.replace(/[^\p{L}\p{M}\p{N}' ]+/gu, ' ')
		.replace(/\s+/g, ' ')
		.trim();
}

const split = (phrase: string) => normalise(phrase).split(' ');
// Longest phrases first, so "do not" wins over "do" and "theek hai" over "hai".
const PHRASES: { words: string[]; means: YesNo }[] = [
	...YES.map((p) => ({ words: split(p), means: 'yes' as const })),
	...NO.map((p) => ({ words: split(p), means: 'no' as const }))
].sort((a, b) => b.words.length - a.words.length);

/** 'yes', 'no', or null when the answer says more than that (or is both). */
export function yesOrNo(text: string): YesNo | null {
	const words = normalise(text).split(' ').filter(Boolean);
	if (!words.length || words.length > 8) return null;
	let yes = false;
	let no = false;
	for (let i = 0; i < words.length; ) {
		const hit = PHRASES.find((p) => p.words.every((w, k) => words[i + k] === w));
		if (hit) {
			if (hit.means === 'yes') yes = true;
			else no = true;
			i += hit.words.length;
		} else if (FILLER.has(words[i])) i++;
		else return null; // something else was said: let the AI read it
	}
	if (yes === no) return null;
	return yes ? 'yes' : 'no';
}
