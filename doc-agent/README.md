# doc-agent — POC renamer (Rescon flow)

## Desktop workflow (0.5.0)

1. Register sources under **Files**. Start a scan for one folder, a selection or all enabled folders. Incremental scans skip unchanged documents. Use **Processing** to choose automatic or manual triggers and control worker counts. The scan lease serializes discovery across sources. OCR workers read managed snapshots, with shared OCR model access serialized. Manual OCR holds completed discovery until released.
2. Open **Data Extraction** and define typed fields with labels, delimiters, regex or Excel worksheets. Try a PO Number regex such as `PO\s*[:#-]?\s*(\d+)`. The first capture is returned. Each field can be limited to a source. Use **File coverage** to select previously read samples. New definitions can also target future reads only.
3. Open **Classification** for AND/OR comparisons, year extraction and Excel rules. The built-in Document Type uses the existing type editor. Under **Data Extraction → Related files**, match keys across sources and select the variables to retrieve. Each returned variable is saved independently. Classifications using these variables run after matching. Inspect **Queue** for waiting, failed or ambiguous results. Verification protects a value until reset or until its underlying file changes.
4. Search by stored field, review evidence in file details and use saved values such as `{field.PO Number}` in the **Rename** builder. Batch Excel fields retain the separate `{batch.Name}` syntax. Approval creates copies. AI Beta exports verified field labels for offline use. It does not train a model automatically.

The desktop workspace runs on localhost. Search exposes saved field values to anyone with access to the local app. The other modules use the workspace unlock. Processing uses the scanned inventory, including already read files. The Windows upgrade procedure and backup limits are in [INSTALL.txt](installer/INSTALL.txt).

### General fields and fields by classification

In **Data Extraction → Variables**, choose **Try document date** for every file or **Try quotation total** to read a number after `Total:` only on quotations. Both examples open for editing. **Test up to 25 files** uses saved documents. Review the values and reasons before saving. Files outside the rule are marked **Not applicable** and excluded from missing field counts.

To narrow a quotation rule to a project, change **Apply to** to **Files that meet my conditions**. Keep Document Type set to Quotation, add a parent folder condition and choose **All conditions (AND)**. Use **Any condition (OR)** for alternatives. The same choices work in Classification. You can use folder and file names, the document text, saved fields and the names of other readable files.

For `Project A/Invoices/bill.pdf`, the folder is Invoices and the parent is Project A. In **Related files**, look for a Purchase order in another folder under the same parent. Enter Orders to limit the search to `Project A/Orders`. Select the field to retrieve and optionally require a shared PO number. This checks directly contained, indexed and read files. Multiple matches go to review. The returned value can feed another extraction or classification.

## Original upload workflow

Upload one or many documents. Each file is renamed to

```
CODE_MMDDYYYY.ext      e.g.  Goulds Pumps proposal dated 08/24/2016  ->  RFQABC543_08242016.pdf
```

- **CODE** = the client's code from the **lookup sheet** (`lookup.xlsx`)
- **MMDDYYYY** = the document's own date
- **ext** = the file's _real_ type

Fully deterministic: no LLM. Same file in, same name out. Originals are never changed.

## The flow (one file)

