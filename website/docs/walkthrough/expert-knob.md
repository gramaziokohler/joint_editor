---
template: expert.html
title: Turn a number into a slider
mode: expert
image: images/expert-knob.png
alt: "The editor in Expert: the At cursor card shows a slider for play, at 4."
caption: The Knob is at the bottom left while the cursor is on line 92.
status: ["Lesson 3 of 5: Turn a number into a slider", "my_joint.py, line 92"]
---

``` { .python linenums="89" hl_lines="4" }
    @property
    def butt_plane(self):
        """1. Butt plane: cross_beam's reference side…"""
        play = 4.0  # [0..20]
```

<section class="peek" markdown>

# Turn a number into a slider

Add this line, and subtract `play` in the last one. Then put the cursor back here. A Knob for `play` appears in the viewport. Drag it, and the number in your file changes as the beams move.

The comment sets the slider's range.

**This is a new line.** Going back to No-code will ask whether to keep your code or drop it.
{ .note .warn }

[See this joint in No-code](no-code-lap.md){ .btn .primary }

</section>

``` { .python linenums="93" }
        face = self.cross_beam.ref_sides[self.cross_beam_ref_side_index]
        return plane_from_ref_side_angle_offset(
            face, math.pi, self.mill_depth - play)
```
