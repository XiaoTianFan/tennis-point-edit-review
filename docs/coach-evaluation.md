# Coaching evidence and reproducibility

The [design review](coach-research.md) explains when each measurement is useful.
Here we ask five narrower questions.

1. Given a pretracked ball, where could a reviewer look for a bounce or hit?
2. If a reviewer can supply a camera, ball centres and approximate endpoints,
   how much of a flight can a single view recover?
3. Do the player statistics and the displayed evidence agree after an edit?
4. How close are suggestions from court paint to independent markings?
5. Which direct observations survive a more precise or independent check?

Each experiment has a different unit. An event, a point, a camera view of a
flight and a simulated trial must not be added up as independent rallies.
None of these tests estimates the overall accuracy of a particular model
watching an entire amateur match. Keep private video and per-player reports
outside this repository.

## Finding moments to review

We compared the existing optional vision pipeline's bounce hints with the new
[turn detector](../skills/tennis-point-edit-review/scripts/coach_turns.py).
The [external benchmark](https://github.com/David-dsv/tennis-bounce-hit-benchmark/tree/ee2ee008cdda0e65fd3ce3dd4c511538d8dc45ce)
and [paper](https://arxiv.org/abs/2610.38042) by Soeiro-Vuong and Rochet
provide 345 annotations across eight recordings. Inputs here were their
Kalman ball centres at valid observed frames. No video, sound, poses or
labels entered either detector. The separate scorer receives the labels.

We used the four development recordings for iteration and froze both
predictors before scoring the four test recordings. The primary metric is
pooled rally bounce F1. The benchmark matches hits and bounces jointly,
greedily, within ±round(0.15 × fps) frames. The serve, toss, far, dead,
offscreen and replay exclusions apply after matching. The hit result and
tighter timing checks are secondary analyses of the same predictions.

| Split and event | Method | Correct | Extra | Missed | Precision | Recall | F1 |
|---|---|---:|---:|---:|---:|---:|---:|
| Dev bounce | Previous | 40 | 23 | 17 | .635 | .702 | .667 |
| Dev bounce | Turn hints | 44 | 8 | 13 | .846 | .772 | .807 |
| Test bounce | Previous | 30 | 36 | 41 | .455 | .423 | .438 |
| Test bounce | Turn hints | 40 | 6 | 31 | .870 | .563 | .684 |
| Test hit | Turn hints | 29 | 15 | 40 | .659 | .420 | .513 |

The previous helper offers no hit predictions. Test bounce F1 was
.372 → .595 on professional clay, .326 → .556 on elevated amateur clay,
.593 → .833 on professional grass, and .583 → .900 on near-only amateur
grass. The official 10,000 whole-recording bootstrap intervals were
[.349, .588] and [.575, .864] for bounces, [.414, .619] for new hit hints.
Four recordings give limited information about behaviour on another court.

| Matching tolerance for the frozen hints | Bounce F1 | Hit F1 |
|---|---:|---:|
| Exact frame | .390 | .155 |
| One frame | .581 | .379 |
| Three frames | .650 | .474 |
| Benchmark window | .684 | .513 |

**Consequence.** These hints save search time only if the reviewer still
checks omissions. At exact frame precision there were just 9 correctly
timed hits among 69 targets. No hint changes a shot, launches a speed fit,
makes a line call or confirms the score.

To reproduce from the repository root, use a checkout of the pinned
benchmark as `STUDY` and a new output folder. The license for its annotations
is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The source
videos are outside its licence. Respect the authors' test protocol.

```sh
python tools/coach_event_study.py "$STUDY" outputs/turns --split dev
for method in previous turns
do
  python "$STUDY/eval/eval_multiclip.py" --manifest "outputs/turns/$method.json" \
    --split dev --exclude-tags serve,toss,far,dead,offscreen,replay --json
done
```

For a frozen release use the test split in both commands and a fresh
directory. The release hashes of the detector and previous pipeline start
with `9c10c7dca3c` and `6f1538076e50`. The writer records full hashes.

## Single-view reconstruction

The reference implementation for the comparison is the initial v28 solver
in [the frozen test module](../tools/baselines/early_arc.py). The challenger adds a drag-coupled vertical model and
gentle lateral curvature, locates the net crossing on the bent path, and
rejects very short or reversed flights. Both use the same camera controls,
ground contact, observed feet and timed ball centres. This compares the
whole change. It cannot isolate the effect of one coefficient.

### A separate simulator

The [numerical generator](../tools/coach_benchmark.py) integrates a
three-dimensional velocity-dependent drag and lift proxy until the first
downward crossing of ball radius. It root-finds the net crossing. The
inverse model does not see the draw of physical coefficients. At 1920×1080
we vary the two directions, camera heights of 1.5–3 or 4–8 m, rates of 24,
30 or 60 fps, and Gaussian landmark and detection noise with standard
deviation 0.5, 1.5 or 3 pixels. Each contact and landing time can shift by
half a frame independently. The simulated feet are offset up to 1 m across
and 0.75 m in depth. Only available controls enter calibration.

- **Clean** includes all the above errors. The camera stays fixed.
- **Drift** adds an unreported pan up to 12 pixels per axis. This violates
  the camera assumption on purpose.
- **Spin** strengthens lateral and vertical curve and removes part of the
  centre of the track. It does not simulate a reported RPM value.
- **Serve** generates faster trajectories from 2.25–3.1 m to the diagonal
  service box. Mean flight speed differs from speed off the strings.

An initial audit used seeds 36000–107999 per condition, without serves.
The original solver returned 26,646 of 72,000 clean trials. Median and 90th
percentile absolute net errors were 4.43 and 14.45 cm. Just 56.3% of known
net margins and 43.7% of heights fell in its perturbation ranges. Repeating
the drift run to evaluate the actual shifted landing pixel left other
measures unchanged. The [study tool](../tools/coach_study.py) checks that
invariant. We then developed on 3,600 other seeds, 360–3959.

The paired trial used fresh seeds 144000–161999, 500 for each of 36 balanced
strata, per condition and solver. We chose the following rule before
examining the results. For clean data require at least the previous yield
and a reduction of at least 10% in both median and P90 absolute error for
both net clearance and contact height. Require that reduction across all
accepted fits and on the subset accepted by both solvers. On matched
stress trials allow no P90 regression exceeding 3 cm for either measure.

**Decision.** The damped model passed. Use it for conditional reconstruction.
Keep the camera check and the option to withhold an estimate. The generator
requires positive clearance. Baseline targets allow landings up to 13 m
from the net and 5 m across from centre, so they include some misses.
Neither method was tested as a net-cord or line-call classifier here.

Absolute errors in **cm**, median / P90, conditional on acceptance. Each
row represents 18,000 inputs. Initial uses straight horizontal travel and
constant vertical acceleration. Challenger allows curvature and damping.

| Condition | Solver | Fits | Net gap | Contact Z | Contact XY | Landing XY |
|---|---|---:|---:|---:|---:|---:|
| Clean | Initial | 6,666 | 4.46 / 14.94 | 8.66 / 24.50 | 43.89 / 97.91 | 4.92 / 24.03 |
| Clean | Challenger | 11,495 | 2.23 / 7.83 | 4.82 / 14.72 | 32.38 / 71.23 | 4.48 / 23.44 |
| Drift | Initial | 6,459 | 5.52 / 16.04 | 8.60 / 24.37 | 43.05 / 97.76 | 25.24 / 117.56 |
| Drift | Challenger | 11,039 | 3.54 / 11.14 | 5.11 / 16.01 | 35.14 / 75.74 | 27.20 / 135.57 |
| Spin | Initial | 5,146 | 6.25 / 21.24 | 8.82 / 24.63 | 43.29 / 99.29 | 5.18 / 24.66 |
| Spin | Challenger | 11,491 | 2.40 / 8.43 | 5.08 / 15.86 | 32.05 / 72.81 | 4.48 / 24.10 |
| Serve | Initial | 9,392 | 3.26 / 10.91 | 5.69 / 17.32 | 36.70 / 81.49 | 5.68 / 23.36 |
| Serve | Challenger | 10,048 | 2.75 / 9.14 | 5.13 / 16.19 | 34.54 / 72.14 | 5.59 / 23.70 |

The fit populations differ. On **identical inputs accepted by both**,
the changes in median / P90 absolute errors are as follows. The last column
reports the mean change in absolute error, new minus initial, for the gap
and for contact height respectively. All values are in cm.

| Condition | Shared | Net gap | Contact Z | Mean change |
|---|---:|---|---|---:|
| Clean | 6,560 | 4.47 / 14.93 → 2.75 / 8.85 | 8.68 / 24.52 → 4.92 / 15.45 | −2.50 / −4.35 |
| Drift | 6,308 | 5.53 / 16.02 → 3.70 / 10.91 | 8.67 / 24.39 → 5.15 / 16.08 | −2.26 / −4.03 |
| Spin | 5,047 | 6.29 / 21.41 → 2.99 / 10.01 | 8.86 / 24.77 → 5.34 / 16.36 | −4.61 / −4.14 |
| Serve | 8,511 | 3.23 / 11.12 → 2.87 / 9.41 | 5.64 / 17.07 → 5.16 / 16.67 | −0.63 / −0.35 |

- On shared clean shots, crossing time improved from 14.50 / 39.30 to
  7.80 / 21.35 ms. Mean flight speed error changed from 1.78 / 4.19 to
  1.39 / 3.46 km/h. On shared serves it was 3.23 / 8.00 → 3.01 / 7.49
  km/h. These speeds describe the entire pre-bounce flight.
- On clean trials, the challenger withheld 4,172 unstable fits, 1,524
  cropped inputs, 775 residual failures and 33 vertical calibrations.
  One forward trial exhausted the attempts to generate a flight.
  It accepted 88% at 0.5 px noise but only 31.5% at 3 px. At those noise
  levels the conditional net P90 was 4.9 and 13.0 cm respectively.
- The ground map is identical. For 10,865 paired flights accepted with
  and without drift by the challenger, unreported camera motion increased
  landing error in **10,208** cases, by a median of 20.9 cm across all pairs.
  A good-looking arc does not establish a stable ground map.
- Just 79.7% of clean true clearances and 79.2% of heights fell inside
  the new sensitivity ranges. Under drift the net figure fell to 62.6%.
  All results here depend on the assumed physics and the inputs supplied
  to the solver. Transfer and real recordings are separate checks.

### Reproduce the paired comparison

Install the [coaching dependencies](../skills/tennis-point-edit-review/references/coach-record.md).
The following uses a copy of the test module, leaving the installed
skill unchanged. Both launchers must use the same version of the generator.
Keep `outputs` local. Use fresh output names for a new trial.

```sh
mkdir -p outputs/trial
export OPENBLAS_NUM_THREADS=1
cp tools/baselines/early_arc.py outputs/trial/prior.py
sed 's/from coach_geometry import/from prior import/' tools/coach_benchmark.py >outputs/trial/numeric.py
python outputs/trial/numeric.py outputs/trial/a.jsonl \
  --conditions clean drift spin serve --count 18000 --start 144000
python tools/coach_benchmark.py outputs/trial/b.jsonl \
  --conditions clean drift spin serve --count 18000 --start 144000
python tools/coach_study.py outputs/trial/b.jsonl --prior outputs/trial/a.jsonl \
  --count 18000 --start 144000 >outputs/trial/summary.json
```

### Transfer to another simulation

N-il's [Tennis 3D Synthetic V2](https://huggingface.co/datasets/N-il/tennis-3d-synthetic-v2/tree/8e95ea9d4aba26e25b13c9c5e103499e60df5ca7)
is a separate [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
MuJoCo dataset. We used the validation split for orientation and froze the
protocol before testing the first complete shard of each other split. Each
contains 250 simulated points. We kept all consecutive hit → net crossing →
bounce triples in both views, including misses. Each trial below is a view
of a flight. Several can come from the same point.

We keep the provided detections, masks and errors, jitter controls by 1 px,
and perturb feet and ground-touch pixels by 1.5 px. Feet also have simulated
offsets in court coordinates. The input uses true event times with a
0.4-frame perturbation allowance. The fixed experiment uses privileged
camera and trajectory information to transfer detections to the midpoint
camera while preserving pixel error. The motion experiment deliberately
leaves the same detections in moving views. Both skip the detector and
event-finding tasks. The motion case illustrates the risk of ignoring a pan.

The table gives absolute error in **centimetres**, median / P90 among
accepted fits. Contact XY is Euclidean error on the horizontal plane.
Coverage includes failed inputs, including cropped endpoints.

| Split | Camera | Solver | Fits / trials | Net | Contact Z | Contact XY | Landing XY |
|---|---|---|---:|---:|---:|---:|---:|
| Test | Fixed | Initial | 981 / 3,248 | 11.0 / 32.7 | 18.8 / 50.2 | 51.6 / 124.8 | 5.0 / 15.4 |
| Test | Fixed | Challenger | 1,230 / 3,248 | 8.1 / 23.0 | 13.7 / 39.8 | 43.9 / 109.1 | 4.9 / 15.6 |
| Test | Moving | Initial | 909 / 3,248 | 11.5 / 33.2 | 18.5 / 51.2 | 57.1 / 134.3 | 18.9 / 50.4 |
| Test | Moving | Challenger | 1,173 / 3,248 | 11.2 / 32.0 | 13.8 / 43.7 | 51.0 / 119.0 | 20.5 / 64.1 |
| Challenge | Fixed | Initial | 985 / 4,484 | 10.5 / 29.2 | 18.0 / 52.4 | 51.2 / 123.8 | 4.9 / 16.5 |
| Challenge | Fixed | Challenger | 1,185 / 4,484 | 7.8 / 22.6 | 13.8 / 41.6 | 45.2 / 110.0 | 4.9 / 17.4 |
| Challenge | Moving | Initial | 930 / 4,484 | 10.6 / 31.8 | 18.1 / 55.3 | 58.0 / 132.8 | 17.1 / 44.0 |
| Challenge | Moving | Challenger | 1,142 / 4,484 | 9.9 / 29.2 | 14.6 / 47.8 | 51.5 / 118.1 | 19.1 / 54.0 |

- Fixed test flights with both fits (879 views in 204 points) improved
  from 11.49 to 8.25 cm median absolute net error. Resampling whole points
  2,000 times gave a 95% percentile interval of −4.02 to −2.23 cm for the
  difference in medians. On fixed challenge, 884 views in 176 points,
  the corresponding change was 10.93 to 8.33 cm [−3.39, −1.67].
- Under motion, that interval included zero for the test split. The
  challenger also accepted flights with poor landing geometry. Mapping
  uses the same ground transformation in both versions. Different fit
  subsets change the reported landing errors. Split or discard a moving
  view before using a fixed camera.
- On fixed test the challenger produced estimates on 218 of 250 points.
  Failures comprised 922 endpoints, 510 unstable solutions, 336 with
  insufficient coverage, 107 span, 86 camera, 48 observations and
  9 residual checks. Conditional absolute crossing time error was
  9.1 / 27.1 ms and mean flight speed error 1.76 / 4.92 km/h.
- Only 678/1,230 net margins and 789/1,230 contact heights fell inside
  perturbation ranges. These ranges describe sensitivity to selected
  inputs. They are unsuitable as statistical confidence intervals. Never
  call a ball in from this reconstruction.

For the external comparison, set `SHARD` to one local NPZ file with its
same-stem JSON checksum. Use the extracted prior module from above. This example
runs one split.

```sh
sed 's/from coach_geometry import/from prior import/' tools/coach_external.py >outputs/trial/transfer.py
PYTHONPATH=tools python outputs/trial/transfer.py "$SHARD" outputs/trial/external-a.jsonl
python tools/coach_external.py "$SHARD" outputs/trial/external-b.jsonl
python tools/coach_study.py outputs/trial/external-b.jsonl \
  --prior outputs/trial/external-a.jsonl --external
```

### Three cameras as a consistency check

Motoki0705, [Tennis-Lab Multiview Sample](https://huggingface.co/datasets/Motoki098/tennis-lab-multiview-sample/tree/35fb8b5a8819f405ce722d73d9448f4c34327986),
2026, [CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/).
We used the three 1080p fixed views for noncommercial research. No video,
images or adaptations are distributed here.

The silent 16.85 s recording has three slow incoming balls that can be
followed from contact to bounce. After direct video review we located
the court, feet, landing and timed ball centres in one view. We allowed
one frame at 59.94 fps and two pixels of observation error. The initial
fit withheld all three for instability. The challenger returned all three.
We checked those results against two other views, calibrated separately
with radial distortion. We triangulated simultaneous observations, then
fit a local quadratic in depth within 4 m of the net, requiring under 4 px
reprojection error and support on both sides. The net model and ball
radius were shared. The same observer checked all three videos and the
event windows.

| Flight | Matched stereo samples | Single-view gap | Two-view gap | Difference |
|---|---:|---:|---:|---:|
| First | 41 | 2.140 m | 2.107 m | +3.3 cm |
| Second | 29 | 1.804 m | 1.714 m | +9.0 cm |
| Third | 38 | 1.932 m | 1.868 m | +6.4 cm |

Precision here is for comparing computations. A player should see a rough
height. One unused camera had a P90 reprojection discrepancy of 35.8 px
on the second flight despite apparent agreement at the net. Shifting
relative sync by up to two frames changed one reference gap by about 9 cm.
Jittering the marked controls by 1.5 px in 320 trials produced central
90% spans of roughly 4 cm. These are three selected, high-clearance
flights without surveyed truth. This exercise cannot validate low
passes, spin, serves, edge calls or entire 3D paths.

## After the bounce

A short ball can rise high in the image while its distance from the camera
is changing. The receiver might strike before it ever peaks. Separate
those questions from the flight to first bounce.

### Design and check

We used N-il's [Tennis 3D Synthetic V2](https://huggingface.co/datasets/N-il/tennis-3d-synthetic-v2/tree/8e95ea9d4aba26e25b13c9c5e103499e60df5ca7)
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We took
every adjacent bounce → hit in both views, including those missing usable
samples. The simulator gives us the event links. It provides the geometry to
generate inputs, transform detections to a fixed camera and score outcomes.
It supplies no true height to the solver. Check the direction of the
vertical velocity just before the next hit. For a descending ball, compare
the reported peak to the highest dense simulation sample in that interval.

The midpoint camera, detection noise and mask are handled as in the
pre-bounce study. The test adds 1 px control noise and 1.5 px mark noise,
a lateral foot offset of ±0.85 m and Gaussian depth error of 0.7 m SD.
We allow 2 px observation error and 0.4 frame at each end. Both actual
endpoints and their fixed projections must be in frame. The fitted
segment needs at least seven centres spanning the first and last
quarters, excluding both timing brackets. The next strike pixel is
withheld. The model must predict other withheld samples too.

The first validation run got 254 real peaks in 3,188 views but missed our
error target at the 90th percentile (20.8 cm). Substituting the true
depth of the next strike in the matched comparisons cut this to around
8 cm. We therefore limit projected peak sensitivity to 16 cm per metre
of reach, using slope along the contact ray scaled by progress from the
bounce. We also require agreement on the phase after perturbing court
height, bounce mark, stance depth and both times. The peak has to be
inside the observed interval with at least 12 mm of subsequent decline.
The alternative is a sustained rise faster than 0.8 m/s at contact.
Otherwise we report neither. These are workflow gates, not rules of tennis.

Before testing, the target was at least 50 true peaks in the fixed test,
at least 95% of peak calls correct, height error at the 90th percentile
no greater than 20 cm and at least 90% of rise calls correct. We froze
the final method on validation shard 000000. For this separate
question we used unseen shard 000001 in each held-out split.

| Data and variant | True peaks / calls | Height error median / p90, cm | Time error median / p90, ms | True rises / calls |
|---|---:|---:|---:|---:|
| Test, fixed | 94 / 94 | 6.6 / 15.8 | 12 / 35 | 155 / 161 |
| Test, uncorrected camera | 101 / 101 | 6.7 / 16.9 | 17 / 38 | 141 / 146 |
| Test, clock jitter | 102 / 102 | 7.2 / 17.8 | 15 / 39 | 154 / 162 |
| Test, stance shifted back | 98 / 98 | 7.6 / 17.4 | 16 / 40 | 137 / 147 |
| Test, up to eight samples | 94 / 94 | 6.5 / 16.0 | 16 / 38 | 155 / 161 |
| Challenge, fixed | 111 / 111 | 4.1 / 13.7 | 12 / 33 | 134 / 141 |
| Challenge, uncorrected camera | 112 / 112 | 4.4 / 13.5 | 12 / 36 | 126 / 135 |
| Challenge, clock jitter | 110 / 110 | 3.8 / 14.9 | 12 / 33 | 125 / 135 |
| Challenge, stance shifted back | 104 / 104 | 5.6 / 15.2 | 13 / 40 | 116 / 121 |
| Challenge, up to eight samples | 110 / 110 | 4.0 / 13.7 | 13 / 31 | 141 / 146 |

Each stress condition changes one input. Use the supplied moving camera,
jitter both endpoint times independently by up to 0.4 frame, shift the
foot another 0.45 m away from the net, or keep up to eight evenly indexed
surviving samples. These variants share events. Their accepted subsets vary.

**Coverage matters.** Fixed test issued a phase for 255/2,974 views
(232/1,487 distinct events). Heights cover just 94/1,274 true peak views
including 93/639 far and 1/635 near. In the challenge split the corresponding
figures are 252/4,598 views, 235/2,299 events and 111/1,926 peaks, with
91/938 far and 20/988 near. In fixed test, 898 views lacked time coverage,
551 lacked a visible endpoint and 386 lacked sufficient observations.
Of the remainder, 63 failed calibration, 116 time distribution, 6 residuals,
275 depth, 233 stability and 191 the phase decision. Height errors apply
only to detected true peaks. The 94 and 111 values come from 59 and 60
points. Resampling whole points 2,000 times, the central 95% of p90 errors
span 12.8–18.6 and 10.5–17.6 cm, respectively. The per-shot sensitivity
range contains the simulated peak in just 59/94 and 83/111 cases. Do not
quote that range as a confidence interval. These numbers cannot validate
a match filmed on a phone.

A simpler alternative takes the highest visible pixel when both earlier
and later samples extend 50 ms beyond it. It called 155 peaks in fixed
test, of which 131 really peaked, with 130 ms median timing error among
those. In the challenge split those figures are 262/299 and 83 ms. The
two methods have different coverage. On the separate multiview recording
above, the first two post-bounce segments failed the reach check. For the
first feed, triangulation in two unused views placed the peak about four
frames later than the highest screen pixel in the primary view. The
third reply lacked a reliable grounded foot. We left the heights blank.

To repeat, supply each NPZ with its original JSON sidecar. Run once per
shard, using separate new files. No network access is needed for the run.

```sh
OPENBLAS_NUM_THREADS=1 python tools/coach_rebound_study.py "$SHARD" outputs/rebounds.jsonl
```

| Input | File SHA-256 |
|---|---|
| test-000001.npz | `85f9abf2413da38986b487b9ccec6e861590e4ccbfabae0caec0af16f05c6545` |
| challenge-000001.npz | `4d5e1b88e1dc1a387e4aff84db0dab6e205bcf2192cc360ef6130ff318479d49` |

## Spin cues

Can an accepted first flight tell a reviewer more than just the speed?
This is a numerical test on [N-il's simulator](https://huggingface.co/datasets/N-il/tennis-3d-synthetic-v2/tree/8e95ea9d4aba26e25b13c9c5e103499e60df5ca7)
(CC BY 4.0). Its serve classes and groundstroke families share one
generator. It has no video of the racquet, audio or player technique.
No real spin labels or detection accuracy follow from this test.

Use the fixed reprojection condition above. Retain the publisher's
hit → net crossing → bounce triples for serves and the explicit ground
classes flat, slice and topspin. Count a trial per camera. No ground
class is imputed for a stroke coded as return, pass, lob, volley or other
tactical role. We set the following rules on val-000000 before reading
results on test-000002 and challenge-000002 (250 points each).

- The comparator uses an initial finite difference of the fitted path in
  km/h. Ground balls below 93 are slice, above 116 flat, otherwise topspin.
  Serves below 155 are kick, above 185 flat, otherwise slice.
- Let `D = 1000 (g−9.81) / vh²` where `vh = expm1(Ld) / (dT)` in m/s.
  Let `B = 1000 |bend|`. For a serve predict kick if D ≥ 3, then slice
  if B ≥ 2.7, otherwise flat. For a ground ball predict slice if D < −1,
  topspin if D ≥ 6, otherwise flat.
- The selective version leaves a gap. For serves call kick at D ≥ 5
  with B ≥ 2, slice at D < 1.5 with B ≥ 4 and flat at D < 1.5 with
  B < 1.5. For groundstrokes call only slice at D < −4 or topspin
  at D ≥ 8. It makes **no flat groundstroke calls**.

| Split and task | Fitted / eligible views | Distinct fitted strikes | Speed correct | Curve correct | Selective correct / issued |
|---|---:|---:|---:|---:|---:|
| Test serves | 176 / 528 | 148 | 132 | 162 | 122 / 125 |
| Challenge serves | 123 / 524 | 108 | 82 | 107 | 69 / 70 |
| Test ground | 744 / 2,172 | 569 | 490 | 677 | 481 / 484 |
| Challenge ground | 876 / 3,478 | 754 | 557 | 816 | 591 / 594 |

The first two methods use all fitted views. On test serves their rates
are 75.0% and 92.0% (respective 95% point bootstrap intervals 68.2–81.7
and 88.0–95.8, resampling fitted points 4,000 times with both views).
On challenge serves they are 66.7% and 87.0%. The selective rule answers
only 195 / 1,052 eligible serve views. On challenge serves it disagrees
on one of just seven strikes where it answers from both cameras.
The numerical derivative itself misses launch speed by 8.6 and 6.6 km/h
at the median on the two serve sets and 18.9 and 16.7 km/h at P90. These
are absolute errors. Even fixed views have uncertain contact depth.
The fit is useful for inspection. These thresholds stay out of the skill.

To reproduce the counts and paired-view check, run once per shard with
its matching JSON sidecar in the same folder.

```sh
OPENBLAS_NUM_THREADS=1 python tools/coach_spin_study.py "$SHARD" --workers 3
```

## Checking the coaching workflow

The [practice generator](../demo/coach_demo.py) creates a labelled,
synthetic return exercise. It cycles ends and opponents. Use this for
software tests and for showing the interface. Its deliberately constructed
effect sizes are unsuitable for judging a player's ability.

- `npm run check:coach` checks evidence restrictions, court geometry,
  source indexing, failed fits, profile collisions, unknowns, server
  perspective, filters and a case where pooling sessions reverses the
  answer. The CLI and browser run the same aggregation module.
- `python tools/coach_browser.py --export` exercises the editor, corrections,
  recording history, small screens, comparisons, portable playback, and
  real video rendering with synthetic source material.
- `python tools/validate.py` checks package and repository tests, links,
  archive contents and workflow rules. Run the legacy editor and adapter
  suites separately as described in the repository README.

For an actual video comparison, freeze native observations **before**
opening timing or pixel tools. Keep source order and audio cues. The
[time matcher](../tools/coach_compare.py) performs one-to-one matching
without reusing a nearby prediction. Report timing tolerances, misses,
extras, ambiguous touches and actions corrected. A reviewer correcting
their own observations cannot supply an independent gold standard.

### Sound at chapter boundaries

A point or camera label can split a continuous recording. Fading each
piece for two frames at either end reduced the audio near a split even
when its timing was correct. In a continuous chaptered review, 197
half-second comparisons included all 50 internal joins. The measured
lag was zero throughout, but similarity to the source fell to 0.896 at
one join. Listening only in the middle of clips would miss the problem.

The native renderer now uses one sound range while the same asset runs
forward without a missing or repeated frame. It retains fades at
discontinuities, on either side of holds and at the outer ends. In three
recordings we compared the decoded first 250 ms after 15, 6 and 90
internal boundaries, including bounded streaming blocks. The best
correlation within ±3 samples was at zero in all 111 checks. Minimum
correlation before encoding was 0.9992. These samples check continuity
in this material. They do not measure an original microphone delay.

Run `python -m unittest tools.test_original_export` for a synthetic
split-versus-unsplit comparison, a check on selection and reordering,
and an end-to-end level check over a chapter and a real trim.

## Can the computer help place the court?

The [line finder](../skills/tennis-point-edit-review/scripts/coach_lines.py)
starts from an approximate perspective map. It searches across nine
projected stripes, checks both directions at each proposed crossing,
and checks for paint extending beyond an expected line ending. For
well-supported layouts it also checks one row against the others. It has
no player, camera or tournament model. The gold ring in the editor means
“inspect this point”. Only the reviewer can add it, undo it or confirm the map.

The primary perturbation was uniform ±10 pixels independently per coordinate
of four annotated singles corners, scaled by the diagonal relative to
1920 × 1080. Measure Euclidean error in the same units at the other
intersections. The “before” value projects the site using only the
perturbed corners. Both errors below use exactly the sites returned.
Coverage includes failures. A smaller median can coexist with dangerous
misses at individual points.

| Trial | Suggestions / sites | Improved | Median before → after | After, 90th percentile | After >10 px |
|---|---:|---:|---:|---:|---:|
| Synthetic, 1,000 seeds | 7,734 / 9,590 | 7,629 | 8.07 → 0.16 | 1.07 | 14 |
| Five fixed broadcast segments, 69 frames | 447 / 618 | 420 | 7.67 → 1.50 | 4.79 | 6 |
| Low sample with strong foreshortening, 34 frames | 31 / 306 | 17 | 8.82 → 2.96 | 19.88 | 14 |
| External broadcast validation, 442 views | 3,907 / 4,420 | 3,486 | 7.14 → 2.31 | 4.75 | 42 |

The first three rows evaluate the raw finder. Synthetic controls use known
intersections. The next two rows compare against pre-existing manual marks
from the video study and the [three-camera sample](#three-cameras-as-a-consistency-check).
Repeated frames of the same view share errors. The raw finder produced no
proposal at 500 deliberately occluded sites. Seven other suggestions lay
outside the synthetic scoring margin. Run
`OPENBLAS_NUM_THREADS=1 python tools/coach_line_study.py` for seeds
10,000–10,999 after development on 0–49. The report includes larger and
common shifts, seeded sites and omissions. Keep those strata separate.

The third row motivated a change before the two external evaluations.
Suppress far-end suggestions when the two far search bands overlap.
The radius is 1.1% of the image diagonal, rounded within 7–40 pixels.

- **External broadcasts.** Take the first validation frame by numeric
  suffix per filename prefix of [TennisCourtDetector](https://github.com/yastrebksv/TennisCourtDetector)
  via the [dataset mirror](https://huggingface.co/datasets/Gholamreza/tennis_court_keypoints_dataset/tree/1a4d5378fa691bbaab5328f84021dfa1f2bacd56).
  Use the 14 ordered keypoints, NumPy generator seeded with 131717 plus
  zero-based image index. Eight starts failed, six were restricted.
  The raw finder returned 3,921 suggestions at unmarked sites, 43 over
  10 pixels. The reference labels are semi-automatic and may share
  errors with paint detection.
- **Indoor court photos.** The [55 photos](https://huggingface.co/datasets/yonggest/tennis-court-26/tree/fdaef3bf592138fd38c72647d547da47aafcf146)
  cover 11 groups. Here only the four outer doubles corners are labelled.
  Use the first four polygon vertices sorted by end then side. The only
  comparison possible is at the **seeded** corners. Six perturbed starts
  fell outside the frame. All other views triggered the far restriction.
  The raw finder returned 122/220 with median 7.43 → 4.16 px. Among the
  48 remaining near corners the median **worsened** from 8.16 to 9.62 px.
  Only 20 improved and 20 exceeded 10 px. There is no reference for the
  175 additional near marks. A manual check found examples where the
  polygon met the outer edge while the proposal met the stripe centre.

After these tests the editor also stopped offering **replacements** in
restricted views. This is a guard prompted by the results. There is no
accuracy claim for unlabelled indoor service intersections. Do a manual
check at both ends, allow for actual stripe widths and revisit the frame
if a pole or a moving player covers a line. All net heights need independent
marks. This test says nothing about line calls or 3D accuracy.

## What survived a second look?

These aggregate checks use an edited professional compilation. No clip,
chart row or player record is included. The source is heavily selected.
The samples overlap, and the second test includes reinspection.

**Timing.** Freeze a direct video and audio pass on three rallies before
measuring source times. The host returned time-sampled pictures with
synchronized sound. A later pass used source presentation timestamps
and targeted local checks. The same reviewer made both passes.
Compare by ordered one-to-one matching within each clip.

| Method | Attempts | Within 100 ms / 26 | Within 250 ms / 26 | Within 500 ms / 26 |
|---|---:|---:|---:|---:|
| Direct, including one uncertain final reach | 26 | 14 | 25 | 26 |
| Direct, omitting that reach | 25 | 13 | 24 | 25 |
| Unclassified sound peaks | 82 | 25 | 25 | 26 |

For the 26 aligned direct times the median absolute difference was 78 ms,
the largest 294 ms. At 100 ms the sound-only list had 57 unmatched peaks.
Both findings matter. A first look can identify useful exchanges, while
timing a serve or a ball at the net can require a much finer clock. A
separate sampling thought experiment rounded the **known** contacts to
the closest 1, 2 or 4 Hz clip-local grid and merged collisions. Just 3,
11 or 19 respectively remained within 100 ms. That uses an oracle and
does not measure what an agent can infer between samples.

**Independent chart comparison.** Freeze all shot calls, flags and possible
score links before inspecting the corresponding rows of Jeff Sackmann’s
[Match Charting Project](https://github.com/JeffSackmann/tennis_MatchChartingProject)
(CC BY-NC-SA 4.0, personal research). Identify a match by event and
players and a point by score, server and set. From 42 candidate passages
there were 19 possible links. Withhold three repeated scores, one
uncertain identification and a partial point. This leaves 14 visible
points in 11 matches. Compare in-play serve plus consecutive broad stroke
families **by position**, with extras counted as disagreements. Include
slices, volleys, lobs and drops within the corresponding side. Distinguish
overheads and trick shots. An initial decoder missed the documented
trick-shot letter and got 131/138. Correcting the decoder with the video
calls unchanged gives the following.

- 12/14 exact counts and 10/14 exact sequences. 132/138 positions agree,
  118/124 excluding serves and 116/118 on equal-length points. Four
  disagreements concerned side, two were additional tentative reaches.
  Unflagged calls agreed on 124/127 positions, flagged calls on 8/11.
- With two implicit love-all starts and the oldest uncertain match
  excluded, 108/114 agree. Resampling 11 matches with replacement
  50,000 times (seed 20261213) gives a 2.5–97.5% range of 91–100% for
  pooled position agreement. The small selected set and human coding
  limit generalization. A single disagreement can alter a point's lesson.
- Three supported and seven provisional winner calls agreed. Four
  remained open. This sample cannot establish winner accuracy in ordinary
  matches. A chart label alone never fills in a missing observation.

Reinspect uncertain touches, apparent changes of hitting arm, high
forehands and scoreboard updates against the video. Keep corrected
records separate from the scored snapshot. Neither this comparison nor
the timing exercise ranks models or validates spin, landing or speed.

### Transfer to a club setting

We also tried one independently sourced, floodlit amateur doubles game
from [tennis-video-26](https://huggingface.co/datasets/yonggest/tennis-video-26).
We chose the smallest game by file size before inspecting it. The input
was 87.79 seconds of 1080p HEVC at 60000/1001 with original sound. It had
activity on adjacent courts, nearby calls, occluded players and a chase
outside the frame. We retain no footage or player names in this repository.

First watch with audio, then rewatch dense intervals with audio. Freeze
the calls before checking local timing. Three exchanges had 13, 3 and 13
candidate contacts. Keep the offscreen contact as a candidate and break
the chain. Of the other 28, 15 were within 100 ms of the second review,
25 within 250 ms and 27 within 500 ms. Median absolute difference was
97 ms and the largest difference 541 ms. The corresponding rally cut
shared the same audio and is not an independent label. These are
repeatability numbers for one reviewer. A late high drive cleared the
net on closer inspection. A lob first credited to the deeper opponent
came from the player closer to the net.

The scoring sides stay separate from the four hitters. The 28 reviewed
contacts split 8, 7, 8 and 5. The serving partner hit the third ball twice,
the server once after a lob. Nine marked first bounces yielded seven
usable landings. Keep the score, serve attempt numbers, spin and flight
heights open. Small camera movement required a separate mapping window.
The proxy-backed editor, offline player at desktop and phone widths and
a 395-frame export all ran on the 59.94 fps clock. The export had the
same audio and video duration. Synthetic checks in
[the contract tests](../tools/test_coach_doubles.py) and
[the browser exercise](../tools/coach_browser.py) cover changes of
hitter, a partner's interception, service versus rally width, missing
positions, saved history, and individual versus team denominators.

## Moving views

`python tools/coach_pan_study.py --out outputs/pan.json` tests the draft
transfer on synthetic 960 × 540 pairs. A known warp changes scale,
rotation, translation in the image and perspective. Exposure, noise and
JPEG compression perturb the target. Count every in-bounds control,
including controls behind a new occluder. Errors are distances to the
warped reference control in pixels for returned suggestions.

| Pair | Drafts | Controls returned | Median | P95 | Worst |
|---|---:|---:|---:|---:|---:|
| Same scene | 240/240 | 3,095/3,095 | 0.042 | 0.128 | 0.504 |
| Large occlusion | 62/80 | 799/1,028 | 0.103 | 0.708 | 3.494 |
| Different scene | 0/80 | — | — | — | — |
| Same court texture, replaced surroundings | 3/80 | — | — | — | — |

These idealized warps have no 3D parallax. The last two rows test the
risk of accepting a different shot. Similar courts can still produce
plausible drafts. The occlusion test also shows that a high-quality warp
can put a mark on an invisible corner. Only the reviewer can accept the
visible points in a continuous camera view. Without that confirmation,
the derived position stays empty. A moving view has no estimated heights.

For a production check, develop on one large pan, then use three separate
1920 × 1080 broadcast intervals. Carry the reviewed opening map to the
first, middle and final contact in each. One opening contact was already
on the reference frame. The other eight produced drafts. On 61 previously
marked intersections where the local stripe finder returned a location,
the disagreement was 2.45 px median, 4.80 px P95 and 5.14 px maximum.
The search uses the draft as a guide and some intersections are hidden.
This measures local agreement on visible paint. It cannot establish
world-coordinate accuracy, cut recognition or the validity of the
camera model. The three production checks include subtle shifts and
do not span the motion of a handheld recording.

### Fixed score panels during a camera move

Some match graphics stay fixed as the scene moves. A second mask,
selected **before** feature matching, searches 3–80.5% of image height.
The default searches 12–90%. The percentages describe the region for
feature centres. The court controls can still lie outside that region.

A development run with a bottom score panel, a logo and two thirds of
the middle of the picture obstructed produced a 13.24 px corner error
despite a 0.70 px held-out P75. Support was concentrated to one side.
To catch that failure the current code also refits the transform after
removing each occupied block of a 6 × 4 grid from the training inliers,
one block at a time. It withholds the entire suggestion if any in-bounds
control shifts by over twice the original residual tolerance. No
held-out matches are added. This caught the development failure.

Reproduce the subsequent independent synthetic draw with
`python tools/coach_pan_study.py --compare --start 710000 --n 60`.
Panel, target disturbance and case seed are paired. Numbers are pixel
distances from known projected controls on a 960 × 540 image.

| Score panel | Exclude lower graphics | Plain pan drafts | Occluded drafts | Occluded controls | Occluded P95 | Worst |
|---|---|---:|---:|---:|---:|---:|
| Absent | No | 180/180 | 48/60 | 617/772 | 0.561 | 2.044 |
| Absent | Yes | 180/180 | 60/60 | 772/772 | 0.537 | 2.235 |
| Present | No | 180/180 | 17/60 | 217/772 | 0.710 | 1.847 |
| Present | Yes | 180/180 | 60/60 | 772/772 | 0.555 | 2.235 |

In each row, zero of 60 unrelated scenes and zero of 60 replacement
backgrounds returned drafts. The earlier series above demonstrates
that a similar court can still fool the check. Resolution, contrast,
OpenCV builds and camera motion can change the results.

One development broadcast zoom prompted the panel test. On ten
additional sequences we compared the opening contact with the second,
middle and last. The current default returned 28/30 drafts, the alternate
29/30. Neither returned a draft on any of the ten unrelated cuts.
Both methods returned 384 controls in common. Their median distance
was 0.04 px, P95 0.41 px and maximum 4.71 px. This agreement can
preserve mistakes in either reference map. In particular, an unfiltered
check against the stripe finder disagreed by up to 34.69 px. In several
low views the net band overlapped the far paint. Those raw candidates
include intersections that the map tool suppresses for overlapping
search regions. Review the original, remove hidden marks and use a
nearer confirmed reference or mark by hand when lines disagree.

## Airborne serves

The analysis retains numerical estimates and separate sensitivity ranges.
Ground offsets are the largest absolute x and y changes over the four
pixel probes, in metres. Each classification checks the relevant axis.
For example, a 1.38 m lateral coordinate with a 0.08 m shift straddles
one of the singles thirds. A 10.4 m depth with a 0.36 m shift on the same
shot remains deep. The location stays on the map. The lane is unknown
both on that stroke and as context for the next one. A return around the
service line can be safely short of the deep target even when its exact
third is undecided. Tests exercise both denominators, orientation changes,
height and spin ambiguity, legal edge serves and linked sequences.
Contact-height bands use the same trials as the flight estimate. Treat all
such sensitivity ranges as diagnostic. The validation below shows some
true values falling outside them.

A serve can start while both feet are off the ground. The grounded
player observation is then absent. For this experiment only, assume the
ball starts 11.35 m from the net and repeat the fit with 10.5 and 12.2 m
as prior centres. See [why this is a scenario](coach-research.md#where-is-the-ball-when-the-server-is-airborne).
The launch diagnostic uses the impact pixel and these depth planes.
The separate 3D replay solver reserves the impact pixel for a final check.
No fitted launch derivative or displayed speed enters the diagnostic.

We inspected validation shard 000000, then froze the experiment before
downloading test and challenge shard 000003 of [Tennis 3D Synthetic V2](https://huggingface.co/datasets/N-il/tennis-3d-synthetic-v2/tree/8e95ea9d4aba26e25b13c9c5e103499e60df5ca7)
by N-il, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Download each shard with its corresponding JSON sidecar and use the
following command once per split.

```bash
OPENBLAS_NUM_THREADS=1 python tools/coach_serve_study.py test-000003.npz --workers 3
```

The driver verifies the published checksum. SHA-256 prefixes were
`00f730fedad008ed` and `705586adf0aa01c1`. The time grid rounds each
event independently to its nearest frame with 0.55 frame error bounds.
The simulator supplies the camera only to make inputs. Use its midpoint
projection throughout a serve, retaining detector residuals and gaps.
Add independent normal noise of 1 px per court coordinate and 1.5 px per
endpoint coordinate and declare 2 px localisation uncertainty. Discard
centres within an event window for 3D. Actual input video still needs review
for motion, cuts, occlusion, correct clock, ball identity and event type.

For speed, use the measured chord and duration, the ray-derived height
and a nominal ball centre at 0.0335 m on landing. Solve a vertical-plane
model with drag 0.020/m, zero lift. Stress drag 0.016–0.024/m and lift
−0.006 to +0.006/m. Require the central solution to cross the net.
These numbers are experimental choices. Actual serve conditions vary.
This test counts views. Different cameras and attempts for a point share
truth. A count of views is not an independent sample count.

| Frozen split | Total serve views | Cross then bounce | Launch checked | Unique points checked | Arc fits | Unique points fitted |
|---|---:|---:|---:|---:|---:|---:|
| Test | 554 | 534 | 285 | 189 | 213 | 156 |
| Challenge | 558 | 530 | 198 | 152 | 149 | 117 |

The cross-then-bounce cases include serves beyond the service box.
None is a win or a legal-serve label. The main reasons for missing speed
estimates were unstable contact geometry (98 / 97 views), a cut or short
window (86 / 82), and camera geometry (27 / 87). Near coverage was
77/265 and 47/269 compared with 208/269 and 151/261 from the other end.
Separate those conditions before interpreting differences between players.

All errors below are median / P90 absolute differences on the same launch
subsets, in km/h, against velocity immediately after the strike. The
controlled variants replace the named inputs with simulator truth.

| Method | Test | Challenge |
|---|---:|---:|
| Horizontal mean as a deliberately poor proxy | 37.04 / 46.42 | 37.14 / 44.74 |
| Endpoint, time rounded to frame | 9.17 / 15.66 | 7.81 / 14.39 |
| Endpoint, exact time | 8.20 / 11.33 | 8.25 / 11.52 |
| Endpoint, exact time and geometry | 5.00 / 6.81 | 5.37 / 6.97 |

The rounded method had median signed errors of −9.17 and −7.63 km/h.
Below 40 fps the P90 absolute errors were 18.95 and 16.11 km/h. At 50–60
fps they were 12.89 and 13.29. Coverage and camera mix differ across fps.
Having exact event time reduced upper-tail error, yet substantial bias
remained even with exact geometry. Do not add a constant offset to
real serves. The stress envelopes included all simulator launches at
a median width of 56.0 and 57.5 km/h. A generous bracket containing the
answer is weak evidence of measurement precision.

The independent **arc** subsets yielded contact-height errors of
12.4 / 31.2 and 10.8 / 27.6 cm. Net-margin errors were 4.9 / 13.2 and
4.5 / 12.8 cm, crossing times 2.8 / 7.7 and 3.5 / 8.7 ms. Respectively
38/213 and 26/149 true contact heights fell outside the one-at-a-time
sensitivities, as did 42/213 and 38/149 net margins. Never treat those
ranges as confidence intervals, infer a cord touch or adjudicate from
the result. Re-run the comparison with personal measurements where
available. This benchmark cannot validate real depth or radar accuracy.

The previously published trajectory and spin tables above concern the
earlier solver. To reproduce the v2 flight gating use the repository
revision immediately preceding the airborne change. The current solver
retains raw samples but excludes both impact brackets automatically.

## Finding a small ball between observed marks

A pale ball often has little green-blue contrast. We tested an alternative
to the local colour search. It weights brightness as well as colour, rejects
some straight edges, uses a weighted centre around a peak and adds local
change from the adjacent two frames. It falls back to one frame at the ends
of the guide and near gaps. Neither method sees the point labels, selects a
shot, decides whether a bounce occurred or writes a centre into the ledger.

We used four games from
[yonggest/tennis-video-26](https://huggingface.co/datasets/yonggest/tennis-video-26/tree/aeb8575206245762765933deb5487679c7d63c08)
and matching COCO files from
[yonggest/tennis-track-26](https://huggingface.co/datasets/yonggest/tennis-track-26/tree/cd20cde8788eeac9dfa12de46e5ed4a6d8521d3b)
for local research. No footage, images or boxes are included. We checked
the first named image against ±5 original frames. Frame index agreed in
all four. The label source includes regular fractional progressions,
multiple simultaneous boxes and boxes marked empty. These are comparisons
to published coordinates, with no guarantee of independent human
measurements at each frame.

The [study driver](../tools/coach_ball_study.py) takes repeated
`--game path/to/game.mp4 path/to/_annotations.coco.json` pairs. Use
games matching the annotation folder stems. Develop on HL/06 and HL/07.
Hold out two other venues, CB/02 and XX/01. All four have 59.94 fps,
the first 1080p and the rest 4K. Reports measure original coded pixels
while using 1080p working coordinates.

- Select frames with exactly one positive box and no other marks. Build
  disjoint runs up to 18 frames from start, gaps up to six frames. Require
  at least five observations and use first, middle and last as seeds.
  Reject seed jumps faster than 60 pixels per frame at 1080p, 120 at 4K.
  Evaluate all other members. Keep unsolved cases in the denominator.
- Search within 24 original pixels of a piecewise cubic guide. A hit must
  be within 35% of the box diagonal or 3 px, whichever is larger.
  Precision uses all suggestions. Recall uses all scored frames.
  P90 uses all offered centres, including wrong ones. Samples within
  one run are highly dependent. This task favours very short gaps.
- Use a separate negative check. Centre the search on every singly
  marked empty box and count candidates inside it. This deliberately tests
  likely distractors, including fluorescent footwear. It does not measure
  how often a ball is absent from a match.

| Set and method | Found / offered / scored | Precision | Recall | F1 | Median / P90 error, px |
|---|---:|---:|---:|---:|---:|
| Development · colour | 141 / 153 / 353 | .922 | .399 | .557 | 1.75 / 5.18 |
| Development · pale + neighbours | 320 / 336 / 353 | .952 | .907 | .929 | 1.82 / 4.16 |
| Held out · guide alone | 154 / 156 / 156 | .987 | .987 | .987 | 0.67 / 2.63 |
| Held out · colour | 142 / 149 / 156 | .953 | .910 | .931 | 1.45 / 4.30 |
| Held out · pale, single frame | 144 / 151 / 156 | .954 | .923 | .938 | 1.60 / 4.37 |
| Held out · pale + neighbours | 143 / 151 / 156 | .947 | .917 | .932 | 1.69 / 4.76 |

The guide alone scored best across the 30 held-out runs. A prediction
between close marks can be a useful place to look. It is not pixel
evidence. On the 112 cases with endpoint displacement greater than
mean seed box size, colour found 99 and pale with neighbours found 103.
On 151 empty marks those two searches put a candidate inside the marked
box 94 and 96 times respectively. The held-out F1 difference missed our
four-point improvement target and tied on one court. Leave colour as
the default and offer the pale search for repeated misses.

Separately, a review of longer pre- and post-bounce paths on four
broadcast points in two other sessions used three seeds per path.
At roughly 30 fps, only 192 of 492 guide positions agreed within 5 px.
Colour found 34 of 492, pale with neighbours 278. The latter also made
86 wrong suggestions. The same observer used image processing to make
the comparison marks, and chose the first 72 development paths in other
sessions. Treat this as a workflow check. Neither the guide nor either
detector should fill in missing observations without review.

## From an observation to a practice decision

Two percentages answer different questions. A player who has six
reviewed returns on ten resolved return points, including four aces,
cannot use the six returns to estimate overall return points won. Test
the point table before filtering by stroke. Change the selector, check
the displayed scope and compare the counts to `points-csv`. A disputed
chart and scoreboard remain separate claims. The rally table uses
the unfiltered reply chain within a selected point. A cut, an early
ending and a return without a reviewed next ball each need a different
denominator. Keep a contrary example beside any proposed pattern.

For a practice card, freeze a cue, two options, a benefit, a cost and
when to change the plan. Record distinct feeds in random AB or BA pairs.
An ineligible feed, a switch, an immediate winner and a missing result
stay on the card. Compare by assignment, then check delivery, both
extremes for missing observations, and the paired contrasts available
within a session. Re-importing a file must preserve corrections and
earlier versions. A coached drill with known order still needs a check in
free play. See [the practice protocol](../skills/tennis-point-edit-review/references/coach-practice.md).

### Seeing the cue in time

The anticipation exercise asks for a landing prediction, an action and
optional confidence. It uses a separate hard-cut movie for each question.
A player, coach or model can abstain. For a blind test, use new matches
and readers with no access to the full video, keys or earlier answers.
Build the historical baseline from matched, disjoint earlier sessions.
Keep ties, exclusions, replays, missing labels and unanswered questions
visible. Score confidence only where a prediction and a probability
were supplied. When comparing two readers, also give the result on the
intersection of attempts. Perfect accuracy on a small common subset can
hide very different coverage. No numerical score validates a first step.

A private engineering check used 11 distinct points from seven sessions
of previously viewed highlights. In a randomized two-cut build the
last input pictures were 357–382 ms before or 95–115 ms after the
recorded contact, depending on assignment and source timestamps. All
495 prompt images were checked against the source, allowing for masks,
scaling and compression. The cut, strike and bounce seeks in all 11
answer movies matched their intended source positions. Three concurrent
browser runs exercised playback, response export and import, independent
scores and all the reveals. Answers in those tests are scripted. These
are checks on leakage, timing and scoring, with no estimate of human or
model forecasting skill.

### Local interface checks

`python tools/coach_browser.py`, `python tools/practice_browser.py`
and `python tools/anticipation_browser.py` use generated material.
Pass `--screenshots` and a fresh output directory to inspect examples.
Tests use Chromium with local content. For portable pages, inspect both
the screen and print views. On screen the editor and its companion
pages use the original near-black background, yellow-green accent,
square controls and compact type. The shared computed-style check looks
for rounded corners, clipped buttons and unexpected palette changes.
Check focus traversal, long labels, bilingual switching and the shortest
usable viewport by eye too. Offline playback depends on local H.264
support. Opening arbitrary HTML attachments or saving files in an
embedded browser depends on that browser’s permissions.

### Motion map for seeking a faint ball

Start by playing the video with sound. If a short passage remains
ambiguous, pause near it, select a bounce or a flight sample in the shot
editor and open **Motion map**. A click on a coloured change seeks into
the paused clip. Verify the original picture, the source time and the
adjacent frames. It takes a separate action to mark the picture. The
palette covers players, shoes, camera movement and score graphics too.

We tested a narrower engineering question. Given an approximate click at
a known location, how often is the returned presentation index near the
time of a published annotation? Use
[coach_streak_study.py](../tools/coach_streak_study.py) with the same
`--game` pairs as the ball search above. Keep just moving runs where
endpoint displacement exceeds mean box side over the three seeds. Count
all positive marks in those runs, including seeds. Neither method receives
the seeds. Add ten frames either side, cut at file boundaries. Render at
1280 × 720. Simulate an integer click at each box centre and another
offset uniformly over a disk up to three rendered pixels in radius before
rounding. Use the same disturbances for both methods. Include unanswered
clicks as misses.

- Compare with the strongest positive luma change from the previous
  frame, minimum 10. For each pixel in a three-pixel radius, divide
  strength by `1 + 0.16 × distance²`. The largest result wins.
- The motion map finds the largest positive change in
  `G − 0.53 B + 0.18 R` relative to the mean three pictures earlier and
  three later. It excludes the three pictures at each boundary and skips
  gaps over 200 ms. Clip peak strength to a byte, round and require 20.
  Use the same distance penalty. The first version picked the strongest
  result. The final version seeks the weighted median time of responding
  pixels.
- Use a separate stress test with `--long`, padding by 80 frames on
  each side, up to 179 pictures. None of these tests measure time saved
  by a person, detection of a bounce, ball identity or operator accuracy.

On HL/06 and HL/07 we developed the first version on 489 sites in 60
runs. On CB/02 and XX/01 the first version reached 115/184 offset clicks
within one frame against 106/184. That gain of 4.89 percentage points
missed the five-point goal. Exact hits fell from 46 to 39. On returning
to the development pair we selected the median rule for better centred
click accuracy. The revised result on CB/02 and XX/01 is exploratory.

For a fresh comparison use the SW/01 and HL/01 trials in the same
datasets, 4K at 59.94 fps. Keep only sports ball category 3. The trial
filenames differ between sources. The first, middle and last labelled
images in each matched the same display index in the original by lowest
mean luma difference. There are 547 sites in 29 runs and 268 in 17 runs.
Individuals and venues can recur. Annotations may be interpolated. Counts
are dependent even within a single run. The comparison uses unmodified
video locally. No pictures, boxes or private source projects are distributed.

| Sample and rule | Sites | Centred exact / within one | Offset answers | Offset exact / within one |
|---|---:|---:|---:|---:|
| Development, previous | 489 | 188 / 326 | 487 | 100 / 252 |
| Development, peak | 489 | 244 / 380 | 475 | 105 / 282 |
| Development, median | 489 | 267 / 390 | 475 | 107 / 288 |
| CB + XX, previous | 184 | 76 / 130 | 184 | 46 / 106 |
| CB + XX, peak | 184 | 93 / 148 | 178 | 39 / 115 |
| CB + XX, median | 184 | 100 / 152 | 178 | 43 / 117 |
| New trials, previous | 815 | 470 / 622 | 815 | 292 / 532 |
| New trials, peak | 815 | 505 / 635 | 801 | 292 / 556 |
| New trials, median | 815 | 518 / 629 | 801 | 303 / 574 |
| New trials, median with Faint | 815 | 529 / 640 | 815 | 303 / 575 |
| Long, previous | 815 | 402 / 505 | 815 | 235 / 393 |
| Long, peak | 815 | 440 / 527 | 811 | 234 / 402 |
| Long, median | 815 | 351 / 496 | 811 | 235 / 396 |

In the short trial windows, offset seeks within one picture improved by
5.15 points, from 356 to 376 on SW and 176 to 198 on HL. The centred
gain was only seven sites. At 30 pixels either side of the original
centres, the previous, median and Faint methods returned times at 240,
133 and 302 of 1,630 sites. This is a clutter check. A displaced site
may legitimately contain a ball. For long windows the centred result
deteriorated and even the offset gain disappeared in practice. Start near
the relevant instant with 0.7 s, and keep Faint optional.

In the live editor we clicked locations of six already marked bounces in
one club and one professional source. Four seeks landed within one frame.
The other two were late by roughly 0.2 s even after restricting the
window. These six examples check the interaction only. With false
locations, no visible change, a cut or a resampled proxy, go back to the
source. Never convert the map into an annotation without checking.

## Court regions

Question: can a manually located contact or bounce support a broad region
when an exact position would be too sensitive? The test models localization
error **after** an observation has been made. It cannot measure whether
the model sees a contact, chooses the right player, or calls the line.

We developed on seeds 500004–502403, kept both scales, and fixed the region
rule before using seeds 624000–635999. For the latter we wanted at least half
of broad airborne contacts and three quarters of stances and bounces placed,
with at least 97% of *placed* regions correct on this fixed-camera generator.
We included cropped or unusable observations in the coverage denominator.
The trials vary the end, camera height, player support, strike height, reach
and landing independently. Gaussian control noise is half the 1, 2 or 4 px
coordinate noise. No true flight or range is supplied to the fit.

| Fixed camera | Broad placed / 12,000 | Broad incorrect | Fine placed / 12,000 | Fine incorrect |
| --- | ---: | ---: | ---: | ---: |
| Stance | 10,167 | 2 | 7,483 | 8 |
| Ball at contact | 6,636 | 3 | 433 | 1 |
| First bounce | 10,300 | 3 | 7,629 | 16 |

The fixed broad labels cleared these conditional checks. The fine contact
grid placed just 3.6% of trials. The safer default is a coarser chart with
a visible unplaced count. The interval uses the wider of simultaneous corner
perturbations from mark noise, reprojection error, withheld control error
and a two-pixel floor. Contact also varies the vertical solution and a
plausible depth relative to a supported stance. This sensitivity test has
no calibrated probability interpretation. The demo deliberately omits
several marks for which a real player occludes the ball.

Unexpected camera motion is a different problem. Holding everything else
constant and shifting landing pixels independently by up to ±12 px per
axis produced **290 wrong broad landings in 10,162 placed** and **834
wrong cells in 7,634 placed**. The low view had 188 of those broad misses.
The first trial's label precision cannot be carried over to a moving
camera. Check registration at the event itself or withhold the mark.
A separate live-placement check in the editor can also exclude conflicted
marks even if the generator would return a region.

```sh
export OPENBLAS_NUM_THREADS=1
python tools/coach_zone_study.py --seed 624000 --count 12000
python tools/coach_zone_study.py --seed 624000 --count 12000 --pan
```

## What can a short trace tell us?

In a baseline view it can be easy to track the ball near the cord and
very hard to locate the opposite foot or the first bounce to within a
metre. A missed full flight leaves a narrower question. **Can we put the
clearance within a useful range without drawing a flight?**

We froze [the estimator](../skills/tennis-point-edit-review/scripts/coach_zones.py)
and [test](../tools/coach_window_study.py) after development on validation
shard 000000 and height seeds 440000–443199. The original trial crossed
the full set of corner perturbations. It returned just 100 ranges in
3,602 validation views. The selected method studies local changes and
tests a smooth short track on omitted samples. We required ≥95% of reported
clearance ranges to contain the true ball-bottom gap in at least 100
fixed test views. A separate test of the contact ray required ≥95% of
reported height ranges to contain the true height on ordinary fixed marks.
No search over the held-out shards.

### Net window

As in [the transfer test above](#a-separate-simulator), use the public
[N-il dataset](https://huggingface.co/datasets/N-il/tennis-3d-synthetic-v2/tree/8e95ea9d4aba26e25b13c9c5e103499e60df5ca7)
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The source
files are separate, unmodified downloads. The test generates noisy control
marks, off-centre feet and floor marks. Each hit → crossing → first bounce
in both cameras counts once per view. The experiments share cases and
include misses. **Extra** is the subset of fixed results when the full
solver declines for span, sample count or instability. The clock stress
shifts both endpoint times independently by up to one frame, with that
allowance made explicit. Sparse keeps every other visible mark.
Moving deliberately violates the camera assumption.

| Series | Variant | Ranges / trials | Points with a range | True gap inside | Width P50 / P90, cm | True time inside |
|---|---|---:|---:|---:|---:|---:|
| Test | Fixed | 772 / 3,582 | 169 | 768 / 772 | 68 / 93 | 757 / 772 |
| Test | Extra | 138 / 3,582 | 66 | 138 / 138 | 58 / 89 | 137 / 138 |
| Test | Clock | 615 / 3,582 | 149 | 610 / 615 | 69 / 94 | 601 / 615 |
| Test | Sparse | 524 / 3,582 | 146 | 520 / 524 | 69 / 93 | 512 / 524 |
| Test | Moving | 788 / 3,582 | 174 | 769 / 788 | 67 / 92 | 710 / 788 |
| Challenge | Fixed | 927 / 4,646 | 170 | 925 / 927 | 60 / 91 | 889 / 927 |
| Challenge | Extra | 398 / 4,646 | 112 | 397 / 398 | 46 / 77 | 369 / 398 |
| Challenge | Clock | 807 / 4,646 | 159 | 804 / 807 | 60 / 89 | 777 / 807 |
| Challenge | Sparse | 618 / 4,646 | 142 | 617 / 618 | 60 / 90 | 595 / 618 |
| Challenge | Moving | 954 / 4,646 | 171 | 942 / 954 | 60 / 91 | 863 / 954 |

The fixed test met the target. By end, the gap lay inside 357/360 near
and 411/412 far ranges. On challenge the counts were 462/462 and 463/465.
The typical trial window lasted 76 ms on test and 83 ms on challenge.
Timing failed in 29/398 extra challenge cases even though only one gap
fell outside the range. Show the player a short passage around the window,
never a supposed exact crossing frame. Only 21.6% of test views had
a range. One camera, endpoint, timing or tracking decision may exclude
a shot. These results depend on known event labels and camera-assisted
reprojection, not obtainable with that accuracy on a new recording.

### Height at contact

9,600 fresh static cases. Two ends, eye heights 1.7–3 and 3–8 m,
camera distances 18–35 m behind the net, errors of 1, 2, 4 or 6 px on the
visible ball and foot, half that scale on the controls. Ordinary reach
along the court varies around 0.15 m with a 0.65 m standard deviation.
Stress repeats those cases with the ball a further 1.5 m towards the net.

| Reach | Reported / trials | Height covered | Near | Far | Low eye | High eye | Width P50 / P90, cm |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ordinary | 7,453 / 9,600 | 7,369 / 7,453 | 3,276 / 3,314 | 4,093 / 4,139 | 4,394 / 4,432 | 2,975 / 3,021 | 43 / 71 |
| Extended | 7,423 / 9,600 | 5,798 / 7,423 | 2,474 / 3,521 | 3,324 / 3,902 | 3,809 / 4,450 | 1,989 / 2,973 | 42 / 71 |

The ordinary test met the target. Extended reach exposed a substantial
failure even with similar widths. Since both interval methods use depth,
the workbench suppresses them on reaching or stretched shots. A person
reviewing the footage must flag these. A hidden, airborne or poorly
located foot can still invalidate a range. Serve depth assumptions
require separate support. The transfer test uses simulated feet even for
serves. It does not measure performance of the airborne depth prior.

**Reproduce.** Place each NPZ and corresponding JSON in the current
directory. NPZ SHA256 values are
`0e50031778dc061106991ba804902c636842356ac7a4956068d38cb1af38a294`
for test and
`53307d52f892c5717c516c88cbff26e1ab6fa375a605fafda4156e7fd13472f0`
for challenge.

```sh
python tools/coach_window_study.py --shard test-000004.npz
python tools/coach_window_study.py --shard challenge-000004.npz
python tools/coach_window_study.py --seed 620000 --count 9600
```
