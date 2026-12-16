# Move in from Tally, Vyapar, Excel or other software
- Web app: *More → Import from your old software*. Upload the file, check the preview, tap *Import now*. Only the shop owner can import.
- *Tally*: Gateway of Tally → Display → List of Accounts → Alt+E (Export) → format XML. Customers (Sundry Debtors ledgers) come with GSTIN, address, state, mobile and opening balance; suppliers (Sundry Creditors ledgers) with GSTIN, address and what you owe them; stock items with HSN, unit, GST rate, opening stock and rate.
- *Vyapar, Zoho, Busy, Marg, Khatabook or any Excel*: export the party list, supplier list or item list as Excel (.xlsx) or CSV. Columns like Party Name, Supplier Name (or a Party Type column saying Supplier), Mobile, GSTIN, State, Opening Balance, Item Name, HSN, GST Rate, Sale Price, Opening Stock are recognised. You can also download our template from the import page and fill it.
- Balances: for customers, *Dr* or a plain number = the customer owes you; *Cr* or minus = you owe them (advance). For suppliers, *Cr* or a plain number = you owe the supplier; *Dr* or minus = you paid them in advance.
- Opening stock is read as a number even with a unit after it ("100 Mtr"), and its value (at the purchase price) goes into the books as opening stock, so the first Profit & Loss is right. Importing more stock later adds only the difference.
- Importing the same file again does not double anything: customers are matched by GSTIN, mobile or name and updated; each customer's and supplier's opening balance is added only once. Suppliers stay in Suppliers and never become customers.
- Invalid GSTINs or GST rates are skipped and listed in the preview.
- Imported mobile numbers are not permission to message: customers still need to agree before reminders or offers go to them.
- Old invoices are not imported yet; only customers, suppliers, dues and items.
