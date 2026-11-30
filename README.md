# ATP Workbench

Proposed terminal application for Persistent ATP. A researcher submits a theorem in ordinary language, leaves the terminal and later reconnects to the same investigation. The standalone and Docker distributions share the terminal client and session service.

This checkout contains the specification and package layout. The interactive command, proof integration and release bundles are planned.

- [Interface specification](docs/interface-spec.md) covers startup, user interaction, execution ownership, recovery and acceptance.
- `src/atp_workbench/` reserves the modules for the terminal client and local service.
- [Docker packaging](deploy/docker/README.md) and [standalone packaging](deploy/standalone/README.md) describe the two release targets.
- [Acceptance scenarios](tests/README.md) describe the first end-to-end checks.

The application directory has its own Python package metadata so it can be extracted as the root of a separate Git repository. Engine development, SDK releases and proof state remain owned by Persistent ATP.
