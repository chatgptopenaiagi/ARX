# ARX 5.0.0 Beta 1 · Engineering verification

The Windows installer, portable desktop, standalone CLI and Python distributions were built from the ARX 4.0.1 Beta 1 release lineage. 315 automated tests passed with zero failures and zero skips. The local release is operational within the scopes below. These results were recorded before publication.

## Baseline and preservation

The latest GitHub release found during preparation was `v4.0.1-beta.1`, published on 17 November 2026 at 13:49 UTC. The tag resolves to `bca7232bce200bc22f9cd8fee34fe17fc6a0b604`. Remote main had a divergent Beta 6 lineage. An isolated checkout on `development/arx-005` preserves the tagged AI Compute, GPU and installer features. The requested Git tag and Python package version were available.

## Rust regression and process context

The original private 4.0.1b1 report was opened in place and hashed before and after reading. It recorded error 183 for both proxies and access denial for Gradle. Rustc and Cargo were symbolic links to rustup.exe. With the same Windows account and installed-application working directory, the ordinary desktop shell could resolve the proxies but could not enumerate the cross-profile Rustup home. Both legacy version probes failed. The elevated shell could enumerate that directory and both tools returned 1.100.1. The Python child retained its parent’s identity, PATH and Rustup home in both runs. The directory ACL granted access to the owner, SYSTEM and the administrators group. No toolchain or permission change was made.

The 4.0.1b1 code converted a nonzero process exit into a false detection Boolean. The frozen 5.0.0b1 CLI recorded PRESENT / PROBE_FAILED and ACCESS_DENIED on the Rustup home in the ordinary desktop context. A separate disposable regular-file Rustup home reproduced the same error text, demonstrating why error 183 alone cannot establish the filesystem condition. The historical report did not record its original token.

| Rust case | Observed outcome |
|---|---|
| A | PRESENT / HEALTHY; version 1.100.1 |
| B | PRESENT / PROBE_FAILED; native error 183 in ordinary desktop context |
| C | PRESENT / NOT_ON_PATH; isolated PATH |
| D | PRESENT / PROBE_FAILED; disposable Rustup home without a default toolchain |
| E | NOT_FOUND_IN_SCOPE; isolated PATH and empty Cargo home |
| F | FUNCTIONALLY_VERIFIED; fixed compile, test and execution in the identified initialized shell |
| G | Four Android target directories observed; physical device execution NOT_TESTED |

The copied existing Cargo fixture passed four offline tests and printed `Calculation: 20 + 22 = 42`. The ARX native workload independently compiled and ran its own test and executable. Verification is bound to the initialized caller context.

## Discovery, reports and compatibility

The deep acceptance scan covered 30 supported creative providers and observed 76 of 92 provider identifiers across 24 capability groups. All 30 creative providers had current file or package evidence. Historical ISF manifest results remained separate. The scan returned 12 interpreter records including 2 aliases. No Torch metadata was observed in the checked prefixes. This leaves other prefixes and GPU execution open.

Two native compiler installations, two Android SDK roots, one CUDA Toolkit and four Android Rust target directories were observed. NVIDIA tooling reported 6,442,450,944 bytes of VRAM and WMI reported 4,293,918,720. The report retains both and prefers the driver measurement because AdapterRAM is a 32-bit property. The single-NVIDIA-device correlation is inferred.

Compatibility rules cover provider alternatives, declared version ranges, Python prefix isolation, wheel filename/ABI/platform tags and static Android compile-platform declarations. Preflight also checks explicitly supplied workspace capacity. The packaged CLI identified an intentionally oversized hypothetical workspace budget. The in-memory SQLite FTS5 functional query passed. Existing database services were inventoried without connecting to them.

Public-safe JSON, CSV, HTML and Markdown were exported. The public JSON passed the schema and workstation identifier checks. Python PDF and XLSX summaries were reopened and inspected.

## Project acceptance

| Selected project scope | Languages | Requirement checks | Preflight |
|---|---|---:|---|
| static-web | HTML | 0 | web NOT_REQUIRED |
| rust | Rust | 2 | rust-native UNKNOWN |
| android | Android, Gradle, JavaScript | 21 | aab UNKNOWN, apk UNKNOWN |
| native | C/C++ | 2 | native-library UNKNOWN |
| python-scientific | HTML, Python | 47 | web NOT_REQUIRED, whl BLOCKED |
| web-creative | JavaScript | 2 | No inferred production target |
| database | JavaScript, Python | 47 | No inferred production target |
| rust-database | Rust | 2 | rust-native UNKNOWN |
| native-python | Python, Rust | 3 | native-library UNKNOWN, whl UNKNOWN |

