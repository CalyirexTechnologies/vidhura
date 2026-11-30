// Vidhura's WhatsApp bridge: sends messages from the business's own WhatsApp number through WhatsApp Web
// (WPPConnect). The number is linked once by scanning a QR code in Vidhura → Settings → WhatsApp.
// Listens only on this computer; every request must carry the shared token (X-Bridge-Token).
const http = require('http');
const path = require('path');
const wppconnect = require('@wppconnect-team/wppconnect');

const PORT = Number(process.env.BRIDGE_PORT || 21465);
const TOKEN = process.env.BRIDGE_TOKEN || '';
const BROWSER = process.env.BROWSER_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';

let client = null;
let state = 'starting'; // starting | qr | connected | disconnected | error
let qr = null; // data:image/png;base64,... while waiting to be scanned
let phone = null;
let lastError = '';
let starting = false;
// WhatsApp's ack for each message we sent (-1 failed, 0 clock, 1 sent, 2 delivered, 3 read), newest kept.
const acks = new Map();
const idOf = (m) => {
	const id = m && m.id;
	return id ? String(id._serialized || id) : null;
};

// WhatsApp Web can say "disconnected" for a moment and then carry on; ask the page itself before refusing.
async function refreshState() {
	if (!client || state === 'connected') return;
	try {
		if ((await client.getConnectionState()) === 'CONNECTED') {
			state = 'connected';
			qr = null;
		}
	} catch {
		/* the page is gone: stay disconnected */
	}
}

function start() {
	if (starting) return;
	starting = true;
	state = 'starting';
	wppconnect
		.create({
			session: 'vidhura',
			headless: true,
			useChrome: false,
			logQR: false,
			updatesLog: false,
			disableWelcome: true,
			autoClose: 0, // wait for the QR as long as it takes
			folderNameToken: path.join(__dirname, 'tokens'),
			puppeteerOptions: { executablePath: BROWSER, args: ['--no-sandbox', '--disable-gpu'] },
			catchQR: (base64) => {
				qr = base64;
				state = 'qr';
			},
			statusFind: (status) => {
				if (['isLogged', 'qrReadSuccess', 'inChat'].includes(status)) {
					state = 'connected';
					qr = null;
				} else if (status === 'notLogged') state = 'qr';
				else if (['browserClose', 'disconnectedMobile', 'serverClose', 'autocloseCalled', 'qrReadFail', 'deleteToken'].includes(status)) {
					state = 'disconnected';
				}
			}
		})
		.then(async (c) => {
			client = c;
			state = 'connected';
			qr = null;
			try {
				c.onAck((a) => {
					const id = idOf(a);
					if (id && typeof a.ack === 'number') {
						acks.set(id, a.ack);
						if (acks.size > 5000) acks.delete(acks.keys().next().value);
					}
				});
				c.onStateChange((s) => {
					if (s === 'CONNECTED') state = 'connected';
					else if (['CONFLICT', 'UNPAIRED', 'UNPAIRED_IDLE', 'UNLAUNCHED'].includes(s)) state = 'disconnected';
				});
			} catch {
				/* older WPPConnect: statuses come from getMessageById only */
			}
			try {
				const wid = await c.getWid();
				phone = String(wid || '').split('@')[0] || null;
			} catch {
				phone = null;
			}
		})
		.catch((e) => {
			lastError = String((e && e.message) || e).slice(0, 300);
			state = 'error';
		})
		.finally(() => {
			starting = false;
		});
}

const chatId = (to) => {
	const digits = String(to || '').replace(/\D/g, '');
	return (digits.length === 10 ? `91${digits}` : digits) + '@c.us';
};

function send(res, code, body) {
	res.writeHead(code, { 'Content-Type': 'application/json' });
	res.end(JSON.stringify(body));
}

function readJson(req) {
	return new Promise((resolve) => {
		let raw = '';
		req.on('data', (c) => {
			raw += c;
			if (raw.length > 12_000_000) req.destroy();
		});
		req.on('end', () => {
			try {
				resolve(JSON.parse(raw || '{}'));
			} catch {
				resolve({});
			}
		});
	});
}

http
	.createServer(async (req, res) => {
		if (TOKEN && req.headers['x-bridge-token'] !== TOKEN) return send(res, 401, { error: 'Not allowed.' });
		const url = req.url.split('?')[0];
		try {
			if (req.method === 'GET' && url === '/status') {
				await refreshState();
				return send(res, 200, { state, phone, error: lastError });
			}
			if (req.method === 'GET' && url === '/message') {
				// How far one message we sent got: WhatsApp's own ack, from the page, else the last one heard.
				const id = new URL(req.url, 'http://bridge').searchParams.get('id');
				if (!id) return send(res, 400, { error: 'No id.' });
				if (!client) return send(res, 409, { error: 'WhatsApp is not linked.' });
				let ack = acks.has(id) ? acks.get(id) : null;
				try {
					const m = await client.getMessageById(id);
					if (m && typeof m.ack === 'number') ack = m.ack;
				} catch {
					/* not in the page any more: keep the last ack heard */
				}
				return send(res, 200, { id, ack });
			}
			if (req.method === 'GET' && url === '/qr') return send(res, 200, { state, qr });
			if (req.method === 'POST' && url === '/start') {
				if (state !== 'connected') start();
				return send(res, 200, { state });
			}
			if (req.method === 'POST' && url === '/logout') {
				if (client) await client.logout().catch(() => {});
				if (client) await client.close().catch(() => {});
				client = null;
				phone = null;
				state = 'disconnected';
				return send(res, 200, { state });
			}
			if (req.method === 'POST' && (url === '/send' || url === '/send-file')) {
				await refreshState();
				if (!client || state !== 'connected') return send(res, 409, { error: 'WhatsApp is not linked.' });
				const body = await readJson(req);
				if (!body.to) return send(res, 400, { error: 'No number.' });
				const result =
					url === '/send'
						? await client.sendText(chatId(body.to), String(body.text || '').slice(0, 4000))
						: await client.sendFileFromBase64(chatId(body.to), body.base64, body.filename || 'file', body.caption || '');
				const id = idOf(result) || (result && result.to) || null;
				const ack = result && typeof result.ack === 'number' ? result.ack : id && acks.has(id) ? acks.get(id) : null;
				return send(res, 200, { ok: true, id, ack });
			}
			return send(res, 404, { error: 'Not found.' });
		} catch (e) {
			return send(res, 502, { error: String((e && e.message) || e).slice(0, 300) });
		}
	})
	.listen(PORT, '127.0.0.1', () => {
		console.log(`WhatsApp bridge on http://127.0.0.1:${PORT}`);
		start();
	});
