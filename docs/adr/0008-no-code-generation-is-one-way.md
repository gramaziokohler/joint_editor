# No-code joint definition generates code once and never reads it back

The planned no-code layer is feature composition: choose from the `BTLxProcessing` types, anchor each to a `ref_side` through the UI, and have the tool write the `add_features()` body. That generated code is then ordinary source — hand-edited freely, and never parsed by the UI again.

Round-tripping would mean maintaining a bidirectional mapping over arbitrary Python, which forces constraints on what a developer may write inside `add_features()` so the parser can keep up. The first time someone writes something the round-tripper cannot model, it either mangles their code or silently stops updating. The whole premise of this tool is that the artifact is real source for real contributors, so the source wins and the UI yields.

Adjusting an existing joint without reading Python is still possible, but only through the Parameter Panel, which edits Fixture data rather than source and therefore round-trips safely. Making a joint adjustable is a matter of exposing the right constructor parameters, not of parsing its body.

## Consequences

- The no-code layer is a first-run affair: it seeds a Joint Module and then has nothing further to say about it.
- A joint whose behaviour should be adjustable must expose it as a constructor parameter.