The static web client required no build step. The Android project required the SDK, JDK and Gradle wrapper or equivalent. The creative Node project supplied two creative dependency declarations. The database lab supplied database dependencies; its contents were not queried. These results assess evidence, and a BLOCKED result describes the observed prerequisite set.

## Performance

| Scan | Seconds | Provider queries | Directory entries sampled | Python process peak MiB | JSON bytes |
|---|---:|---:|---:|---:|---:|
| quick | 2.04 | 0 | 10,750 | 40.6 | 117,622 |
| standard | 2.68 | 2 | 12,574 | 41.7 | 181,274 |
| deep | 2.33 | 2 | 12,642 | 42.7 | 205,703 |

Offline legacy comparison including both file reads took 0.019 seconds. GUI startup through first render in the screenshot harness took 1.23 seconds. Each timing is one workstation observation. The process peak is cumulative within the measurement process. Per-project scan and parsing times, directory caps and timeout counts are in the verification JSON.

## Installation and registry verification

The extracted portable archive matched all 80 files in the tested desktop payload. The installer registered the requested version, exported a real scan, exercised both Machine DNA scans, file inspection and comparison, rejected duplicate registration, and removed its own files and registration. Prior ARX installation fingerprints and registration remained intact. Python 3.13 installed the wheel with the package index disabled and ran a real quick scan and public CSV export.

The optional writer batch contained 92 observations. A malformed second record rolled back the first record in its transaction. The first valid batch committed, and the second returned 92 duplicate receipts with the same event IDs. The project, provider-resolution component, implementation fingerprint and Software DNA were registered in the isolated registry. The isolated session also registered the seven release fingerprints and closed at 2026-11-30 19:29:07 UTC. The live registry was unchanged.

## Deliverables

| Local release artifact | Bytes |
|---|---:|
| ARX-5.0.0-beta.1-CLI-Windows-x64.exe | 13,570,644 |
| ARX-5.0.0-beta.1-ISF-integration.zip | 54,082 |
| ARX-5.0.0-beta.1-Setup-Windows-x64.exe | 15,791,608 |
| ARX-5.0.0-beta.1-Windows-x64.zip | 17,482,981 |
| ARX-5.0.0-beta.1-offline-wheels.zip | 347,666 |
| arx_prescanner-5.0.0b1-py3-none-any.whl | 209,647 |
| arx_prescanner-5.0.0b1.tar.gz | 242,928 |

[Download the prerelease artifacts](https://github.com/chatgptopenaiagi/ARX/releases/tag/v5.0.0-beta.1). [SHA-256 manifest](../manifests/SHA256SUMS.txt) · [Verification data](ARX-005-VERIFICATION.json) · [Machine-readable engineering results](ARX-005-FINAL.json) · [Engineering guide](../docs/arx5-engineering.md).

## Remaining limits

- Project analysis reads bounded static declarations. Dynamic Gradle configuration, transitive dependency graphs, signing material, and full Gradle/JDK/CUDA compatibility matrices remain unresolved where direct evidence is unavailable.
- Prediction evaluates declared version constraints, observed native targets and an explicitly sized workspace. Component-level download, extraction, installation and peak build-space estimates require measured inputs; this release does not infer them from project names.
- Windows provider discovery is scoped. Two directories reached the entry limit in standard and deep measurements. The recorded Python package sets cover the observed interpreter prefixes and supported metadata. User-site, embedded or unselected providers may require additional roots or explicit runtime verification.
- GPU driver queries and DLL inventory do not validate native library loading or GPU execution in each Python environment. Shared GPU memory and unsupported architecture details can remain unknown. Device correlation for the RTX 3050 disagreement is inferred.
- The ISF bridge has been tested with the local schema-3 validated writer on a separate database copy. Live import, public release and signing require separate authorization.
- The installer and portable application were exercised on this Windows x64 workstation. Physical Android execution, production signing, a full screen-reader/DPI matrix, and actual builds of every candidate project were outside these acceptance runs.
- PDF and XLSX summaries were exercised from Python with their optional libraries. The standalone frozen builds were verified with the built-in report formats.
