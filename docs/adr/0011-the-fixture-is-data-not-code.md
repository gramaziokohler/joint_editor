# The Fixture is declarative data, never Python

A Joint Module has to run against something: beams, cross-sections, role bindings, parameter values. The obvious choice is a second Python snippet that builds a `TimberModel` — strictly more flexible, and it is already what the `compas_timber` pytest fixtures look like, so developers could paste a failing real-world case straight in. We chose declarative data anyway.

The Fixture is the one place the eventual no-code layer has to attach. Every non-code way of describing a joint must eventually say "and here is the situation it applies to." As data, a Fixture can be manipulated by UI, swept by dragging a slider, diffed, versioned, and saved beside its module as a test fixture. As code, each of those needs a parser, and the tool would be doing AST analysis to answer questions like "what angle are these two beams at."

Data can be promoted to code later behind an advanced toggle. Going the other way means writing the analyser we just avoided.

## Consequences

- Fixtures that a Python snippet could express trivially may be awkward or impossible; the schema has to grow to meet them.
- Parameters whose values are neither numbers nor booleans — `MiterPlaneSpec`, `Fastener` — are held as serialized COMPAS `Data` rather than as constructor expressions. Those that cannot be expressed that way are shown as read-only at their default, which is honest but limiting.
- A Fixture is bound to a *class*, not a module: modules legitimately define several `Joint` subclasses (`plate_butt_joint.py` defines three), and each wants a different topology. Candidate classes are those subclassing `Joint` **and defined in this module** — imported bases do not count. Exactly one is selected silently; several offer a picker whose choice the Fixture stores.