1. **Check record** — `record.jsonl` keeps the original name, a content fingerprint (SHA-256), the date and the new name of every file. A file seen before is flagged "Already processed" (it is still processed; this is a flag, not a block).
2. **OCR + capture** — read the text, find the date, **categorize** the document.
3. **Lookup sheet** — find the client's name, or its code, anywhere in the text.
4. **Three checks** — code format (`RFQ…` or `PO…`, set in `config.py`), client found in the sheet, required fields present (the date). Any failure = **Error renaming file** + the reason; nothing is renamed.
5. **Name already used?** — a clash is never overwritten. Both files are held back and reported. The very same file uploaded twice is reported once; the first stays renamed.
6. **Write copy** — renamed copy in `out\<batch>\`. Files that failed are copied to `review\<batch>\` with a `.json` explaining why.
7. **Update record.**

## Lookup sheet

`lookup.xlsx`, one row per client, header row with **Company** and **Code**:

| Company                           | Code      |
| --------------------------------- | --------- |
| Container Corporation Philippines | POCCC123  |
| Goulds Pumps                      | RFQABC543 |

Edit it in Excel (close it before uploading; Excel locks the file). Changes are picked up on the next file, no restart. To add a client, add a row. `companies.json` is no longer used.

## Categories

Read from the document text:

| Text found             | Category              |
| ---------------------- | --------------------- |
| `Proposal`             | Request For Quotation |
| `Purchase Order`       | Purchase Order        |
| `Purchase Requisition` | Purchase Requisition  |

Configured document headings take precedence. If no heading matches, **Proposal**
takes precedence among the fallback phrases. Otherwise the first fallback match wins.
A warning also appears when the category does not fit the sheet code (for example a Purchase Order for a client whose code starts with `RFQ`).

Open **Rules Builder** at `/rules` to edit and test headings, reference labels,
and standalone reference prefixes. On **Proceed with Renaming**, unclassified
files, files with mixed headings, and unsupported formats are copied to
`review\<batch>\Unknown\`. Files with detected damage are copied to
`review\<batch>\Corrupted\`. Each copy has a JSON report alongside it.

## Windows installer

Copy `dist\Project-RICH-Setup-x64.exe` to the destination Windows x64 PC and run it.
Choose separate program and data folders. Open **Project RICH Desktop** from
the desktop or **Project RICH** from Start. Pick your source folders on first
launch. Closing the window leaves scans running. Choose **Stop Project RICH**
in Start to shut down. The installer includes Python and OCR.
The [installation guide](installer/INSTALL.txt) covers the lookup sheet,
source folders, workspace access, and optional Ollama and LibreOffice setup.

To rebuild the installer, use Windows x64 with the Inno Setup 6 compiler and
Python with pip 23.0 or newer. From `doc-agent`, run:

```powershell
PowerShell -NoProfile -ExecutionPolicy Bypass -File .\installer\build-installer.ps1
```

Pass `-Compiler 'D:\Tools\Inno Setup 6\ISCC.exe'` if the compiler is in a
custom location. The build downloads the runtime and Windows wheels and writes
`dist\Project-RICH-Setup-x64.exe`. Keep `installer\requirements-windows-x64.txt`
in sync when updating app dependencies.

## Configuring document types

In **Rename → Advanced settings → Classification Rules**, click **Add type**.
For example, name the type **Delivery receipt**, give it code **DR** and
choose **All conditions (AND)**. Set one condition to **Document text →
Contains → Received by** and a second to **Filename → Matches regex →
`^DR-\d+`**. Matching ignores case. Choose **Any condition (OR)** if
either signal is enough. Move specific types above more general ones.

Test using sample text and a filename, or load a file. The preview uses
the current draft. Save to apply the first enabled match to existing and
new indexed documents. Built-in detection handles unmatched documents by
default. Turning it off sends them to **Other**. The code for a built-in
type can be customized by defining a rule using its existing name.

Search, Document details and batch previews use the current rules. Copies
with identical content share the indexed filename for classification.
The original extracted fields, AI context, source files and previously
renamed outputs are unchanged. Refresh open pages after saving. In Rules
Builder, create a matching rename rule or use **Any document**. Use
`{typeCode}_{original}` for the filename and `{type}` for the folder.
Update any saved rule that references a type you rename or remove.

## Search and scanned files

The browser opens at `/search`. Anyone using the local app can see filenames,
tags and matching text excerpts. Selecting another module prompts for the shared
workspace password. Lock workspace signs the browser out. Restarting the server
expires all sessions.

1. Select **Set up folders** on the first Search page or open **Files**. Unlock
   the workspace, browse or paste local or network folder paths, and save.
   Registration is optional. Click Scan to start reading a registered source.
   Saved roots are per workspace. A nonempty administrator setting overrides them.
   Each scan indexes a file, reads its saved copy, then continues to the next file.
2. Open Files → File status to filter the last recorded state of each source path. Refresh during
   a scan to see changes. Duplicate content shares a checksum and extracted text.
3. Under Rename → Advanced settings → Tag rules, download the sample workbook. Use `keyword` for whole words
   or `regex` for patterns. Both ignore case. Apply workbook replaces the rules
   and tags existing text. A header-only sheet clears the rules.
4. In Rename → Advanced settings → Rules Builder, name a rule and choose its document
   type. Multiple rules can share a type. The first match in priority order
   sets the filename and folder. Use the arrows to reorder rules.
   Test rule accepts free text, one file, multiple files or a folder including
   its subfolders. Tests use temporary inputs and do not create inventory rows.
   Verify each proposed path and choose Confirm and save rules to save the
   workspace configuration. A separate batch approval creates copies.
   Drag fields, edit the form or
   use the table. The default filename is `{date}_{original}` under `{year}/{type}`.
   The original extension is preserved. Enter a slash between destination levels.
   Check date shows dates in the indexed text and lets you correct the date or type
   for this batch. Unresolved dates block patterns that need them. File creation
   date is used only when you choose it. Extracted date variables use YYYY-MM-DD.
5. Excel rules read an indexed XLSX or XLSM workbook using a cell, adjacent label,
   or unique row match against headers in row 1. Formulas need cached values.
   Interactive workbooks are limited to 150,000 cells and 256 columns per sheet.
   Lookup maps use an uploaded XLSX with unique, nonblank headers in row 1.
6. Save rules persists variables, patterns, maps and conditional tag definitions
   locally. It also updates search tags for the indexed documents. Save again after
   a scan to apply conditional tags to new files. Workbook keyword and regex
   rules apply automatically during scanning.
7. Open Rename → New batch. Choose pending files or failed renames,
   optionally name the batch, then select Create and review. The default limit
   is 50. Adjust it under Rename → Advanced settings → Batch size (1 to 1,000). Drafts
   reserve their files until approved or discarded. Unapproved files remain
   in the draft. Reopening uses the latest saved rules and maps.
   Check the batch preview. Deselect files to exclude them. Only ready rows appear
   in the approval dialog. Approve batch creates verified copies under `out/Docs`
   without overwriting existing files. Refresh the page after a scan or to retry
   failures. Sources are unchanged.
8. Export all to Excel downloads status counts and a row for every recorded source
   path, including errors. Created By uses embedded author metadata when present.

## Run from source (Windows PowerShell)

From the Project RICH repository root, start the web app with Python installed:

```powershell
Set-Location '.\POC-rename\doc-agent'
$env:DOCAGENT_SOURCE_ROOTS = ConvertTo-Json -InputObject @((Join-Path $PWD.Path 'demo-training-samples'), '\\NAS\Engineering') -Compress
.\start.bat
```

The launcher creates `.venv` and installs missing Python packages on first run.
Open <http://127.0.0.1:8000> if the browser does not open automatically. Press
**Ctrl+C** to stop the server. If port 8000 is in use, run
`.\start.bat --port 8001` and open <http://127.0.0.1:8001>.

### Start with local AI

With Ollama installed and running, download the default model once, then launch
from `doc-agent`:

```powershell
ollama pull qwen2.5:3b
.\start-local-ai.bat
```

If Ollama is not running, start `ollama serve` in a separate PowerShell window
and leave it open. To choose another installed model, set `$env:DOCAGENT_AI_MODEL`
before running the launcher.

Assistant phrase searches group matches by canonical file, count exact case-insensitive
phrase occurrences across stored passages, and show the top three documents. Document
lists also show at most three distinct files; record totals/comparisons remain separate.

All workspaces share one navigation/header renderer (`docagent/ui.py`) and common
styles (`docagent/static/app.css`): Sources, Documents, Upload & Review, AI Training,
AI Assistant and Renamer. Page templates retain their workflow-specific controls.
After code updates, restart using the same configured launcher/environment so
allowed roots are retained.

### Unified Documents

Visit `/documents` for full-text search across canonical uploads and indexed Sources,
with metadata/source/date filters, evidence snippets and a document inspector. Search is independent of the AI Assistant. See [DOCUMENTS.md](DOCUMENTS.md)
for authorization, additive indexing migrations, source provenance and validation.

### Project Sources

Open **Sources** (`/sources`) to register, edit, disable or remove authorized local
and network/NAS folder registrations. Use **Scan Source** or **Scan All Enabled Sources**
for explicit read-only discovery and indexing, with incremental/full modes, per-file
results, cancellation and restart recovery. Source documents are never modified.
Management requires `DOCAGENT_SOURCE_ROOTS` (a JSON array of allowed
absolute roots) configured on the server.
There is no unrestricted default root. See [SOURCES.md](SOURCES.md) for configuration,
security boundaries, migration details, and the Rescon demo checklist.

### Conversational Assistant

Visit `/assistant` for persistent conversations, follow-up questions, natural-language
structured replies, amount/date/supplier filters, comparisons, and a consolidated
Reference documents panel. See `CONVERSATIONAL_ASSISTANT.md` for supported queries,
configuration, migration details, and verification steps.

Document-grounded generation now retrieves ranked passages from the unified FTS5
index across uploads, Sources and Training context. Reader authorization is enforced
at the chat API before retrieval when configured. Responses include validated source
IDs, excerpts, locations and file links; unreviewed information is explicitly flagged.
Training examples and notes are not company-policy authority. Lists/counts/amounts
use deterministic operations; Ollama only explains bounded evidence and cannot run
tools, SQL or document instructions. Existing conversation history stays separate
from evidence. Restart using your existing allowed-root configuration after updating.

### Engineering document library

Invoices are supported in training, classification, extraction and search. Extracted
invoice fields include invoice number/date, due date, buyer/supplier, billing/shipping
addresses, PO reference, payment terms/instructions, subtotal, tax, discounts, shipping,
stated total, amount paid, balance due and line items. Missing amounts remain null;
no payment status or totals are inferred. New documents use extraction schema version 2;
version 1 results remain reviewable without rewriting stored machine output.

Reference rules cover RFQ, PO, PR, Invoice, Quotation, Design Document and BOM;
Mixed is handled per segment and Unknown stays unassigned. Edit `reference-rules.json`;
see `REFERENCE_RULES.md` for labels and examples. Printed references and punctuation
are preserved, including leading zeros. Prefixes are not invented. Multiple candidates require review.
These document identifiers are separate from the client code used by the renamer.
XLSX ingestion reads sheets natively, retains row cell references and simple zero-padded
numeric formats, and never executes macros. Formula cells use saved cached values.
Updated spreadsheet extraction uses `work/ocr-cache-v3/`; re-upload/reprocess existing
documents to refresh stored source locations (existing reviewed values are preserved).

### Local AI and separate workspaces

- `/training`: **AI Training**, collecting and approving examples (no model fine-tuning).
- `/assistant`: **AI Assistant**, natural-language questions with linked file evidence.

The Assistant also supports greetings, thanks, farewells, capability questions and
requests for jokes without document citations. It uses the configured local model
with friendly fallback replies when unavailable. Messages containing document questions
continue through evidence-backed retrieval, including greetings followed by a document
question. The `/assistant` chat now persists conversation history and discussed records;
the older `/api/library-ask` endpoint remains stateless for compatibility.

- `/library`: upload, process, search and review the documents used by the assistant.

For local Ollama, download `qwen2.5:3b` and run `start-local-ai.bat`. The launcher
uses `http://127.0.0.1:11434/v1/chat/completions`; no cloud AI key is used.
Override `DOCAGENT_AI_MODEL` to select another installed model. Small models can
fail strict extraction validation; failures remain visible and retryable.
The Assistant can answer from cached OCR even when structured extraction fails;
references display processing and review status. OCR must have succeeded first.
Local validation: `qwen2.5:3b` returned a supported payment-terms answer and file
reference for a synthetic PO. Full structured extraction did not pass validation
with this model. Real document OCR and browser validation remain outstanding.
`python tools/test_local_ai.py` runs actual local-model extraction and Q&A against
a clearly synthetic source in a temporary library. It does not exercise OCR.

