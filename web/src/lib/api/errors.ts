// DRF errors look like {detail: "..."} or {field: ["..."], nested: {field: ["..."]}}.
export type FieldErrors = Record<string, string>;

export function readError(error: unknown): { message: string; fields: FieldErrors } {
	const fields: FieldErrors = {};
	let message = '';
	const walk = (value: unknown, path: string) => {
		if (Array.isArray(value)) {
			const text = value.filter((v) => typeof v === 'string').join(' ');
			if (text) assign(path, text);
			value.filter((v) => typeof v === 'object' && v).forEach((v) => walk(v, path));
		} else if (value && typeof value === 'object') {
			for (const [key, inner] of Object.entries(value as Record<string, unknown>)) {
				walk(inner, path ? `${path}.${key}` : key);
			}
		} else if (typeof value === 'string') {
			assign(path, value);
		}
	};
	const assign = (path: string, text: string) => {
		if (!path || path === 'detail' || path === 'non_field_errors') message = message ? `${message} ${text}` : text;
		else fields[path] = text;
	};
	// A server error page (HTML) or a long raw text is never shown as it is: say it plainly instead.
	if (typeof error === 'string' && (/^\s*</.test(error) || error.length > 300)) {
		return { message: 'Something went wrong on our side. Please try again in a moment.', fields };
	}
	walk(error, '');
	return { message, fields };
}
