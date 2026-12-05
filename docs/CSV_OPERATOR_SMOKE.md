# CSV tools: one-command synthetic Windows smoke (2026-10-31)

**Goal:** Let an authorized operator compare an existing Miller executable and a separately acquired xan executable using the same tiny, deterministic CSV correctness checks. Do not run either vendor program from CI. No installation or vendor file is bundled.

This design follows [VerySimpleGuide](https://github.com/greatgc-flow/VerySimpleGuide) at main commit 0aef4e93cbd9b746c4927f08ce9bfda685e897e4: [decision rules](https://github.com/greatgc-flow/VerySimpleGuide/blob/main/01_METHOD/DECISION_RULES.md), [CLI contracts](https://github.com/greatgc-flow/VerySimpleGuide/blob/main/02_STANDARD/CLI_STANDARD.md), [observation/evidence](https://github.com/greatgc-flow/VerySimpleGuide/blob/main/02_STANDARD/OBSERVABILITY_EVIDENCE_STANDARD.md), [real-world gates](https://github.com/greatgc-flow/VerySimpleGuide/blob/main/04_ASSURANCE/REALITY_GATES.md) and [feedback closure](https://github.com/greatgc-flow/VerySimpleGuide/blob/main/01_METHOD/OPERATIONAL_FEEDBACK_LOOP.md). It uses those principles without importing a framework, copying an entire policy package, or claiming certified conformance.

## Usage (Windows, Python 3.11+)

**1. Free and read-only discovery:**

~~~cmd
python -I scripts/csv_operator_smoke.py
python -I scripts/csv_operator_smoke.py plan --rows 10000
~~~

Exit code 2 = PLAN_ONLY / not executed. No files created and **no vendor process started**.

**2. Only if company policy and an isolated offline test machine explicitly allow running the two exact local executables:**

~~~cmd
python -I scripts/csv_operator_smoke.py run --miller-exe D:\ApprovedTools\miller\mlr.exe --xan-exe D:\ApprovedTools\xan\xan.exe --evidence-dir D:\LocalEvidence\CSV-001 --rows 10000 --timeout-sec 20 --yes --approved-offline
~~~

The evidence directory **must not already exist**. This is a new scratch location, not a production data directory or a PortaKit managed tool directory. Neither binary is downloaded, copied into the repo, installed, or added to PATH by the script. The program rejects absent/misnamed executables and reparse/symlink paths before launching. Flag --approved-offline is the **operator's assertion**, not proof of physical isolation, process sandboxing, network blocking or a valid company license. Third-party executables can still create processes, write outside the evidence directory, access the network when available and be intercepted by EDR. Only use a genuinely isolated, nonproduction, authorized host.

## Exactly four executable checks

| Tool | Command semantics | Expected result |
| --- | --- | --- |
| Existing Miller | mlr --csv count bulk.csv | Header count plus exact requested number of synthetic data rows |
| Research-only xan | xan count --check-alignment bulk.csv | Exact number of synthetic data rows (no header) |
| Existing Miller | mlr --csv cut -f id,name edge.csv | Header and five rows with the two selected columns |
| Research-only xan | xan select id,name edge.csv | Same semantic CSV content, irrespective of newline/quote representation |

Upstream references: [Miller manpage](https://github.com/johnkerl/miller/blob/main/docs/src/manpage.md), [xan count](https://github.com/medialab/xan/blob/master/docs/cmd/count.md) and [xan select](https://github.com/medialab/xan/blob/master/docs/cmd/select.md).

Only synthetic UTF-8 CSV is generated. The small file includes Korean, accented Latin, emoji, commas, double quotes, empty values, CRLF and a multiline field; the separate bulk file contains the configured number of rows. Each call has a bounded timeout and runs with no shell, no user-supplied expressions and no real MES/PLC data. Vendor stdout is interpreted as **semantic CSV or integer output**, not a platform-specific raw byte-for-byte match. Nonzero exits, wrong data, invalid encoding, timeouts, unexpectedly large captured output, mutated source CSV or EXE, and unexpected files **inside the evidence workspace** block the result. A **zero exit with nonempty stderr** is now `STDERR_REVIEW` rather than `PASS` even when stdout matches: the tool captures byte length and SHA, not the stderr body, so a warning needs separate operator review. This fails closed without inventing a performance ranking or silently accepting an alignment/encoding warning. The script cannot detect or prevent files the vendor writes outside that workspace, or child-process/network effects.

A successful run is **FUNCTIONAL_PASS_ONLY**, with operator-local EXE SHA-256 fingerprints and exact console-mirrored evidence in result.json and console.log. Exit codes: **0 = just these four functional checks passed**, **2 = one or more observed checks blocked/failed, or read-only plan pending**, **1 = invalid usage/preconditions/local evidence I/O**. None of these values admits xan into the tool catalog or establishes a vendor binary's provenance.

**Cross-evidence rule:** A `PASS` record must have `stderrBytes=0` as well as zero exit and complete output. The read-only `verify_csv_evidence.py` rejects a `PASS` report claiming nonzero stderr; a `STDERR_REVIEW` record is internally consistent only with zero exit, nonempty bounded stderr, and overall `BLOCKED`. Historic evidence with warnings previously labeled `PASS` must be reviewed anew; this source rule is not a claim that either vendor actually emitted a warning.

Plan mode reads the checked-in xan research ledger to label its sample commands.
Keep the ledger with the script when copying the source tree for offline use.

<!-- policy:csv-bounds -->
`--rows` accepts 1–100,000 (default 10,000). `--timeout-sec` accepts 1–120 seconds (default 20). Each stream keeps up to 256 KiB plus an overflow marker byte.
<!-- /policy:csv-bounds -->

**Output safeguards:** Each vendor's stdout and stderr are read simultaneously. On the first excess byte the script attempts to terminate the **direct** vendor process; the normal per-call timeout also terminates that direct process. It does not wait for an unbounded pipe spool to finish, and an over-limit SHA covers only the **captured prefix**, not all bytes the vendor attempted to write. A timed-out process may have already written elsewhere. These are **Python process-level safety checks, NOT Windows Job Object process-tree enforcement, RAM/CPU/disk quotas, sandboxing, license validation or network isolation**. The script cannot guarantee cleanup of grandchildren or filesystem writes outside its evidence workspace. Run only in a genuinely protected nonproduction offline Windows environment.

The report explicitly retains vendor archive provenance, corporate EULA/OSS/EDR/transfer rights and performance ranking as **NOT_VERIFIED / NOT_ASSESSED**. The command records individual elapsed milliseconds but **one pass is not a representative benchmark**, nor CPU/RAM measurement. Manual side effects outside its local scratch directory and network isolation remain unmeasured.

## Optional extended compatibility input matrix (source only)

The original smoke remains exactly **four** fixed count/select cases.
For reproducible *additional* BOM/UTF-16/invalid CSV and numeric sort/group
operator checks, use [synthetic compatibility fixture preparation](CSV_COMPAT_MATRIX.md).
Its default is a no-write plan, and explicit `--out-dir NEW_DIRECTORY`
creates five bounded CSVs plus SHA/byte-count JSON and exact console evidence.
It **never invokes** either vendor. A successful preparation is not a runtime
comparison and does not change `result.json` schema v1 or the independent
source/runtime evidence crosscheck. Execute separately only under operator policy.

## Optional pre-execution original-file check

Before any separately authorized runtime smoke, an operator may use the
[read-only xan ZIP original preflight](XAN_ZIP_LOCAL_PREFLIGHT.md) against
the approved local official release archive. It validates a local original's release-metadata SHA, size, CRC and safe ZIP
structure; its **optional `--exe ABSOLUTE_PATH`** checks that a separately
supplied local `xan.exe` is byte-for-byte identical to the verified ZIP
member, **without extracting or running it**. This is a meaningful local
chain-of-custody check, but NOT independent publisher authentication,
execution authorization, enterprise EULA/EDR approval, malware assurance,
or a sandbox. Do not run a vendor executable until separate operator and
security approvals exist.

## Boundaries and follow-up

- **In scope, verified by isolated headless CI:** consent and Windows gates, direct-path validation, 4-case command contract, Unicode/quoted CSV parsing, output and timeouts, drift and workspace checks, no overwrite, deterministic local evidence. CI uses **fake vendor responses, synthetic EXE placeholders and short Python-only subprocesses** to validate live stdout/stderr caps and timeouts; it never launches xan or Miller vendor programs.
- **Separate reality gates, not yet verified:** Windows x64 ZIP SHA for the selected xan release from a locally obtained original; expanded size; real Miller/xan exe identity and version; actual Windows offline console correctness; 100k+ rows, BOM, UTF-16, deliberately malformed CSV, numerically typed sorting/grouping, concurrent/memory-heavy operations; CPU/RAM/disk and repeated cold/warm run metrics; unapproved network writes; all bundled OSS notices, company approval, EDR and transfer/redistribution rights.
- **Acceptance/feedback:** [PortaKit Issue #25](https://github.com/greatgc-flow/portakit/issues/25) stays OPEN until **independent real original + enterprise acceptance evidence**. This source-only PR is implementation and headless test evidence, not a field pass or Issue closure. If a real test differs, record the exact binary SHA, scope, host, result, and next action there without posting enterprise-sensitive data.
- **Very Simple decision:** One optional module; read-only plan as the default; one explicitly authorized run path; fixed, well-sourced commands instead of generic user-defined shell execution, benchmarking DSL, new provider layer or catalog promotions. External binary execution is a stronger reality gate than structural checks, never conflated with them.

No automatic download, installation, network connection, privileged driver, registry mutation, scheduled task or default listener is introduced.

## Optional operator acceptance sequence

For the exact local-source SHA/ZIP member vs separately approved isolated Windows xan/Miller functional evidence workflow, follow the [operator acceptance package](CSV_XAN_OPERATOR_ACCEPTANCE_20261031.md). It keeps legal/EDR, actual binary runtime, real network isolation and performance as independent NOT_VERIFIED gates. No vendor runs are started by this guide.

## Post-run read-only chain check

For existing approved operator evidence, [verify source ZIP ↔ executable ↔ CSV smoke records](CSV_EVIDENCE_CROSSCHECK.md) without starting new vendor processes or changing files by default. This is an internal-consistency check, not runtime/enterprise release approval.
