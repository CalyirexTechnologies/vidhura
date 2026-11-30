// Counter mode: a shared device linked to one location. Its device token lives only on that device.
const DEVICE_KEY = 'eq.device';
const COUNTER_KEY = 'eq.counter';

function read(key: string): string | null {
	try {
		return localStorage.getItem(key);
	} catch {
		return null;
	}
}

function write(key: string, value: string | null): void {
	try {
		if (value) localStorage.setItem(key, value);
		else localStorage.removeItem(key);
	} catch {
		// best effort only
	}
}

export const deviceToken = () => read(DEVICE_KEY);
export const setDeviceToken = (token: string | null) => write(DEVICE_KEY, token);
export const isCounter = () => read(COUNTER_KEY) === '1';
export const setCounter = (on: boolean) => write(COUNTER_KEY, on ? '1' : null);

/** Lock a shared device after this long without a touch (decision: 2 minutes). */
export const IDLE_LOCK_MS = 2 * 60 * 1000;
