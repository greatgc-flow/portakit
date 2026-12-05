# portakit specification

## General ZIP expanded-data safety limit (R2, 2026-10-23)

## Archive bounds

<!-- policy:zip-bounds -->
Standard ZIP preflight accepts at most **4,096 entries** and **512 MiB** of declared expanded content. The compressed vendor download cap is **100 MiB**.
<!-- /policy:zip-bounds -->

Streaming extraction verifies each actual byte count against its declared size before promotion.

<!-- policy:sfx-bounds -->
The SFX parser caps listing text at 1,048,576 characters and accepts at most **512 members** and **64 MiB** of expanded data. Listing and extraction time out after 30 and 60 seconds, respectively.
<!-- /policy:sfx-bounds -->

Windows CLI, Python 3.11+ stdlib only, single module `portakit.py` + `catalog.json`. No JSON schemas.
Commands: `list | install ID | update ID | configure ID | remove ID`; global `--json`, `--root DIR`, optional `--log-file FILE` for exclusive-create, user-chosen local console transcript.

Opt-in core evidence mirrors each program-produced stdout/stderr text write to an exclusive-create UTF-8 file and retains the unchanged console/JSON protocol. Existing paths or missing/untrusted directories block operation **before execution**. For mutating core commands, a log inside the managed root is allowed only under the evidence directory in [Layout](#1-root-layout-lock) (explicitly created by the user), or else it must be outside `ROOT`; this avoids cleanup/remove/update destroying the currently open evidence file. The pure `list` command is not subject to this placement restriction. No default evidence writes or parent mkdir. Help/argument-parse failures are not persisted. If log writes fail after an operation starts, the invocation fails rather than treating partial evidence as success, but operation rollback or atomic log persistence is **not** guaranteed; never publish private evidence to the public repository.
ZIP extraction flattens a single root, compared case-insensitively.
Out of scope: download cache, automatic or silent configuration, offline bundles, doctor, pip tools, shims, general nested/plugin destinations, installed status in `list`, and force reinstall flags. Exception: `install ID --recommended` for new installs and explicit `configure ID` for existing managed installations.

## Optional category/profile composition contract (schema v2)

- `toolsets.json` is a **declarative selection manifest**, not a download authority. Schema v2 enforces exactly one primary category for every currently pinned ID. See the [primary category table](TOOLSETS.md#mutually-exclusive-primary-domains). Missing/duplicate tool owners, unknown tool IDs, unknown categories and name collisions are fatal before any install.
- Cross-functional `profiles` can select a validated collection of canonical categories and/or individual pinned IDs; the resolver deduplicates in deterministic order. `aliases` preserve the *exact earlier selector results*: `common`, `os`, `nw`, `dev`, `data`, `diag`. Old profile IDs `minimal`, `mes-support`, `developer` are retained. V1 custom manifests are still accepted. No hidden profile auto-install or automatic category pin adoption.
- `scripts/toolsets.py list` displays canonical domains, profiles and separated historical aliases; `plan [NAME...]` is entirely read-only; `apply [NAME...] --yes` calls core installer for only missing exact pins. `--include`/`--exclude` refer to approved individual catalog IDs only. `--recommended` acts solely on **fresh installs**, not on existing user configuration; no implicit right-click registry registration.
- Toolset `status_of` is a read-only receipt-and-directory presence test: an exact version/SHA/dest receipt plus a **missing** directory is `blocked-missing`, and plus an **empty** directory is `blocked-empty`; neither may count as `already-installed` or successful post-install evidence. Nonempty does **not** certify binary integrity or runnable software. A destination owned by another state ID (compared case-insensitively) or a receipt whose `dest` differs from the catalog is `blocked-destination`; an existing `<dest>.old` is `blocked-backup`, an unmanaged existing directory is `blocked-unmanaged`, and a version/SHA mismatch is `blocked-pin`. Any `blocked-*` status blocks the whole batch before any download.
- Normal core CLI commands are unchanged. Separate batch lock, no-download blocked preflight, per-tool atomic install, stop-on-error with earlier successful applications retained, unique local console-equivalent UTF-8 evidence logs. Toolset `apply --log-file` reuses the core's evidence path safety guard before root creation: explicit logs inside the managed root may only be in the evidence directory in [Layout](#1-root-layout-lock) (also the default location); outside-root paths remain valid. This prevents the batch from removing/renaming its own evidence along with installed tools/backups/cleanup temps. Empty canonical groups or old `nw` selector are valid no-ops.
- GitHub release archive SHA-256 digests / compressed byte sizes in the catalog and [research JSON](../research/TOOLS_CANDIDATES_20261020.json) are immutable *asset claims*, independently checked during Windows real download smoke. 8 newly pinned small ZIPs are installable; 69 research-only and 27 built-in/optional Windows commands are deliberately **not** installable through the pinned application catalogue. Not all research candidates have independently verified corporate permissions, versions or package sizes.
- Further functional roles are modelled by profiles, **not** by adding non-MECE categories such as `Common` or `Diagnostics`. Every catalog ID has exactly one primary domain; research candidates share that classification and are screened on orthogonal license/privilege/footprint axes.

## Optional Explorer context menu (separate script contract)

- Implementation: `scripts/context_menu.py`, Windows / Python 3.11+ standard library (`winreg`). The PortaKit core CLI and its JSON contract, state format, install/configure/update/remove semantics and no-registry default **do not change**.
- `python -I scripts/context_menu.py install|status|remove {notepad++,winmerge} [--root DIR] [--log-file PATH]` or `scripts/ContextMenu.cmd`. Only explicit `install`/`remove` mutate registry. Status reads registry and records a local console log.
- `status` distinguishes `OWNED` (exact PortaKit-owned registration pointing to the active managed executable for `--root`) from `STALE` (still-owned key with missing/moved executable or missing managed receipt); `FOREIGN` and `MODIFIED` retain collision meanings. Status never changes registry; explicit `remove` may still remove an intact owned-but-stale registration. It is **not** a vendor binary provenance/security/license acceptance result.
- Restrict all registry writes to `HKCU\Software\Classes\*\shell\PortaKit.NotepadPlusPlus.File`, `HKCU\Software\Classes\*\shell\PortaKit.WinMerge.File`, and `HKCU\Software\Classes\Directory\shell\PortaKit.WinMerge.Folder`, plus fixed `command` child; never write HKLM, HKCR, file associations or COM DLL registration.
- The installation target must be a non-symlink executable inside an existing, managed root whose `dest` equals the catalog tool destination; construct quoted `"EXE" "%1"` shell command. Read the catalog and managed receipt through the **same strict core validators** (nested duplicate-key/NaN and duplicate-ID rejection), and require identical ID, version, SHA-256 and destination before opt-in registry registration. A stale/missing/mismatched receipt never authorizes a new menu; exact already-owned keys remain explicitly removable even if the receipt is later damaged. File/folder WinMerge menu handles *one* Explorer selection; user specifies the second path in WinMerge. Multi-select and Compare To COM behavior are out of scope and tracked separately.
- Each key uses a unique PortaKit namespaced name and exact `PortaKitOwner` value. Status reports `absent`, `owned`, `foreign` or `modified`. Install refuses any foreign/modified key and never overwrites it; repeat install with matching command is no-op. Remove deletes only matching owned keys (also when EXE no longer exists); refuses modified or foreign keys. A saved command whose executable path is not absolute or contains a quote or newline counts as modified and is refused by both install and remove. Preflight all applicable keys before writes. A create failure triggers best-effort cleanup of only keys originally absent.
- Console output is duplicated into a unique UTF-8 log under the evidence directory in [Layout](#1-root-layout-lock) or the explicit `--log-file`. The log is created exclusively and never overwritten. No automatic menu action occurs on regular app installation or removal.
- Windows 11 classic menu may need Show More Options / Shift+F10. A moved portable root invalidates hard-coded absolute menu paths; unregister before moving/re-register afterward. User must opt in and can reverse any time.

## 0. Opt-in recommended installation

- Optional global `--recommended` is valid only for `install ID`; all other commands return usage 1. `configure ID` explicitly applies recommendations without the flag. When absent, all original behavior remains unchanged; state schema and result envelopes are unchanged.
- `recommended` is an optional catalog object: `{ "settings": "notepad++-dev"|"winmerge-dev", "plugins": [{ "id", "version", "url", "sha256", "dest", "requiredFile" }] }`. Validate all entries at catalog load. Plugins require pinned HTTPS URL, 64-hex SHA, destination `plugins/<name>`, and a top-level DLL file name and unique plugin destinations. Settings profile must match tool ID. Only shipped Notepad++ x64 profile requests external plugins; WinMerge profile seeds local INI and requires bundled vendor Office scripts. Optional `bundledPlugins` (WinMerge only) must be a list of unique single-segment `.sct`/`.dll` filenames within `MergePlugins`, validated at catalog load and checked in the freshly extracted stage before commit. Generic package installation is not a supported feature.

<!-- policy:recommended-bounds -->
A recommended profile can contain at most 8 downloaded plugins and 20 bundled plugin filenames.
<!-- /policy:recommended-bounds -->
- On an opted-in `install`, download and safely unpack the normal application to a private stage. Apply recommended settings to this stage (Notepad++ portable marker, XML TabSetting 4/yes; WinMerge portable INI `[WinMerge]` section with `Settings/ViewLineNumbers=1`, `Settings/PluginsEnabled=1`, and `Settings/UnpackerMode=1` (verified against upstream 2.16.46 OptionsDef.h / IniOptionsMgr.cpp)), then download each pinned plugin to a private temp, verify SHA-256 and enforce the existing download and ZIP bounds, extract under the plugin's destination and assert `requiredFile` exists. Refuse pre-existing plugin destination; never overwrite packaged files. Commit the stage with the original two-phase rename/state process **only when all steps succeed**. Network, integrity, archive, config, or missing DLL errors abort with no managed install and temps cleaned.
- After install, updates preserve user configuration and third-party files through the original `preserveOnUpdate` and `preserveMissingOnUpdate` semantics. No additional auto-download of third-party plugin updates. No global PATH, registry modifications or automatic plugin execution by PortaKit; the editor may load plugins on launch.

## 0a. Configuring an existing managed installation

- `configure ID` requires an existing PortaKit-managed installation with the same destination, version, SHA-256 and a supported recommended profile as the current catalog. Otherwise abort; if pins differ, `update ID` must run first. It never downloads the main application.
- Refuse any reparse point, junction or symlink anywhere in the source installation. Make a private full staged copy, seed only selected recommended settings, check WinMerge bundled Office plugin scripts and download only missing SHA-pinned Notepad++ plugin archives. If an existing plugin directory is incomplete, refuse rather than overwrite its contents.
- Compare configuration bytes and plugin installation results. If there are no effective changes, discard the stage and return `changed:false`. Otherwise commit with the same reversible rename, state-write and rollback sequence as update, leaving the persisted state values unchanged.
- Existing unrelated files and settings are kept. Selected recommended settings can change by explicit user request. `configure` does not change the OS registry, PATH or Windows file associations; the target editor must be closed. Standard `update` never implicitly invokes configure.
- JSON result keys for `configure` are `id`, `version`, `dest`, `changed`. A second configure normally performs no downloads or modifications.

## 1. Root, layout, lock
<!-- policy:layout -->
- The default `--root` is `portable` relative to the working directory. The adjacent catalog is `catalog.json`.
- ROOT contains managed directories, backups named `<dest>.old`, and the core receipt `.portakit-state.json`.
- The core lock is `.portakit-lock` and the batch lock is `.portakit-toolset-lock`. Plugin receipts use `.portakit-plugin-state.json`. Allowed in-root logs go under `.portakit-evidence/`.
- Core cleanup matches `.portakit-*.tmp`. Staging uses `.portakit-stage-<id>.tmp`, downloads use `.portakit-dl-<id>.tmp`, and atomic state writes use `.portakit-state.<hex>.tmp`.
- Destination validation reserves `.portakit*` and `*.old` case-insensitively.
<!-- /policy:layout -->

- Open (or create) the core lock, seek 0, `msvcrt.locking(fd, LK_NBLCK, 1)`; held for the whole op, released by Windows on process death. File stays empty. Held elsewhere -> exit 6, nothing touched. `list` takes no lock, reads only the catalog, and does not clean temporary files.
- After locking, delete every matching installer temp (links inside are unlinked, never followed). A stage is never reused; `dest` only ever appears by one rename of a fully built stage.
- Only the state file is overwritten in place: written to a `.tmp`, then `os.replace`d (no partial files). The swap renames below never overwrite.

## 2. State
`{"<id>":{"version":"1.7.1","sha256":"<64 hex>","dest":"jq"}}`. Missing file = empty. Bad shape, invalid dest, or case-insensitive duplicate dests -> exit 5. An entry without `sha256` (v0.1.0 state) is accepted and compares as changed. No other migration.

## 3. Catalog
`{"tools":[...]}` beside `portakit.py`, fully validated on every load (so `list` also exits 2 on a bad catalog). Unknown fields ignored; the first invalid field is named.
| field | rule |
| --- | --- |
| id | `[a-z0-9][a-z0-9_+.-]*`, unique; `<id>.exe` must pass the path rule |
| version | nonempty string |
| url | required, `https://` with a host, no whitespace; a pinned release asset; reject any case-insensitive `latest` path segment after URL decoding |
| sha256 | 64 hex, normalized lowercase. `TODO`/placeholders rejected at load. README states published vs locally computed |
| artifact | Accepted artifact types below. An `exe` installs as `<id>.exe`. |
| dest | one path segment; path rule; reject reserved installer names; unique case-insensitively |
| preserveOnUpdate | optional list (default `[]`) of paths under dest; path rule |
| preserveMissingOnUpdate | optional list (default `[]`) of existing plugin-directory paths under dest; path rule, each must be a directory at use time |

**Path rule** (syntax only; dest, preserve paths, `<id>.exe`, zip members): nonempty; `/` or `\` separators; no empty/`.`/`..` segments; no absolute/UNC/drive; no `:<>"|?*` or control chars; no segment ending in `.` or space; no device names (CON, PRN, AUX, NUL, COM1-9, LPT1-9, with or without extension); stays inside its base.
**Link rule** (use time): reparse points/junctions/symlinks are never followed. If any existing component of a path being read, written or copied is one, the op aborts (exit 5; zip members: exit 4). Deletion never recurses through a link: a link is removed with `os.rmdir`/`os.unlink` only (read-only bits cleared first).
For every command, reject `--root` if it or any ancestor is a reparse point (exit 5), checking components before resolving links or `..` and before any other filesystem operation, including catalog/state reads, mkdir, lock creation, cleanup, or state writes.
**Precedence** (update): preserved > packaged.

<!-- policy:artifact-formats -->
Accepted artifact types are `zip`, `exe`, `sfx7z`. The restricted SFX type is exclusive to `7zip` and requires the separately managed `7zr` extractor.
<!-- /policy:artifact-formats -->

## 4. Envelope and exit codes
`--json`: stdout is exactly one object `{"ok":bool,"command":str|null,"data":object|null,"error":null|{"code":str,"message":str}}`, incl. usage errors. Without `--json`, results go to stdout and errors to stderr. The only warning (a `dest.old` that could not be deleted) is one `warning: ...` line on stderr in both modes; it is not in the envelope. `-h/--help` is the sole exception: human text, exit 0, no envelope, even with `--json`.
`data`: `list` -> `{"items":[catalog entries]}` (human: `id<TAB>version`); install/update -> `{"id","version","dest":<abs path>,"changed":bool}` (no-op update: `changed:false`); remove -> `{"id"}`.
<!-- policy:exits -->
| Exit | error.code | Meaning |
| --- | --- | --- |
| 0 | - | Success, including no-op update |
| 1 | usage | Bad arguments or unknown install ID |
| 2 | catalog | Invalid catalog |
| 3 | fetch | Network, HTTP, size cap or SHA-256 mismatch |
| 4 | archive | Corrupt or unsupported archive, unsafe path, link or duplicate |
| 5 | state | Invalid receipt or managed destination, or filesystem failure |
| 6 | busy | Lock held or sharing violation while renaming or deleting a destination |
<!-- /policy:exits -->

## 5. Operations
Order: parse -> (install/update) load catalog -> mkdir ROOT -> lock -> delete temps -> read state -> **resolve ID** -> recovery (update only) -> dest-kind check (install/update) -> operate.
- **Resolve** (before any recovery or disk change): install: ID not in catalog -> exit 1; ID already in state -> exit 5 (points to `update`). update: not in state -> 5 `not installed`; in state but not in catalog -> 5 `not in catalog` (hint: `remove ID`); installed dest != catalog dest -> 5 `dest changed; remove ID and install again`. remove: not in state -> 5 `not installed`; remove never loads the catalog. The target's dest is now known (catalog for install, state for update/remove).
- **Destination ownership**: install refuses a destination owned by another state ID, case-insensitively (exit 5), even if its directory is absent. It never adopts or overwrites another ID's destination.
- **Recovery** (update only; target dest only; other `*.old` untouched; install never recovers, it refuses any existing `dest`/`dest.old`, see below), at most:
  - `dest` missing, `dest.old` present -> `os.rename` it back (crash between the swap renames).
  - both present -> abort 5: `<dest> and <dest>.old both exist; if <dest> is good delete <dest>.old, else delete <dest> and rename <dest>.old to <dest>` (also after a committed op whose `dest.old` delete failed).
- **Dest-kind check** (install/update): dest exists and is not a real directory (file or link) -> exit 5, nothing touched. install also refuses any existing `dest` or `dest.old` (unmanaged, exit 5, "delete or rename it"); this includes a complete dest left by a crash after the stage rename but before the state write: delete it and retry.
- **Fetch/extract**: download to managed download staging file (size-capped), verify SHA256 BEFORE extract (mismatch -> exit 3, temp deleted, nothing installed); no cache; every install and every changed or repair update downloads. An identical-pin update with dest present does not download. Safe extract into `.portakit-stage-<id>.tmp`: zip-slip/absolute/link/special/duplicates rejected; single-root flatten (roots compared case-insensitively); exe copied as `<id>.exe`.
- **Preserve (update)**: after extract, each `preserveOnUpdate` path is copied from the OLD dir (the current `dest`, still in place; never from `dest.old`) into the stage, replacing the packaged copy; absent paths skipped.
- **Preserve missing extras (update)**: after explicit preservation, for each `preserveMissingOnUpdate` directory copy old files/directories missing under the extracted stage (recursively). Existing packaged files/dirs win on conflicts; for shared directories, recurse and copy only missing descendants. Source directories containing reparse points abort with exit 5, without committing any changes. Absent sources skip; an existing source that is not a directory fails. This is for third-party plugins, not a substitute for a versioned catalog. Any old plugin absent from a newly shipped archive may remain, and compatibility is not guaranteed.
- **Swap** (install/update), using `os.rename` only (never `os.replace`/`shutil.move`, so an existing target makes it fail instead of being overwritten): (1) `dest` -> `dest.old` (skipped if dest absent); (2) stage -> `dest`; (3) write state (the commit point); (4) delete `dest.old`. Rollback applies only to failures before (3) completes, including (3) itself raising: if step 2 ran, delete the new `dest`; then `os.rename` `dest.old` back; state stays as it was. If rollback fails: leave both, exit 5 naming them (next op hits the both-present rule). PermissionError at step 1 or 2 -> exit 6, nothing changed. After (3) there is no rollback; if only (4) fails: success plus the stderr line `warning: could not delete <dest>.old; delete it before the next operation on <id>`.
- **update ID**: the catalog entry is the pin. Compare installed (`version`, `sha256`) with the catalog's: any difference (version up or down, or a changed digest at the same version) triggers the update, so pin changes always reach users; never "latest". Identical and dest present -> no-op without downloading, exit 0, `changed:false`. Dest absent -> repair: reinstall, `changed:true`. To force a reinstall of an identical pin, `remove` then `install` (preserveOnUpdate does not apply to that). The new state entry stores the catalog's `version` and `sha256`.
- **remove ID**: no recovery step. Delete `dest` (missing is fine; a link is unlinked, never followed; a regular file -> exit 5), then delete `dest.old` if present (both present is fine here), then **delete the state entry LAST** (state write). Any failure, including the state write, aborts with the entry kept (PermissionError -> 6, else 5); retry finishes. A crash leaves an entry without dest (retry `remove`, or `update` repairs), never a dest without an entry. Uses the state entry's dest. Removes everything in dest incl. user data; never touches other dirs or ROOT.

## Acceptance
Under `python -I`: malformed catalog (TODO sha256, unsafe paths, device-name id, non-https url) -> exit 2 naming the field; zip-slip -> zero files; bad SHA -> nothing installed; failed install/update keeps previous dest and state (incl. a failing state write); swap never overwrites an existing target; kill after each swap step recovers or aborts per sec. 5; stale stage is wiped, not reused; remove never leaves a dest without an entry; junctions are never followed or deleted through; resolve errors change no dest or state (ROOT and the lock file may be created); a changed `sha256` at the same version, or a state entry without `sha256`, triggers update; `--json` always one envelope, `-h` exits 0; second process -> exit 6; locked dest -> exit 6 with state unchanged; identical-pin update is a no-op only while dest exists; first run creates ROOT. End to end with no PATH/shims: `python -I portakit.py install jq` then `portable\jq\jq.exe --version` works.

## Local air-gapped vendor archive contracts (2026-10-21)

- `--archive PATH` is accepted only by `portakit.py install ID` or `update ID`; offline deployment uses the same `fetch_archive` for SHA and size, `extract` ZIP safety checks and staging/rollback. The user-chosen source file is read-only, may be outside the installation root, must not be a symlink/junction at any ancestor, and is not deleted. A digest mismatch fails before committing any tool directory or state. No network attempted when provided. `--recommended` with `--archive` is a usage error to prevent hidden plugin fetches.
- `scripts/toolsets.py apply PROFILE --yes --offline-dir DIRECTORY`: validated catalog tool IDs resolve to exact pinned vendor basename filenames; preflight the *whole missing selection* for file existence, reparse links, max size, SHA-256 **before ROOT creation/any new install** (unless ROOT already existed for state inspection). Rechecks inside batch lock and each core child install receives explicit `--archive SOURCE`; no silent Internet fallback. Already-installed matching tools do not require vendor source files. All-catalog offline batches don't download additional recommended settings/plugins; `--recommended` is rejected.
- Installed applications that automatically offer privileged services or network features (e.g., Everything NTFS indexing) may have runtime effects **when users explicitly launch** them; the ZIP installation itself does not launch GUI or service. GUI acceptance and corporate IT policy are separate release gates. 7zr is a 7z-only executable, not the full 7-Zip program.

## Full 7-Zip official SFX-as-DATA extraction contract (2026-10-21)

- An additional **restricted** artifact type `sfx7z` is accepted only for pinned ID `7zip` (catalog-pinned x64 vendor SFX). It is never launched as an installer. Rather, the already managed `7zr` is looked up in the validated catalog and checked against saved state and actual `7zr.exe` SHA before any vendor download; no automatic prereq install.
- `portakit.py extract()` parses `7zr.exe l -slt` output to validate 7z type, the independent SFX bounds above, relative DOS-safe paths, no case-insensitive collisions, encrypted/link/special files or file-as-dir. Calls `7zr x -y -bd` into existing private staging dir, verifies complete expected filesystem, link-free and byte-size matching, and delegates to the original transactional rename/rollback. Only trusted `7zr` EXE is spawned; vendor SFX installer and bundled `Uninstall.exe` are NEVER spawned.
- `toolsets.json`: `7zr` and `7zip` both have exclusive `files` primary domain; `portable-productivity` includes them in prereq-first order. `apply --offline-dir` verifies every missing original vendor file before any installation and rechecks within per-tool install. Neither core nor toolsets register Explorer shell menus or modify system PATH.
