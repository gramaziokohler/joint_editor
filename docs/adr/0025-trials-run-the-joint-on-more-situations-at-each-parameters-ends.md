# Trials run the joint on more situations, at each parameter's ends

The Fixtures under the view (ADR-0019) answer one question at every keystroke: does the joint, as it is now, run on the everyday situations? Two failures get past that. A joint that runs at 90° and 60° can still fail at 30°, on a sloped beam at an angle, or on a beam rolled about its axis - the tenon_mortise and pegged_tenon templates did, and nobody saw it until they made a Fixture by hand. And a joint that runs with its parameters where they are can fail when one of them goes to the end of its range, the first thing whoever uses the joint will do.

## Decision

**Trials run on request**, from a button beside the Fixtures. They are a grid: one row per Fixture, one column per parameter value. Each cell is one Run, and says whether it ran.

- **The rows are every Fixture, then the presets.** The module's own and the stock ones first, as the strip has them, then a wider set that only trials use: angles out to 30° and 150°, slopes either way, a slope together with an angle, a beam rolled about its own axis, sections of other proportions. The strip keeps its five; twenty more at every keystroke would cost the live loop and crowd the view.
- **The presets are a table, not JSON.** Each is a line - an angle, a slope, a roll, sections - applied to the topology's first, square Stock Fixture with the turn the Fixture form uses. One that comes out as a situation already in the list is left out: on an X, 75° and 105° are one crossing. A topology with no Stock Fixture has no presets.
- **The columns move one parameter at a time.** The first is the joint as it is; then each parameter at its low and at its high, the others where they are. Every combination would be a column count nobody can read and a Run count nobody waits for. The low and high are the parameter's minimum and maximum where the timeline gives it a range, or else half and one and a half times its value; a yes/no one is tried the other way, a zero with no range at the Fixture's largest beam section, the joint's scale. On a timeline the parameters are the exposed ones written as a number; on hand-written code, the constructor parameters the last Run reported.
- **Green means that it ran**, exactly as on the strip: the joint raised nothing and every feature could be cut. Whether it is a good joint there is still judged by eye (ADR-0007), which is why **a cell can be drawn**: clicking it draws the joint on that Fixture with that value, until a Fixture of the strip is picked or *Back* is pressed. The code can be edited while it is drawn, so a failure is mended where it shows.
- **They run in a Worker of their own**, one Run at a time, and give up when the code changes: what is in the grid then is marked as being of other code. Neither the live loop's Worker nor the strip's waits for them.

## Consequences

- A third Worker process, started the first time trials run.
- A trial that is drawn is the one input of a Run that is not in a file: the Panel names it (`trial · preset · 30° · mill_depth 40`), and nothing of it is saved. A preset worth keeping is duplicated by hand, as a stock Fixture is.
- Trials say where to look, not that a joint is right; they are not a test suite and write no report.
