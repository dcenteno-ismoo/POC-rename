# Project RICH 0.3.0 server readiness

Assessed 17 December 2026 on Windows 11 Home x64. The intended deployment is one internal server with a shared index and users on multiple PCs. No target server was available for testing.

**Decision — hold shared deployment.** The desktop installer is a candidate for an isolated, single-operator trial on Windows Server with Desktop Experience. Windows Server compatibility remains unverified. Do not expose the existing desktop listener directly to the network.

## What works today

- The Windows x64 installer bundles Python, document readers and OCR. It installs per user and accepts separate program and local data folders. Previous desktop installation tests covered custom paths, reopening, shutdown and removal. The build is unsigned.
- An isolated local HTTP test returned 200 for Search and its API, 403 for anonymous file inventory, source setup and Excel export, and 200 for inventory after unlocking. The test used an empty temporary workspace on Windows 11.
- The application supports explicit source roots. Shared folders can use UNC paths accessible to the process account. Keep the database and managed files on local server storage. Allow capacity for source snapshots, OCR, temporary files, renamed copies and backups.

## What must change for shared use

| Area | Evidence in this build | Minimum for a pilot |
| --- | --- | --- |
| Availability | installer/desktop.py opens a browser and binds to loopback on 8000 or an available port. installer/doc-agent.iss creates user shortcuts. | Run a single supervised backend on a fixed loopback port under a dedicated account. Start on boot and recover after failure. Disable the desktop launcher on the server. |
| Network | docagent/web.py provides local HTTP. | Put an internal HTTPS reverse proxy in front. Restrict access to authorized networks and validate forwarded client addresses. Keep the backend private. |
| Access | docagent/access.py uses a fixed shared password hash, a per-process signing secret and an eight-hour cookie without Secure. docagent/files_api.py returns filenames, tags and text excerpts in anonymous search. | Decide who may see the entire index. Preserve password-free search only within an approved audience, for example through Windows single sign-on. Restrict editing and export to authorized operators, enforce secure cookies and record individual actions. |
| Folders | docagent/sources_api.py and docagent/files_api.py rely on host-local dialogs and Explorer. | Preconfigure DOCAGENT_SOURCE_ROOTS, grant read access only to approved shares, disable host dialogs in server mode and provide copyable UNC paths. Verify that a proxy cannot accidentally enable host-only actions. |
| Concurrent work | docagent/web.py starts background workers per process. docagent/library.py uses SQLite. | Start with one application process. Test simultaneous searches, scans, rule saves and duplicate batch approvals before increasing load. Avoid multiple desktop instances sharing one database. |
| Recovery | Settings, rules, database, snapshots and outputs live together in the workspace. | Schedule consistent backups during a stopped or quiescent period. Restore into a separate location and validate counts, file links, history and outputs. Monitor errors, free space and worker health. |

## Acceptance checks on the target server

1. Confirm OS edition, CPU architecture, application control policy, disk capacity, source volume, expected concurrent users and backup owner. Check optional LibreOffice and AI requirements separately.
2. Use synthetic files first. Reboot without interactive login and verify availability from a second PC over HTTPS.
3. Verify each permission level including search excerpts, original file access, management and exports. Confirm unapproved folders remain inaccessible.
4. Scan a test share, disconnect and reconnect it, then retry. Check OCR, batch preview, approval, skipped duplicates, report contents and unchanged originals.
5. Measure peak memory, CPU, disk growth and search latency while scanning representative files. Exercise concurrent approvals and service recovery. Complete a restore drill before using live data.

## Deployment references

- [FastAPI deployment concepts](https://fastapi.tiangolo.com/deployment/concepts/) covers HTTPS, startup, restart and process management.
- [Microsoft guidance on services and redirected drives](https://learn.microsoft.com/en-us/windows/win32/services/services-and-redirected-drives) explains why a service should use UNC paths and its own permissions.
- [SQLite guidance on network filesystems](https://www.sqlite.org/useovernet.html) describes risks of direct database access over a network.