**Ask AI beta** on `/library` answers natural-language questions using matching source
excerpts from completed documents. Each answer statement includes exact supporting
text and a link to its original file (and PDF page when available). It reuses the AI
configuration below. Retrieval selects up to 12 relevant excerpts within a default 5,000-character
budget; it is keyword-based and does not guarantee exhaustive comparisons or totals.
Unsupported answers and invalid citations are rejected. No model training is required.

Open **Document library · AI beta** from the home page or visit `/library`.
The original renaming workflow remains available. The library provides durable per-file
processing, polling progress, OCR/source caching, evidence-validated extraction, local
substring search with filters, review history, and approved-example export.

Configure these environment variables on the server before starting:

```powershell
$env:DOCAGENT_AI_URL = 'https://YOUR-PROVIDER/chat/completions'
$env:DOCAGENT_AI_MODEL = 'YOUR-MODEL'
$env:DOCAGENT_AI_KEY = 'YOUR-SERVER-KEY'
.\start.bat
```

The endpoint must support the chat-completions request/response format and JSON output.
No provider SDK is required. Model output is validated locally against the extraction
shape and exact source excerpts; each chunk has at most two request attempts and a
120-second request timeout. OCR text is sent to the configured provider. Keys stay on
the server and are excluded from example exports. Without configuration, extraction
fails clearly; after configuration, retry preserves cached OCR.

