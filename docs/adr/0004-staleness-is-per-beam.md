# Staleness is per-beam; there is no global "last good" geometry

The obvious design is binary: a Run either succeeds and updates the viewport, or fails and the viewport holds the last successful geometry. `compas_timber` does not fail that way. `Beam.compute_geometry()` swallows `FeatureApplicationError`, records it on `beam.debug_info`, and returns the geometry as it stood before the failed cut; `process_joinery()` defaults to `stop_on_first_error=False` and collects `BeamJoiningError`s. Partial success is the normal outcome, and one beam can be clean while the other is not.

So each beam is independently Live or Stale, and only the outcomes that produce no geometry at all — syntax/import error, a raise at class-definition time, or Worker death — make every beam Stale. An exception `compas_timber` does not swallow, raised while one beam's geometry is computed, makes that beam alone Stale. A failed feature or a failed joint leaves the beam Live and flagged, drawn together with the `feature_geometry`/`element_geometry` pair carried on the error. That picture explains the failure; last-good geometry would hide it.

## Consequences

- Stale beams must render ghosted. A viewport that silently freezes while the developer keeps typing is the failure mode this whole design exists to avoid.
- The Run's output contract is per-beam, not per-Run: geometry plus a liveness flag plus attached errors.
- Run cadence and ghosting cadence are separate. Runs fire on a ~300 ms idle debounce; ghosting waits on a ~1 s fuse of continuous failure, so the syntax errors a developer passes through while typing never dim anything. The fuse is a rendering decision in the webview — the Worker still reports liveness honestly per Run.
