# Demo script: 3 minutes, on fresh input

Everything below runs live on new input: a new customer, a new amount, a new spreadsheet, the live camera. Open the
app at http://127.0.0.1:4173 and sign in as the owner of **Morning Mist Café**. Open Focus a minute early (live voice
can take a few seconds to connect).

| Time | Show | Say or do | What it proves |
|---|---|---|---|
| 0:00 | Home | "This is a real café's day: bills, staff, stock and money in one app." Point at **Needs you now**. | One system, real data, AI feed from the business's own records |
| 0:15 | Focus (orb) | "Create a bill for a new customer, Asha, 90000 05555, website maintenance, ₹5,000, no GST, collect by UPI." | Several details in one sentence, a new customer added and linked |
| 0:35 | Focus | "Actually make it ₹6,000." → "Confirm." | Mid-way change; the QR swaps to the new total |
| 0:50 | QR card | "Customer paid, test mode." | Paid only on the provider's word (sandbox); final bill appears |
| 1:00 | Focus | "Send it on WhatsApp." → "Yes, send it." | Real send through the linked number; the card shows the real status ("held" for a number not on the test allow-list, delivered ticks for an allowed one) |
| 1:15 | Ask Vidhura | Drop a fresh Excel price list (3–4 new dishes) → **Approve all**. | Excel in, records out, through the same API as the screens |
| 1:35 | Cameras | The live CCTV tile; someone sits at the table; **Today's visits** shows "sat … party of 1". On Tables, Table 3 says "Camera: occupied". | Edge AI on a real camera, joined to the till: sat → order, bill → left |
| 2:05 | Reports → For your CA | Download the month's accounts pack. | GSTR-1/3B figures, registers, dues and P&L as spreadsheets |
| 2:20 | Focus | "How were today's sales? Email the report to me." → "Yes." | Real figures, real email (accepted by Gmail) |
| 2:35 | Close | "Every action you saw went through the same API as the buttons, with permissions, an audit log and a yes first. Payments are confirmed only by the provider." | Safety and honesty |

## Backup lines if something is slow
- Voice slow to connect: "The live voice model is shared; here it is typed." Use the keyboard button in Focus.
- WhatsApp shows "held": "In testing only allowed numbers receive messages; this one isn't on the list, so nothing
  was sent, and the app says so."
- Camera: if nobody can sit at the table, show **Today's visits** from earlier and the Tables badge.

## Before going live
- Use the steady copy (port 4173), not the development server.
- Stop any other voice testing (the realtime rate limit is shared).
- Check the WhatsApp bridge shows **linked** in Settings → WhatsApp and the CCTV tile is live in Cameras.
