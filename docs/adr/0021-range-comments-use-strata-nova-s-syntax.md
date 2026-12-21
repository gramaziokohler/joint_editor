# Range comments use Strata Nova's syntax

ADR-0013 made a trailing comment the way to declare a Knob's range, `# 0..40`, optionally `# range: 0..40 step 0.5`. [Strata Nova](https://github.com/gramaziokohler/strata-nova), another Gramazio Kohler tool, writes the same idea as `# [0..40]`, and extends it to `# [True, False]` and `# ["brick", "stone"]`. Two spellings of one idea, used by the same group, would mean a joint developer and a student learn different comments for the same thing.

## Decision

**A declared range is `# [low..high]`, and the old spelling is prose.** The bracket is the declaration. `# 0..40`, `range:` and `step` are no longer read.

**The type and step follow Strata Nova's rule.** A decimal point anywhere in the value or either bound makes the Knob a float, stepping by the most decimals written there (`0.25` → 0.01) and writing every value back with that many. Otherwise it is an int and steps by 1. A decimal point in the range replaces a fractional step as the explicit way to ask an int to become fractional.

**A range comment that cannot be used is a warning on its line.** If the range is backwards, the value is outside it, the bracket is malformed, or there is no number on the line, the warning goes out with every Run's diagnostics. The slider still falls back to a derived range, as before. Only comments that start with `[` and contain `..` are checked, so a commented-out list stays quiet.

## Why the bracket

It reads as a Python list, so one shape covers every kind of control. A `bool` Toggle and a `str` selection, which `CONTROLS` does not have yet, can take Strata Nova's `# [True, False]` and `# ["a", "b"]` as they are. Under `# 0..40` they would each have needed a grammar of their own.

## Consequences

- **There is no step.** `# [0..90]` cannot say "in fives". Strata Nova has done without one, and the decimals rule covers the case that matters: fractions or not.
- **Existing modules lose their declared ranges silently.** `# 0..40` is prose now, so it gives no warning. The starters and examples in this repository have been converted.
- **What is still ours:** a value with no comment still gets a derived range when the cursor is on it (ADR-0013). Strata Nova gives no control without a comment. Their controls are for a student to find, and ours are for a developer to reach for.
