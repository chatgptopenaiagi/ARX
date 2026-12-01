# ARX 5 engineering guide

## Install offline

Extract the complete Windows x64 portable archive and start `ARX.exe`. The console executable works independently. The installer uses a version-specific empty directory and an independent uninstall entry. Uninstall through Windows Installed Apps. Retain the Python wheel with its dependency wheels in one local directory for an offline installation.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install --no-index --find-links .\wheelhouse arx-prescanner==5.0.0b1
.\.venv\Scripts\arx --help
```

The Python package uses platform-neutral Python source. Hardware and Windows metadata discovery are tested on Windows x64. The frozen Windows distributions contain native code.

![Provider and project assessment diagram](images/engineering-architecture.svg)

## Observe and inspect

In the Engineering tab choose **Observe**, **Select project**, or **Open report**. The navigation list switches between the hardware, runtime, capability, project, contradiction and readiness views. Filter the current list and select a row for its evidence. Compare takes the earlier file and uses the displayed observation as the current one. The Settings view controls session appearance.

```powershell
arx scan --scope quick -o quick.json
arx scan --scope standard -o machine.json
arx scan --scope deep --root D:\Tools -o extended.json
arx capabilities --report machine.json
arx explain rust --report machine.json
arx project --path .\example
arx compatibility --path .\example
arx preflight --target apk --path .\example
arx preflight --target whl --path .\example --workspace-bytes 1048576
arx compare quick.json machine.json
arx export machine.json --public -o shared.json
arx verify-report shared.json
```

![The desktop Engineering tab displaying a sanitized Rust regression fixture](images/engineering-rust-evidence.png)

Unqualified project, resolve and single-target compare commands retain their ARX 4 meanings. Use two report arguments for offline comparison. New engineering outputs require a fresh filename. Existing ARX 4 JSON and user settings can be opened in place. The former active scan path is available through the explicit legacy runtime verification command. Legacy Codex, software inspection and AI Compute interfaces retain their independent schema versions.

Scans read executable metadata, PEP 514 registrations, selected environment paths, bounded project manifests, CIM and fixed NVIDIA inventory queries. Standard scans do not import provider packages. A DEEP root can contain an executable directory, a bin directory, or Python environments. Use `--creative-manifest` with a local ISF creative provider inventory to add recorded locations. ARX checks files and interpreter-specific metadata separately from historical verification. Registry evidence is never required for standalone use.

## Verification and impact

```powershell
arx verify-provider rustc -o rust-version.json
arx verify-rust-workload -o native-workload.json
arx verify-sqlite -o sqlite-fts5.json
arx scan --path .\example -o project.json
arx anticipate python 3.15.0 --report project.json --architecture x64 --workspace-bytes 1048576
arx wheel-check my_app-1.0-cp313-cp313-win_amd64.whl --interpreter C:\Python313\python.exe --report machine.json
```

Verification commands execute a selected binary and may initialize its runtime. Run them in the shell whose behavior is being measured. The smoke workload compiles and runs fixed local Rust code in a temporary directory. Project manifests and imported reports never supply executable commands. CLI status 0 denotes completion, 2 invalid input or an I/O failure, and 3 a failed explicit verification or blocked production target. A completed observation may contain unknown or failed checks.

## Report contract and comparison

[The JSON schema](../schemas/engineering-report-5.0.schema.json) defines the exchange fields. A provider has independent presence, resolution, execution health, verification, compatibility, relevance and resource feasibility. A failed version command preserves the path and provider presence. The Windows context includes effective administrator membership and a read-only access check of the selected Rustup home. Workload verification carries its evidence and process context. Preflight status covers the specific listed prerequisites. Version and resource predicates abstain when evidence is unavailable. Historical comparison requires matching detector version, context and coverage before marking a formerly present provider unobserved within scope.

ARX 4 envelopes with scanner identity and schema 0.1 or 0.2 migrate on read. Inspect the original legacy evidence for precision that the new fields cannot recover. An old Boolean with no path or execution evidence yields unknown health. Report reading enforces file-size, structure, field-type and duplicate-key limits. CSV and spreadsheet exports summarize providers. JSON, HTML and Markdown carry the full report. Excel and PDF exports use the optional Python package extra `reports`.

## Privacy and ISF exchange

Detailed observations may identify a workstation, private project, user profile or toolchain installation. Keep these local. `export --public` constructs a projection from permitted dimensions and measurements, removing free text, executable paths, absolute project locations and device identifiers. Context hashes allow correlation across exports and should be treated as pseudonymous. Imported data remains inert.

```powershell
arx isf-export machine.json -o exchange.json
arx isf-dry-run exchange.json -o writer-input.json
```

The exchange contract is `arx-isf/1`. It includes a report fingerprint, context identifier, observation time, provider states, provenance and limitations. The dry run validates the exchange and produces records for the existing ISF validated writer. Writer input contains the local operator profile and evidence path. Keep it local. Only a separately authorized operator should submit those records to a registry. ARX has no database write command.

## Limits

Version constraints cover declared ranges the evaluator can interpret. Arbitrary Gradle code, dynamically computed build settings, transitive dependency graphs and cross-compilation link requirements can remain unknown. Python observations cover bounded prefix metadata. Local build tests are required for native wheels and framework functionality. GPU runtime DLL classification describes file role. Reading its name or PE header cannot establish successful loading. Database service inventory does not establish a connection, schema compatibility or FTS5 support. Current storage measurements need a measured workload budget before predicting fit. Resource pressure varies over time. Inference and recommendations carry no statistical failure probability.

