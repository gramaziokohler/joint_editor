# The workbench explores; it does not assert

Because Runs are pure and cheap, automated correctness checks look easy: run a Fixture, run it again under a rigid transform, and compare. `BTLxProcessing` parameters are expressed relative to a `ref_side`, so under a global rotation they should be bit-identical — an exact check with no tolerance. `TOliGinaJoint` would fail it today, at `oligina.py:116`, where it reads `Vector.Zaxis()`. We are not building this.

Equivariance is not correctness. The twenty-three sites across `connections/` that select a ref side by `min`/`max` over an incidence dict exist precisely so the joint *changes* which face it picks as the configuration changes. Whether a particular flip is right at a particular angle is a judgment about carpentry, not a property that can be asserted — an automated check would confidently report "not invariant" while the developer's real question is where a carpenter would put the cut. Assertions belong in the repository's test suite, written after you know what correct looks like. The workbench exists to help you find that out.

Validation is therefore visual: the developer drags a slider and watches the geometry update live. The workbench's contribution is making the picture legible — camera locked to the Fixture frame during global rotation, so an invariant joint sits still and a world-axis leak visibly crawls — not delivering a verdict.

The one exception is developer-declared: a Debug Value marked with `debug.value()` is plotted across a Sweep. That tracks what the author asked to track, rather than inferring interest across dozens of intermediate values, and it still offers no opinion about whether a change is right.

## Consequences

- No invariance diagnostics, no lint rules, no suppression comments.
- Finding the angle at which a joint breaks requires a person watching, unless they marked a value.
