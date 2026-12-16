# Document reference rules

Open **Rules Builder** at `/rules` to edit, add, remove, and test rules with
sample document text. **Test sample** uses the edits shown in the builder.
**Save rules** writes them to `reference-rules.json`. If document access tokens
are configured, unlock Documents before opening the builder.

In **Renamer**, expand a failed file and select **Map failed entry**. The Rules
Builder opens in a new tab with the failure reason and available extracted text.
Choose an existing rule or add one, highlight text from the sample, and select
**Add as heading** or **Add as reference label**. Test and save the rule, then
process the file again to apply it. Files without extracted text need a pasted
sample.

Each category can set a **Filename template**. Use **Insert variable** to add
fields such as `{type}`, `{reference}`, `{supplier}`, `{project_number}`, or
`{date:YYYYMMDD}`. The `{company}` and `{code}` variables use the client lookup
sheet. A blank template uses the existing client-code and date naming format.
The real file extension is appended automatically, or you can end the template
with `.{ext}`. Characters such as spaces and slashes in field values become
underscores.

For invoices, `{po_number}` reads the invoice's printed PO identifier.
Variables such as `{po.project_number}` and `{po.supplier}` require exactly one
matching purchase order indexed in **Documents**. For example,
`{po.project_number}_{type}_{date:YYYYMMDD}_{reference}.{ext}` combines
the indexed PO project number with the invoice's own type, date, and reference.
Search uses exact, case-insensitive PO identifiers and preserves leading zeros.
Preview shows the source of each variable. Missing or conflicting values send
the file to review when you proceed with renaming.

Each rule defines a stable ID, category aliases,
exact document headings, primary labels and standalone code prefixes. The file
is read on each extraction; no restart is needed for JSON changes. Override its
location with `DOCAGENT_REFERENCE_RULES` when needed.

| Category | Recognized labels | Example printed reference |
|---|---|---|
| RFQ | RFQ, Request for Quotation, Enquiry, Inquiry | RFQ-2026-0142 |
| PO | PO, P.O., Purchase Order, Order | PO-2026-0088 |
| PR | PR, P.R., Purchase Requisition, Purchase Request, Requisition | PR-000321 |
| Invoice | Invoice, INV, Sales Invoice, Tax Invoice | INV-000045 |
| Quotation | Quotation, Quote, QT, QTN, Reference, Ref. | QTN-2026-0912 |
| Design Document | Drawing, DWG, Specification, Document | ME-GA-0012 |
| BOM | BOM, Material List, Document | BOM-0042 |
| Mixed | Rules applied to each identified segment independently | Separate segment references |
| Unknown | No automatic reference assignment | null |

Labels can be followed directly by `:`, `=`, or `|`. They also accept suffixes
`No.`, `Number`, `#`, `Ref.`, `Reference` or `ID`,
case-insensitively, with common separators. A value may follow on the same line,
in the adjacent spreadsheet row field, or on the immediately following line in
the same supplied source region. Another colon/pipe field is not crossed.
Bare prefixed codes are accepted only when they stand alone on a line.

Reference lengths vary. Raw values, leading zeros, meaningful spaces, dots,
hyphens and slashes remain intact. A bare printed `000123` stays `000123`;
the document category identifies its type. Prefixes are never invented. Suspected
O/0 and I/1 OCR ambiguity is flagged without replacement. Revision/date/sheet
fields remain separate. A BOM's related assembly drawing is never used as its
primary reference.

More than one distinct primary candidate requires review; the library does not
silently select one. Missing references stay unassigned by the rules. All returned
values carry exact source excerpts and source IDs. The library's existing review
editor can correct model/field values, and those corrections survive reprocessing.

Title recognition runs before the legacy category fallback, so a quotation with
`Your RFQ: ...` remains a quotation. Different explicit document headings produce
Mixed; complex real layouts still require review. Generic labels are restricted to
the already-established category. These are editable heuristics, not a guarantee
of complete coverage of arbitrary document layouts.

Use **Refresh saved files** in Training or **Reprocess** in the Library to apply
the rules to older uploads. Approved Training labels and reviewed Library values
are retained; newly extracted suggestions do not overwrite them.