SQLite schema version 1 is created automatically at `work/library/library.sqlite3`.
Original files are copied into `work/library/`; shared OCR records are cached under
`work/ocr-cache-v2/`. Back up the entire `work` directory. Earlier `/training` examples
remain separate and are not silently migrated or approved for library export.

Run a single application process: one background thread processes the durable queue.
On restart, interrupted jobs become Failed and can be retried. Attempts guard against
stale processing writes; retries reuse document identity and cached source IDs. Human
corrections and review audit entries survive reprocessing. Export includes the machine
snapshot that was actually reviewed, rather than a later extraction.

Upload percentages measure browser transfer only. Server stages are indeterminate
unless actual source preparation or extraction chunk counts are available. OCR itself
currently exposes no live page callback, so the UI does not claim page-by-page OCR
progress. Completed is committed together with results and searchable text.

Training, Library and renamer uploads now show byte-based progress bars and estimated
transfer time remaining. Training also shows completed-file batch percentage and an
ETA based on observed per-file time (file complexity can vary). Server progress shows
stage percentages and stage ETA from measured counts; unmeasured OCR/queue stages
show an indeterminate bar and "estimating" rather than invented overall percentages.
Run upload progress checks with `node tests/progress.cjs`.

Review fields and line items in the JSON editor; every populated value requires raw
text and valid evidence. Verified is explicit human approval, not engineering certification.
After unlocking, use `GET /api/library-export` to export verified records with saved reviews and model output. Reviewer names are self-reported: this existing localhost app has no user
authentication system. Keep the existing localhost binding; multi-user deployment
requires authentication and authorization before exposing the service.

