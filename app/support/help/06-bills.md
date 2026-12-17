# Bills
- *bill Ramesh: rice 2x60, oil 180* makes a PDF bill (2 x ₹60 rice + ₹180 oil = ₹300), sends you a copy, and sends it to Ramesh on WhatsApp if their number is saved.
- Unpaid bills are added to the customer's credit. End with *paid* if they already paid: *bill Ramesh: soap 40 paid*.
- Quantities can be decimals: *sugar 1.5 x 45*.
- Bill numbers go up automatically: 1, 2, 3…
- *GST tax invoices*: add your GSTIN, legal name and state in *Settings → GST details* (web app). From then on every bill is a tax invoice with a number like *SLS/26-27/0001* (new series each April), HSN codes, CGST+SGST for buyers in your state or IGST for other states, round-off and amount in words. Without a GSTIN you get a simple bill as before.
- *Items*: in *More → Items* save each product with HSN, unit, GST rate and sale price. When you type that item on a bill the rest is filled in.
- *Buyer details*: on the New bill form open *Buyer details* to add the buyer's company, GSTIN, address and state (saved on the customer for next time). A buyer GSTIN makes it a B2B invoice.
- *Discounts*: each line takes a discount as a percent (*10%*) or rupees (*50*), and there is a bill discount (₹) shared over the lines before GST. BizSaathi does all the maths; check the totals before you send.
- *Bill from a photo or document*: send a photo, PDF, Excel, Word or CSV file (an order, quotation or handwritten list) on WhatsApp (type the customer's name as the caption if it isn't written on the bill), or in the web app go to *More → Bills → Bill from photo*. BizSaathi reads the lines and shows them to you first: on WhatsApp tap *Yes* to save, on the web check the form and tap *Make bill*. Nothing is saved before that.
- BizSaathi adds up the lines itself. If the total written on the photo is different, it warns you: check the lines. Lines it can't read are left out and you're told how many.
- The buyer's name, company, GSTIN and address on the document fill the buyer details. A *visiting card* photo saves the person as a customer (on the web: *Customers → New → Scan a visiting card*). A number from a card is NOT permission to send them WhatsApp messages: ask them first.
- *Free, no AI needed*: Excel, CSV, Word and PDF files made on a computer (with real text in them) are read by BizSaathi itself. These are free and unlimited on every plan.
- *Clear photos of printed bills* are often read free too: BizSaathi reads the text itself and uses it only if the lines add up to the total written on the bill. Otherwise (handwriting, blur, no total) the photo goes to AI.
- *Other photos and scanned PDFs* need AI. Your plan includes some AI bill reads each month (Basic 10, Clinic 25, Pro 50). If AI is off or this month's reads are used up, you're told so: send an Excel or PDF file instead, or type the bill.
- Photo tips: the whole bill, flat, good light, not blurred.
- *Video or live camera* (web app, Bill from photo page, AI on): tap *Record a video* and move the phone slowly over the bill or over the goods themselves (5-10 seconds), or tap *Live camera* and press *Capture* for each part. Six pictures are read together as one bill (one AI read). If the camera only sees products (cement bags on the counter, paint tins in a delivery), BizSaathi lists each product with how many it counted; prices come from your item list (sale price for a sales bill, purchase rate for a purchase). Count and check every line: nothing is saved until you tap Save.
- Supplier bills (bills you received) are recognised but not saved yet: purchases and stock are coming.

## Print a receipt on a Bluetooth printer
- Open a saved bill and tap *Print receipt* (web app, Chrome on Android). The first time, Chrome lists nearby Bluetooth devices: pick your printer. After that the same printer is used until you tap *Use another printer*.
- Works with ESC/POS thermal printers (most 58 mm and 80 mm Bluetooth receipt printers sold in India). Set the paper width in *Shop settings* > *Receipt paper width* (58 mm = 2 inch rolls, 80 mm = 3 inch).
- If your printer is not in Chrome's list or nothing prints (some printers only use "classic" Bluetooth), install the free *RawBT* app from the Play Store, pair the printer inside RawBT, then tap *Print with RawBT app*.
- GST shops get a tax invoice receipt: GSTIN, invoice number, HSN, GST rate, CGST/SGST or IGST and the total in words. Names in Hindi, Tamil or Telugu print as a picture, so they come out right on any printer. An unpaid bill prints your UPI QR code so the customer can pay on the spot.
- *See the receipt* on the bill page shows what will print.

