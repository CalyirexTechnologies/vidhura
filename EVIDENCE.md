# Evidence of results

Everything here was run on 22 Nov 2026 against the working app. Business data is fictional (see
[HONEST_NOTE.md](HONEST_NOTE.md)). The integrations listed as live were exercised for real.

## 1. Automated tests
| Suite | What it covers | Result |
|---|---|---|
| Backend (pytest, 60 files) | Tenant isolation (row-level security), GST maths and place of supply, bill series, refunds and credit notes, the CA pack, idempotent payments (a double tap or a double "yes" makes one bill), amount bills, voice operations, voice parity, messaging, email reports and campaigns, cameras, edge table visits, workflows and suggestions | **412 passed, 0 failed** (full run, 22 Nov) |
| Web (svelte-check, TypeScript types generated from the API schema) | Every screen and component | 0 errors |
| Voice parity (a test, not a claim) | Every data-changing API endpoint is either reachable by voice or excluded with a written reason; a new endpoint without one fails the build | **154 of 230** write actions reachable by voice; 76 excluded with reasons (sign-in, device PINs, file uploads, guest pages, WhatsApp QR linking, internal AI plumbing) |

## 2. Live tests on the running app
**Screens (Playwright, real browser):**
- 342 screen loads: 9 roles (owner, manager, cashier, kitchen, server, accountant, salon front desk, gym owner, salon owner) × 38 screens, with every tab clicked.
- 41 loads at phone width and 96 permission checks.
- 45 end-to-end flows with 110 steps, all passing: sell, hold and resume, discount, cash and UPI, refund, kitchen states, tables, menu, stock purchase and reversal, purchase order, expenses, rota and leave, to-do with proof photo, licences, CA pack download, settings.
- Three problems found by the suite were fixed the same morning: a Home crash on duplicate feed cards, a stale API copy, and a broken redirect.

**Voice (the real OpenAI Realtime model, every tool run for real):**
- **Sweep:** 60 voice cases and 5 scenarios, typed and spoken (recorded speech played into a real browser's microphone).
- **Fix and re-run:** 18 failures were fixed and re-run, and 17 of the 18 now pass. Examples: the wrong bill sent, an English line in a Telugu reply, regulars without names, a cash drawer with no closer.
- **Billing by voice, live:**

  | Said | Reply |
  |---|---|
  | "Create a bill for Rahul." | "What's the bill for?" |
  | "Website maintenance." | "How much is it?" |
  | "₹5,000." | "GST on top, included, or none?" |
  | "No GST." | "Confirm it, or change something?" |
  | "Confirm." | "How would you like to receive payment?" |
  | "UPI." | A real Cashfree sandbox QR appears. |
  | Test payment made | "Payment received. Bill INDI/2627/01788. Shall I send it to Rahul on WhatsApp?" |
  | "Yes, send it." | Held honestly: that number isn't on the test allow-list. |

- **The same flow in one sentence**, followed by "actually change it to ₹6,000": no repeated questions, and the QR swaps to the new total.
- **Duplicate protection:** a repeated "approve it" never makes a second bill. This is backed by a database lock and covered by tests.
- **Languages:** Hindi, Kannada and Telugu replies come in their own script. Hinglish stays Hinglish.

## 3. Outputs on new data
**GST / CA accounts pack (October 2026, demo café):**

| Figure | Naive estimate | Vidhura |
|---|---|---|
| GST payable | ₹7,186.70 (output tax minus all input credit) | **₹11,793.91** |

Vidhura's figure is output tax ₹8,733.91 plus 18% reverse charge on rent paid to an unregistered landlord (₹3,060). Input credit of ₹4,607.21 is shown as not claimable for a 5% restaurant. A 10-page worked-cases PDF traces 24 cases to bill and credit-note numbers.
- **Excel import:** an .xlsx sheet is read in-house (text, numbers, dates) and turned into drafts for the right table. Approving saves through the same API as the screens. Tested with a generated workbook.
- **Camera dress-code checks** on a 4-scene test clip:

  | Scene | Result |
  |---|---|
  | No gloves | Flagged, 0.97 |
  | No cap or apron | Uniform 0.96, hair 0.99 |
  | Wristwatch | Flagged, 0.94 |
  | Fully compliant cook | No alert (after one prompt fix; before it, one false "no gloves") |

- **Real CCTV, edge AI:**
  - Frigate on a Jetson detected a person sitting at the camera's table zone at **09:14:12** (confidence 0.84).
  - After the 60-second guest rule, Vidhura created a table visit for **Table 3** (party of 1).
  - Table 3 was billed at **09:27**, so the visit shows **sat → order ≈ 13 min**.
  - The Tables board showed "Camera: occupied" at the same time.

## 4. Integrations, verified live
| Integration | Evidence |
|---|---|
| WhatsApp (linked business number) | Two real messages, a payment reminder and a bill PDF, delivered, with WhatsApp's own ack 2, at 07:14 and 07:17. A number not on the allow-list was held and shown as held. A retried send with the same key replayed and sent nothing. |
| Email (Gmail SMTP) | A test email and the end-of-day sales report accepted by smtp.gmail.com for the owner's address. The evening report is scheduled daily at 21:30 India time. |
| Cashfree UPI (sandbox) | QR created for the exact bill total, polled, and settled through the labelled test path. A changed bill withdraws the old QR. |
| OpenAI Realtime (Focus) | Full-duplex voice with barge-in; cost metered per reply (about ₹4–6 per spoken question). |
| Frigate on Jetson (edge) | Live frames and person events read through an encrypted SSH tunnel. Device load measured: CPU cores at 1–11%, 2.7 of 7.5 GB RAM, about 4 W. |

## 5. Data persists
PostgreSQL holds everything. Every business table (102 of them) is sealed per business by forced row-level security, and every change writes an audit entry. Examples from today you can find in the app:
- **Bill INDI/2627/01789:** Table 3, paid 09:27, ₹225, customer linked.
- **Credit notes CNIND/2627/0002 to 0005:** shown in Orders and in the CA pack.
- **The table visit at 09:14:** in Cameras → Today's visits.
- **The WhatsApp messages and their statuses:** in the customer's message history.
- **The end-of-day report email:** in Settings → Daily report → delivery log.