Validation without OCR/model dependencies:

```powershell
python -m unittest discover -s tests -v
```

Tests use explicitly identified source/model fixtures, not real AI results. Live OCR,
provider compatibility, and browser visual validation remain separate checks.

Current precision and scale limits: source references preserve native PDF page numbers,
spreadsheet sheet names, and image names; bounding boxes and cell coordinates are not
retained by the existing OCR/text adapters. Converted office pages are labeled as
converted locations. Long files are fully chunked; segments spanning chunk boundaries
need review and are flagged. Search is a local substring scan, suitable for this POC.
The original viewer opens PDF pages where supported and otherwise displays source
locations alongside the link. The review editor is JSON-based rather than a spreadsheet.

### AI beta training

Open **AI Training** from the home page (or `/training`). Upload documents or a folder, review the extracted text, correct company/reference number/category/date, and save approved examples. The document reference number is the sole Training identifier; no separate company code or lookup-code validation is required. Folder paths are retained as context; labels still require human approval. Previously approved labels remain stored; legacy company codes are hidden from the Training form.

Examples persist in `work/training.sqlite3` and source copies in `work/training-files/`, including after restart. Duplicate document contents reuse the existing example. This first milestone collects reviewed examples locally; it does not yet train a model or use AI predictions for renaming. The existing rename batch state still lives in memory.

Use **Refresh saved files** to re-read stored sources with current extraction rules
and the shared OCR cache. Unapproved labels are refreshed; approved labels are retained
and fresh machine suggestions are stored separately. Each file records its refresh
timestamp/error. Missing or changed sources are reported without replacing prior labels.

Training shows local-save, review, and Assistant-context statuses separately. Approval
in the UI queues the source for Library context, and **Save / retry Assistant context**
also works independently. Ready (100%) means cached text is retrievable by the Assistant,
not that model weights changed. Processing stays indeterminate where unmeasured.
Approved entries stay visible so status can be checked. **Clear from view (keep context)**
and per-file **Hide from view** archive records without deleting files or Library context.
Select **Show hidden / archived examples** to restore entries. Older archived records
stay hidden until restored. Clearing the Library separately removes its Assistant context.

Training uploads now automatically link their saved text to Assistant context in a
background task. Existing acquired Training text is reused without another OCR run;
when page/cell provenance was not stored, references explicitly state that precision
limitation. Saved text can be searched while structured AI extraction is still queued
or running. Try **List my available documents** to check the Assistant's context.

