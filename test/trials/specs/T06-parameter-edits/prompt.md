A few parameter changes in {{root}}, please:

1. Make `noise1` drift: its Z translate should follow time, moving half a unit per second.
2. Tie `level1`'s opacity to the `Fade` parameter on {{root}}, so changing either one changes the other.
3. Put `level1`'s brightness back to its default.
4. Switch `noise1`'s noise type to the one labelled "Simplex 3D (GPU)".
5. Start `timer1`.
