# Paging through PNG sections

On macOS, 15 quick presses of `Page Down` moved from section 25 to 10. The median wait from posting the last key to finishing the first up-to-date paint of section 10 fell from 1,362 ms to 232 ms. This includes time in the input queue. The field after that paint matched a direct jump to section 10 byte for byte. Each run recorded all 15 section changes.

Each of five pairs used a fresh window for each version, with the original first. The original took 1,343 to 1,682 ms and the change took 214 to 269 ms. A single press took 219 ms and 226 ms at the median, with overlapping ranges of 214 to 312 ms and 210 to 324 ms. These runs do not establish whether a single press got slower.

The 40 numbered RGB PNGs were 8,000 by 8,000 pixels each. The field was 1,920 by 994 pixels and the local store was off. The sender requested 33 ms between keys. The paired runs averaged 37 to 38.4 ms between presses. The comparison covers these synthetic images and this machine. It does not measure Windows or predict the wait for other image sizes.

The pilot took 271, 740 and 1,238 ms with 3, 8 and 15 presses. The window read 2, 5 and 11 PNGs on the main thread. Starting a background read on every step brought the main thread count to zero in attempt 4, but it took 390 ms to finish. The time to the final paint determined which change to keep.

## Reversing direction

In a separate check, one press of `Page Up` after the burst brought back section 11. The median wait rose from 54 to 182 ms. The original had already loaded that section. The change read it on the main thread on four of five returns. All ten images matched. These [return times](return.tsv) came from five runs per version in one window each, starting with the original. The return key followed the completed draw and a minimum of one second from the last keypress.

## What changed

The menu needs the file type after each step. Reading the pixels can wait until a draw, a blend, an image bounds check or another request for the image. The next read ahead starts after the current section takes its image. Otherwise a single step can replace a ready image and read it again. Switching back to a skipped section for the first time can require a read.

[All runs](measurements.tsv) include the pilot, individual attempts, controls, five alternating pairs and the two recordings. Times are in milliseconds. The paired comparison uses only the ten rows starting with `pair-`. The original revision was `e8562348`. The change is `a3`. The recording is a separate example. It samples the screen about three times a second. The times come from the key and paint events.

[Decisions](decision.tsv) record each attempt. The goal was a median under 300 ms after at least five attempts, with a cap of 15 and a stop after four consecutive rejected changes. The third attempt met the goal and the run stopped after the fifth. The initial baseline uses the last five pilot runs. Each attempt used five bursts in the same window. The five pairs checked whether the improvement held across fresh launches.

## Regression check

Run the PNG paging tests from the repository root.

```sh
uv run --frozen --no-default-groups --extra test python -m pytest tests/test_png_paging.py
```

On the original, two of the five cases failed. The window read 15 PNGs instead of one, and blending read a skipped image. All five cases passed in 20 consecutive runs with the change.

The queued case sends all 15 key presses before the event loop draws. It checks the read limit in `tests/png_paging.json`, verifies the selected image and switches back to the previous section. The next image may be read in advance. No skipped image should be decoded by the end of that draw. The native runs also allow intermediate paints when the key sequence lasts longer than the draw timer. Those runs can read more images than the queued test.

## Preparing the previous PNG after a pause

The first change made forward paging faster but left a skipped section unread. If that section is still the previous section 75 ms after the draw, PyReconstruct now reads its PNG on a background thread. It keeps the forward read. A change on disk invalidates a prepared image.

I compared this with the first change (`3a73ae30`) in five more pairs, alternating which version ran first. Each run started in a fresh window. The median wait after pressing `Page Up` fell from 192 to 56 ms. Each version started seven image reads from the first press of `Page Down` through the return paint. One read moved from the main thread into the pause. The previous image finished decoding 198 to 237 ms after the paint of section 10. The sender waited at least a second after the last press of `Page Down` before posting `Page Up`.

When I sent `Page Up` as the next key in the burst, the median was 174 ms before and 171 ms after. A single step took 182 and 185 ms. The forward burst took 272 and 281 ms. The ranges overlap in all three comparisons. These runs do not rule out a small slowdown. Continuing forward can waste one background read and hold an extra decoded image. An 8,000 by 8,000 image at four bytes per pixel takes about 244 MiB.

[Return trials](return-runs.tsv) list the initial measurements and all five pairs. [Decisions](return-decisions.tsv) cover the three additional attempts. The goal was a median under 80 ms after the pause and under 300 ms forward, after at least three attempts. I kept attempt 6 and stopped after attempt 8.

The same PNG test command now checks both directions after a pause. The original limit applies through the first draw. The new limit allows zero main thread reads of a prepared neighbor. The two new direction cases failed on the first change. All ten PNG cases passed in 20 consecutive runs with attempt 6. The tests also cover replacement of the file, cancellation of a pending read and closing the window.
