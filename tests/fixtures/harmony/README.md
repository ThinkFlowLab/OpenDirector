# Harmony development fixtures

These files are repository-only test facilities. Production packages, the
exported DevEco project, HNP and HAP do not include them.

- `legacy/`: earlier stage compositions, request fault injection, transport
  observations and measurements. Importing repository `tests` explicitly opts
  into their namespace paths. Production `opendirector_local` never loads these paths.
  Standalone test subprocesses must also opt in; do not add fixture paths to
  production entry points or installed wheels.
- `stage/`: earlier stage pages, fixed media, diagnostic Python/ArkTS and test
  certificates. `build_media_page.py` emits only here; the fixture generators
  emit into `stage/media`, separately from the production media inventory.
- `web/`: development observation UI. It imports the actual production players
  through `ObservedPlayers.tsx`. `playbackEvidencePlugin.ts` applies only
  `playback-evidence-patches.json` observation deltas, with exact production
  source hashes and edit contexts. Any playback source change requires reviewing
  these deltas. There is no second player implementation.
- `native/`: optional diagnostic NAPI/runner code and the former development
  declaration file. Production CMake defaults diagnostics OFF. A development
  build must explicitly provide this directory with
  `OPENDIRECTOR_DEVELOPMENT_FIXTURES` and enable `OPENDIRECTOR_DEVELOPMENT_DIAGNOSTICS`.
- `native-tests/`: process ownership, launch, cancellation and old page tests.
  They exercise the shared production runner/supervisor; the runner diagnostic
  tests enable the optional development build and include `native/`.

Normal product workflows are covered by the `test_harmony_*_5*.py` integration
tests through `runtime_host.py` or the production composition, alongside original
desktop browser scenarios. Faults and observation pages are not product routes.

`generation_host.py` composes the original controlled provider fixtures with the
actual Harmony `runtime_host.py`. It preserves original scenario assertions and
CLI behavior. Controlled generation launchers explicitly pass their runtime into
`run_host`; `tests.controlled_network` rejects non-loopback sockets if a mock
transport is accidentally lost. These helpers are absent from product wheels.

`prior-025-python.zip` contains only the first-party Python/contract files needed
by the retained 0.25.0 upgrade regression. They were extracted from the genuine
prior HNP and rebranded using the migration rules. The adjacent JSON records the
original HAP digest and transformed fixture digest. Native libraries, third-party
packages, runtime, signatures and historical media are excluded. This fixture is
never installed in the product and introduces no compatibility entry point.

`tests/support/artifacts.py` creates ignored evidence directories on demand. Tests
must not require historical `.local/` reports or a historical virtual environment.
