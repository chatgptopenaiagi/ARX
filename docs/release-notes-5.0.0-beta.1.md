# ARX 5.0.0 Beta 1

Package `5.0.0b1`. Prepared artifact identity `5.0.0-beta.1`.

Rust executable discovery now survives version-command failures, including Windows error 183. The Engineering tab and CLI show the resolved location, caller context, execution health, verification scope and project relevance separately. Users can run an explicit Rust version probe or the bundled offline native smoke workload.

On the acceptance workstation, the same account reproduced error 183 from its ordinary desktop shell. The cross-profile Rustup home denied directory enumeration to that context. The elevated shell could enumerate it and both proxies returned 1.100.1. ARX now includes these context observations and continues past inaccessible discovery roots.

The report engine compares observations across scopes, migrates ARX 4 machine envelopes in memory, and exports a public projection. The project engine reads build declarations for Rust, Python, Android, native and web projects. Preflight lists provider alternatives, constraints and remaining tests for the requested artifact. GPU evidence retains both WMI and NVIDIA memory observations. ISF exchange and validated-writer preparation are optional and offline.

The version-specific Windows installer preserves earlier installations. See [the engineering guide](arx5-engineering.md) for functionality, installation and boundaries and [the verification report](../reports/ARX-005-FINAL.md) for tested scope.