Saved Training text uses deterministic, unverified reference/date/label indexing rather
than queueing full model extraction. This keeps Qwen available for explanations.
`Which documents mention ...?` performs a direct whole-word text lookup and never
requires model-generated citations. It reports no matches when the requested words
are absent instead of sending irrelevant passages to the model.

**Clear Training documents** removes Training examples and stored source copies after
confirmation. **Clear Library documents** removes Library files, extraction results,
reviews and history; it refuses while processing is active. These controls are separate
and leave original files, demo samples and shared OCR caches untouched. Clearing is a
workspace reset, not secure erasure of cached text or backups. The localhost app has
the same access model for these endpoints as its existing uploads and reviews.

Drop files → **Rename files** → download each file or **Download all (ZIP)**.
Renamed copies are saved in `out\<batch>\`. Originals are never changed. Files that can't be named go to `review\<batch>\` with a `.json` explaining why.

Command line:

```powershell
.venv\Scripts\python -m docagent.cli samples           # a folder or files
```

## How it decides

**Client** — the sheet decides. A code printed on the document is the strongest evidence, then the company name anywhere in the text (OCR-tolerant). A name that is not in the sheet is never renamed.

**Date** — labeled document dates (`Invoice Date`, `Date of Invoice`, `OR Date`, `PO Date`, `Statement Date`, `Dated`, `As of`, `Date`) beat unlabeled ones; `Due`, `Delivery`, `Valid until`, etc. are excluded. Formats: `01/15/2026`, `2026-01-15`, `15 Jan 2026`, `January 15, 2026`, `15-Jan-26`, `15.01.2026`, real Excel date cells. Slash dates are read **MM/DD**; when both numbers are ≤ 12 the UI shows a warning. Set `DOCAGENT_DATE_ORDER=DMY` to flip.

**Reading the file** — TXT/MD/CSV/HTML/EML read directly; DOCX/XLSX/PPTX read natively (incl. Word page headers); DOC/RTF/ODT converted by LibreOffice; PDF text layer, or OCR for scanned pages; JPG/PNG/HEIC/TIFF via RapidOCR (EXIF rotation and skew handled).

## Layout

```
docagent/      detect.py (type) · acquire.py (text) · ocr.py · extract.py (dates) · categorize.py · lookup.py · record.py · pipeline.py · web.py · cli.py
tools/         generate_samples.py
samples/       24 mock files + answer_key.json
lookup.xlsx    clients and codes
record.jsonl   created on first run: every processed file
```

### Unified Documents workspace

Documents is now the single place to upload files/folders, search uploaded and
scanned documents, inspect previews, and review or correct extracted information.
The navigation contains Documents, Sources, AI Assistant, and Renamer. Existing
`/library?document=...` links redirect to the same document in Documents; `/training`
redirects to the earlier reference activity section. Existing API endpoints and
stored records remain compatible.

Document activity shows upload/processing progress and Assistant-context status.
Hiding finished activity only changes the browser activity view; documents remain
searchable. Earlier reference uploads retain save/retry, approval, refresh, and
hide/restore controls under Documents > Document activity > Earlier reference
uploads. Hiding those entries preserves their stored files and Assistant context.
New uploads use the existing document pipeline directly; no separate training step
or model fine-tuning is required.

UI interaction checks: `node tests/document-workspace.cjs`.

### Procurement fields in source scans

Read-only scans now extract explicit procurement fields through the shared saved-text
rules: item/part descriptions, material specifications, quantities and units, stated
unit prices and amounts, subtotal, tax/VAT rate and amount, stated totals, currencies,
payment terms, delivery information, and quotation references. Materials mentioned
in text also appear in the document inspector. Rules use Rescon-style PR, PO and
quotation layouts; the interview/reference file informs layouts, not company policy.

Values retain source IDs and exact excerpts. Missing/redacted values remain empty;
amounts are not calculated from quantities or tax. Conflicting values, unclear table
alignment and inferred columns in older unlabelled exports require review. Header
alignment supports worksheet cell addresses; flattened OCR without reliable row
alignment remains available as text instead of assigning prices to the wrong item.

Existing deterministic scan records upgrade from their saved text on the next scan,
including an unchanged incremental scan. Human reviews remain intact, and the prior
machine extraction is retained in review history. Original documents are untouched.
No new database schema or model training is needed.