## Simple bill or GST bill
On New bill, pick **Simple bill** or **GST bill (CGST/SGST/IGST)** before the items. A GST bill needs your shop's
GSTIN: if it isn't saved yet, type it right there and tap "Save GSTIN and make GST bill". Your items stay, and every
bill after that is a GST tax invoice (CGST + SGST for customers in your state, IGST when the customer's GSTIN or state
is another state). A composition dealer can't charge GST. A shop with a GSTIN can still pick Simple bill: GST is
recorded, the printed bill shows only final prices.

## Bill sizes and formats
- Every saved bill has a *Print or share* box at the top. Pick the *Bill size* (58 mm or 80 mm till roll, A5 or A4 page) and, for GST shops, *Bill details*: *Simple* shows each item's final price (after discount, with GST) and the total; *With GST* is the full tax invoice with HSN and CGST + SGST for a customer in your state, or IGST when the customer's GSTIN or state is another state.
- *WhatsApp / share PDF* opens your phone's share list (pick WhatsApp and the customer). *Print / open PDF* opens the PDF to print. *Print receipt* sends it to your Bluetooth printer.
- Set the usual format in *Shop settings* > *Bill format*: bills sent on WhatsApp from BizSaathi use it. Keep the *With GST* bill as your tax invoice for GST records.
- On the New bill page, *Make bill* and the total stay at the bottom of the screen while you add items.

## Barcodes: scan items
- Give an item its barcode in *Items* > ✏️ > *Barcode*: tap 📷 and point the phone camera at the pack, or type the digits under the bars. A wrong digit is caught before saving.
- On a purchase bill, a barcode scanned for a new item is saved with that item when you save the bill (also under *More details* > *Barcode* on each line).
- On *New bill* and *Purchase bill*, tap *📷 Scan barcode*: each scan adds the item with its price, and scanning the same item again adds one more. The camera stays open, so you can scan the whole basket and tap *Done*.
- *Stock count*: tap *📷 Scan barcode* and scan every piece; each scan adds 1 to *Counted*. Then *Check changes* and save as usual.
- *Items* page: scan a pack to find its item. If no item has that code, BizSaathi offers to add a new item with it.
- A USB or Bluetooth barcode scanner (the gun type that types the code) works on all these pages without tapping anything: just scan. Camera scanning needs Chrome on an Android phone; on other browsers type the code, or use a scanner.

## Barcodes made for you, and labels
- An item without a barcode gets one of your shop's own as soon as it is added (typed in *Items*, bought on a purchase bill, or imported). These codes start with 21 and only work in your shop. If the pack has its own printed barcode, scan or type it on the item: it takes the place of ours.
- Items you added before: *Items* > *🏷 Print barcode labels* > *Make barcodes for … items without one* (owner).
- *Print barcode labels*: type how many labels you want for each item (or tap *1 of each* / *As many as in stock*), pick *A4 sheet (24 labels)* or the 58 / 80 mm roll, and choose whether the selling price, MRP and shop name are printed. Then *Open labels PDF* (print or share it), or *Print on Bluetooth printer* / *Print with RawBT app*.
- After saving a purchase, *🏷 Print barcode labels* fills in one label for each piece that came in. On an item's page, the same link prints labels for that item.
- A4 labels fit the common sticker paper with 24 labels a sheet (3 across, 8 down, 70 x 37 mm).

## Your own bill design
- *Shop settings* > *Bill format* > *Customise bill design* (owner only). Switch each part of the bill on or off: logo, shop address, phone, shop GSTIN; customer name, phone, address, GSTIN, place of supply; item columns (#, HSN/SAC, unit, rate, discount, GST %); round off, "prices include GST", CGST/SGST/IGST split, total in words; payment mode, paid/balance, UPI ID, UPI QR, bank details; terms, signature, closing line, "Made with BizSaathi".
- Add your own words: a heading for simple bills (Estimate, Cash memo), a line under the shop name, a contact line, up to 6 terms & conditions, the closing line and the words under the signature. Upload a logo and a photo of your signature or stamp (on white paper). Pick the text size (small, normal, large) and the heading colour.
- *Preview* opens a sample bill with what you typed in any size (58 mm, 80 mm, A5, A4) without saving. *Save* uses the design for every bill, PDF and Bluetooth receipt. *Back to the standard design* undoes it (logo and signature kept).
- A GST tax invoice always keeps what the GST law needs (GSTINs, addresses, HSN, rate, discount, taxable value, CGST/SGST or IGST, place of supply, total in words, signatory), whatever you switch off.
