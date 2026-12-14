# Why the coach starts with the rally

A player asks why a good return keeps putting them on defence. The relevant
unit is a sequence. Where did the serve land? Where was the returner at serve
contact? How deep did the return travel? Where did the server meet the next
ball, and what did the opponent get to play? The editor, replay and training
plan need to refer to the same three shots even after a change of ends or a
new cut.

This is the design review for v28. Implementation details live in the
[skill](../skills/tennis-point-edit-review/SKILL.md). The skill never needs
to load this essay to review a match.

## Which parts should the model handle?

| Task | First choice | Reason to add a targeted check |
|---|---|---|
| Understand the request, recognise players within a point, read the score context and explain a decision | Play video and synchronised sound together. Revisit ambiguous windows. | A cut, slow motion, lookalike kit, replay, ambiguous call or missing beginning changes the conclusion. |
| Chart strokes, contact order, pressure and likely outcome | Use the player, opponent, ball and audio in context. Record unknowns independently. | Opposing cues, an edge touch, a weak far-end signal or a masked bounce needs more temporal or spatial detail. |
| Identify a precise time, keep every frame or recover a source coordinate | Inspect presentation timestamps, displayed image geometry and, where needed, small original pixel regions. | Check variable cadence, rotation, cuts and transcodes before timing a fast event. |
| Compute court position and height | Confirm a camera map and use separate ground and flight models. | Moving lines, poor control coverage, scale ambiguity or a fit sensitive to plausible errors can invalidate a number. |
| Turn a pattern into an experiment | Compare denominators, watch a counterexample and offer one change the player can test. | Cases cluster within points, sessions and opponents. A selected clip cannot measure a player's long-run weakness. |
| Keep reliable records and produce an edit | Store changes locally, verify bindings and render from the source. | Edited clips, changed identities or an adopted ruling can invalidate linked evidence. |

### A useful demonstration has a limited claim

[OpenAI's GPT‑6.3 Astra example](https://openai.com/index/introducing-gpt-6-3-astra/)
describes an **AI-generated** single-camera rally. Sound, player movement
and ball motion inform a synchronised perspective view and an overhead
view. It motivates a shared clock and separate sound controls. The example
provides no calibration or independent reference trajectories for a real
phone recording. It cannot establish centimetre accuracy.

An interface can accept a video yet deliver sparse images. For example,
[Google's video documentation](https://ai.google.dev/gemini-api/docs/video-understanding)
describes default static sampling at 1 fps and optional dynamic exploration
on supported models. At 1 fps a complete serve flight can occur between
two observations. The skill checks the available host and listens when
audio is exposed. It avoids model-name switches, full-video still caches and
an obligatory detector installation. It retains the
[local measurement path](../skills/tennis-point-edit-review/references/coach-measurements.md)
for questions that need it.

[TennisExpert and TennisVL](https://arxiv.org/abs/2603.13397) connect
fine-grained charting with tactical explanation in professional broadcasts.
[Teo's dissertation](https://arxiv.org/abs/2507.02904) examines multimodal
models for tennis video analysis. Both are reasons to test specific tasks
and camera domains separately. The
[Match Charting Project](https://github.com/JeffSackmann/tennis_MatchChartingProject)
is a useful reference for serve attempts, shot sequences and ending labels.
Our record also needs observation status, timing, gaps, camera identity and
alternative interpretations. No charted matches or trained weights ship here.

[TrackNet](https://arxiv.org/abs/1907.03698) illustrates why a small,
fast, blurred ball benefits from temporal context. [Soeiro-Vuong and
Rochet](https://arxiv.org/abs/2610.38042) show strong viewpoint effects
and confusion between bounces and hits. A turn in an image track is a
place to listen and look again. It never confirms a contact, changes a cut
or awards a point. See the [evaluation](coach-evaluation.md) for how often
that distinction matters.

## One record with four levels of evidence

1. **Source.** The original identity, display clock, view, point and local
   player are explicit. A camera end can change while identity stays fixed.
   A visual event and a sound cue can be close in time without being
   identical. A ball touching the racquet after an apparent winner can
   change the classification.
2. **Observations.** Each shot can carry a contact, both players' ground
   anchors, observed ball centres, a first bounce, a linked response, an
   outcome and the basis for judgement. A missing initial serve or an
   edit in mid-rally breaks the inference it affects. Candidate rows are
   for navigation. Reviewed rows may still contain unknown fields.
3. **Derived quantities.** A reviewed coordinate requires its own admissible
   map. A hash covers the shot, map and solver version. Withheld height
   leaves the ground chart usable. The browser and agent CLI share the
   same analysis module. The existing score engine retains its own authority.
4. **Advice.** The player gets examples, an alternative explanation,
   a practice constraint and a test. A revision to the cited context
   suspends advice until reviewed. A training goal can change without
   rewriting the observations.

Stable IDs work across sessions without equating “near” with “me”.
Snapshots live in a chosen local SQLite file. They omit video, paths and
raw evidence. A local replay includes only the selected edits and the
coaching data needed to explain them. A recording, an exported analysis
and a history file can all identify someone. Keep each private by default.

## What can one camera determine?

[Rule 1 in the USTA 2026 Friend at Court](https://www.usta.com/content/dam/usta/2026-pdfs/2026-friend-at-court.pdf)
gives a 23.77 m court, 8.23 m singles width and 10.97 m doubles width.
The service lines are 6.40 m from the net. The cord is 1.07 m at the
supports and 0.914 m at the centre. The support axis lies 0.914 m outside
the applicable sideline. Mark the cord at the correct sticks or posts.
An advertising panel, the top of a post and the crossing of the net with
the court are different landmarks.

**Ground.** Named controls allow a partially visible court. The initial
map is a preview. A reviewer checks distributed controls, the projected
lines and withheld residuals. A local movement check can flag a changing
view. Split at cuts. If alignment changes within a rally, a reviewer can
map the individual frames needed for positions on the ground.
The [OpenCV calibration reference](https://docs.opencv.org/4.x/d9/d0c/group__calib3d.html)
and [court-line work on amateur recordings](https://arxiv.org/abs/2404.06977)
help frame the correspondence problem. A planar map can locate feet and
a floor contact. Applying its inverse to an airborne ball gives a point
on the floor along the viewing ray. The height remains undetermined.

**Continuous pans.** With a shared optical centre, a rotation and change
in focal length induce an image homography. See
[OpenCV’s rotation example](https://docs.opencv.org/4.x/d9/dab/tutorial_homography.html).
Moving the camera can introduce parallax. Stands and court can then move
differently. Match [SIFT features](https://docs.opencv.org/4.x/d7/d60/classcv_1_1SIFT.html)
both ways away from the reference controls, reject poorly distributed
support and hold out spatial cells from the robust fit. A draft still
needs an independent check on the paint. The [transfer study](coach-evaluation.md#moving-views)
includes failures on similar scenes. Use only the confirmed frame at the
instant of each event. This trades coverage for reviewable evidence
while allowing a return and its landing to use different floor maps.

**Flight.** Extra cord controls constrain the vertical projection. A
conditional reconstruction uses a reviewed contact-to-bounce time,
an independent depth cue from the hitter, a landing and several observed
centres. It tests unused measurements, refits after perturbing inputs and
checks an independent impact mark when available. The height of the ball
centre at contact, the ball-bottom gap above the estimated cord, the
post-bounce apex, the average pre-bounce speed and the launch speed refer
to different quantities. A playable shot or a good image fit alone cannot
establish any of them. An incoming volley can remove the bounce constraint.

**After the bounce.** The returner may intercept the ball as it rises.
Treat a bounce and the next verified strike as a new segment. With a
separate sequence of visible centres, reverse the flight clock and the sign
of drag, so the same solver ends at a known floor contact. Both times stay
fixed in the fit. Test their uncertainties separately. Hold out the strike
image and every third sample. A rise must remain clear across perturbations.
A numerical peak needs rising and falling evidence before the next strike.
The estimate is particularly sensitive to how far the player reaches in
front of their feet. See the [rebound audit](coach-evaluation.md#after-the-bounce)
for how often the system abstains and why screen height can mislead.

**What the fitted curve assumes.** With horizontal displacement length
`L`, drag per metre `d`, flight duration `T`, and elapsed fraction `f`,
set `k=dL`, `b=exp(k)−1`, and `p=log(1+bf)/k`. This is progress along
the chord under quadratic drag. A small signed deflection perpendicular
to the chord is proportional to `L² p(1−p)`. For vertical motion we solve
`z″+βz′/(1+βt)=−9.81−(g−9.81)/(1+βt)²`, with `β=b/T`. We constrain both
endpoints, taking the ball centre at first ground contact to be 33.5 mm
above the court. The initial effective downward acceleration parameter
`g` accommodates lift. Neither it nor the lateral term identifies RPM.
The fit allows a small timing adjustment, tests withheld pixels and solves
the curved crossing at the net. This is a low-dimensional approximation
for replay and comparison. See [paired tests and transfer](coach-evaluation.md)
for error and coverage. In particular, a **small pixel residual**
cannot be read as centimetre-level contact accuracy in space.

[Single-image ball localisation](https://arxiv.org/abs/2204.00003) uses
additional visual information for depth. [MonoTrack](https://arxiv.org/abs/2204.01899)
is a useful example of combining court, player and flight information
in badminton. Its shuttle model does not transfer to tennis. The
[line-calling literature](https://arxiv.org/abs/2107.09255) also treats
bounce detection and geometry as separate problems. Here, near-line
observations are flagged and disagreements with a recorded call are
withheld from placement analysis. No automated line calls follow.

### Where is the ball when the server is airborne?

An airborne shoe cannot anchor an intersection with the court. Marking it
as a planted foot would also distort the position and recovery statistics.
Let the reviewer give an **independent** interval for the contact depth
when a side view, a separate measurement or a visible baseline setup and
forward travel support one. Keep the player mark empty. Document the
assumption, perturb it and make these cases filterable. The impact pixel
is a check on the arc. For a separate two-endpoint speed check it is an
input, intersected with each proposed vertical plane.

[Newton, Girard, Chin and Reid](https://doi.org/10.1002/ejsc.70022)
located their origin on the baseline. Table 1 reports a mean 53.46 cm
towards the net at impact in the normal condition, with a 15.75 cm SD.
They studied ten high-performance male servers, selecting three successful
flat first serves per player to a target near the T. That supports a
*scenario* around 11.35 m from the net for a sensitivity experiment. It
does not measure a new player's toss, a kick serve or a wide delivery.
No contact depth is filled by default.

**Serve speed.** The first check is which ball the board belongs to. A
number can remain visible from a previous attempt. Verify a change and
units against continuous footage. Retain that reading independently of
the camera fit. For the latter, an estimate from chord length divided
by flight time omits the energy lost to drag. [Cross and Lindsey](https://doi.org/10.1007/s12283-013-0144-9)
measured a mean drag coefficient of 0.507 ± 0.024 on new balls launched
at 15–30 m/s. Drag and lift varied between shots. Faster serves extend
well beyond those speeds. At 0.057 kg, radius 0.0335 m and air density
1.2 kg/m³, that mean gives about 0.019 per metre for quadratic drag.
Record separate drag and lift scenarios and report their influence.
The [airborne check](coach-evaluation.md#airborne-serves) includes the
simple horizontal mean as a negative control.

A useful coaching comparison should hold the service side and attempt
fixed, report source mix and ask how the serve shaped the next ball.
[Mecheri et al.](https://doi.org/10.1002/sam.11316) studied relationships
among serve trajectory, surface and point outcome over 262,596 points.
Their results cannot supply a personal optimum from a handful of clips.

### When can we say slice, topspin, kick or flat?

These are conventional stroke families. A flat serve can still spin.
[Sakurai, Reid and Elliott](https://doi.org/10.1080/14763141.2012.671355)
used three markers on the ball and motion capture to recover the spin axis
and angular speed. Even their flat serves averaged 127.4 rad/s
([correction](https://doi.org/10.1080/14763141.2012.700189)). Most match
video shows the centre of the ball at best. Its orientation is unresolved.

Watch the whole action. [Carboch and Süss](https://doi.org/10.5507/ag.2015.012)
observed group differences in kick and slice tosses in ten right-handed
male professionals at 200 Hz. A single toss or a landing zone cannot
identify an unfamiliar server's delivery. [Takeda and colleagues](https://doi.org/10.30827/ijrss.33155)
relate impact sound to several factors including contact on the strings.
Microphone placement, gain and editing can change the same sound.
[Lambrich and Muehlbauer](https://doi.org/10.1371/journal.pone.0290320)
review evidence on swing kinematics including vertical racquet velocity.
Use the racquet path, ball flight and behaviour after landing together.
Review a second example from that player when possible.

At half the horizontal progress the fitted ball can be compared with a
reference subject to gravity and drag, with the same time and end points.
The height difference is `(g−9.81)(Tk/b)²/8` and the sideways displacement
is `bend × L²/8`. With the end points fixed, *stronger downward force*
requires *more* initial upward velocity and can put the ball **above** the
reference midway. This is a model comparison. Neither sign establishes
rotation. The replay shows the centre and sensitivity range for both,
including sign changes. [The simulator audit](coach-evaluation.md#spin-cues)
explains why these values never label a stroke by themselves. A provisional
class remains a question on replay. It enters aggregates as unknown on
both the stroke and the reply. Accepted inferences, reported types and
instrumented classes can be filtered separately.

## How to ask a better coaching question

| Observation from research | What the workbench lets a player check |
|---|---|
| [Baiget, Corbi and López](https://doi.org/10.5114/biolsport.2023.112095) studied serve velocity with impact and landing location in elite competition. | Separate speed source, legal attempts, target and next reply. A hard serve can still give the opponent an easy first ball. |
| [Loffing and Hagemann](https://doi.org/10.1123/jsep.2013-0082) found that position affects skilled players' anticipation. | Compare return position at serve contact with position at the return. Align two clips before impact and look for an early move. |
| [Martínez-Gallego and colleagues](https://doi.org/10.23736/s0022-4707.17.07916-6) examined attack, defence and movement on hard courts. | Track pressure, balance, displacement and outcome separately. A chase alone is insufficient evidence of a forced error. |
| [Benguigui and colleagues](https://doi.org/10.1038/s41598-024-53136-7) studied positioning relative to the opponent's available angles. | Check lateral position at the opponent's impact. Switch target depths in the overhead diagram to see how recovery options change. |
| [Triolet and Benguigui](https://doi.org/10.3389/fpsyg.2024.1508627) found opponent-specific anticipation effects in experts. [O'Donoghue and Ingram](https://doi.org/10.1080/026404101300036299) found important surface differences. | Filter by opponent and surface, compare similar situations within sessions and retest with fresh opportunities. |

The positioning paper used 5,679 selected back-court situations, 25
origin zones and the central 95% of observed trajectories in each zone.
The **angle guide** is a much simpler instructional construction. It
bisects directions from the marked feet to two hypothetical corners and
evaluates the bisector at the receiver's current depth. Change the targets
from the baseline to the service line to see how much the result depends
on the assumption. A positive offset is to the waiting player's right.
The illustration can include a terminal drive. Reported offsets attach
to the linked reply, so they cannot diagnose untouched winners.
The guide is unsuitable for a score of positioning quality.

### Work through a hypothesis

Suppose the server often misses on the first shot after a deep return.

- Count **all** known deep returns that lead to a judged server reply.
  Separate shots that never give the server a reply, uncertain return
  depth and unknown outcomes. Repeat for shorter returns.
- Compare the rate of playing in defence as a second question. That
  denominator can include contacts whose eventual outcome is unknown.
  Review successful examples with the same incoming depth.
- Check the number of points, overlap, selective coverage, surface,
  attempt and opponent. Removing one point drops every exposure from
  that point in both groups. A pooled difference can reverse within
  matches. Only sessions containing both conditions contribute to the
  within-session comparison. For eligible counts a and b, the weight
  applied to that session's rate difference is a × b / (a + b).
- Resist turning many correlated filters into several separate discoveries.
  Use a short registration of the question, the examples, the counterexample
  and a test on the next session. Counts this small do not establish causes.
- Try one constraint. For example, have a partner mix deep and middle
  returns. On a deep return aim through a large central target with margin.
  On a shorter return choose a controlled change of direction. Compare
  playable first replies out of ten in **each** condition with the same
  feeds next time.

The cited research concerns selected tasks and populations. It motivates
questions. It does not validate automated instructions about an individual
amateur player's technique.

## How pressure changes during a rally

A point result and a player's options at the next contact answer different
questions. A winning first strike has no next contact. Calculating the
fraction of high-quality third balls among surviving rallies alone can
make the most effective serve look weak. The reverse happens when a
filter includes only those returns where the receiver got a racket on
the ball.

The workbench keeps three views of the same evidence.

1. **Points.** Start from live point IDs, including points with no
   reviewed hit. Separate service and return games by serving side *on
   each point*, including tiebreaks. Score review, observed score changes
   or announcements, and separately charted outcomes each have their own
   numerator and denominator. Agreement on one point does not create two
   observations. A shot filter intentionally changes the question.
2. **Exchanges.** Begin at any reviewed strike. Preserve early wins,
   misses, replies that finish the point, net deflections, team takeovers
   and gaps. Where we can judge the same player's next situation, show
   attack, neutral and defence. Treat balance on the next attack as a
   second, conditional observation. Show the number of distinct points
   as multiple starting shots can come from a single long rally.
3. **Opportunities.** Compare another point with a similar starting
   situation. Require a known stroke for ordinary exchanges or service
   side and attempt for service and return. Compare the incoming ball,
   player position, movement and time available. The pairing function
   has no access requirement for downstream labels. Keep outcome filters
   clear when looking for counterexamples. This is a film aid. A closer
   match on the known fields can still differ in important unobserved
   ways.

### Research and limits

- Kovalchik, Ingram, Weeratunga and Goncu, [Space-Time von
  Cramm](https://arxiv.org/abs/2005.12853), use distributions of paths
  and court positions, with applications to tracking data from the 2019
  US Open. Their expected shot value analysis considers selection,
  execution and court coverage separately. A few highlights from one
  camera do not identify the alternative trajectories or an average
  opponent. Courtside keeps the *questions* separate and displays the
  actual opportunities, with missing paths exposed. It does not assign
  professional expected-value or ShotIQ scores.
- Chan, Fearing, Fernandes and Kovalchik,
  [A Markov process approach to untangling intention versus execution
  in tennis](https://doi.org/10.1515/jqas-2021-0077), report in the
  abstract that optimal shot choice becomes more conservative as
  execution error grows in their model. Record the proposed target
  separately from the ball's landing. A player may have chosen a
  sensible target and missed. Ask what they intended when it matters.
  Compare the cost of direct errors as well as the reward of forcing
  a weak reply. No universal safe margin follows from that study.
- Loffing and Hagemann, [On-court position influences skilled tennis
  players’ anticipation of shot outcome](https://doi.org/10.1123/jsep.2013-0082),
  report that position was particularly influential when little motion
  information was available. Preserve the wider scene, including the
  other player. A crop helpful for contact verification can destroy
  context needed for a decision task.
- Triolet and Benguigui, [Anticipation training for expert tennis players
  when facing a specific player](https://doi.org/10.3389/fpsyg.2024.1508627),
  tested 39 male experts with occluded video. Their clips were tightly
  selected fourth-shot winners, with a left/right response 340 ms
  before impact. Only the same-opponent group improved accuracy.
  All groups got faster. Keep familiar opponents, held-out opponents,
  video practice and on-court transfer separate. These results do not
  establish an ideal cutoff, reaction time, or benefit for a club player.

### Reading a concrete case

Suppose a player attacks eight times across six points. Two strikes end
the point outright, one misses and one draws a reply winner. Another
exchange is cut. Of three visible next contacts, two are attacking and
one defensive. The correct description is **two attacks in three judged
next contacts, with four early finishes and one gap in eight starts**.
Calling 2/8 a conversion rate would count the winners as failures.
Calling 2/3 the chance of winning the point would ignore both the missing
events and the difference between initiative and scoring.

Time from strike to bounce and from bounce to the next contact describe
the ball. Their uncertainties share the bounce timestamp. The full
interval uses the two contact bounds directly. A shorter post-bounce
interval may reflect an earlier interception, a different ball or a
different starting position. It is not a reaction-time measurement.
Trace the player's braking and space to swing before suggesting a drill.

### What the feet can tell us

A player's location at a single instant can hide a change of direction.
At racket contact both shoes may be in the air. In that case there is
no ground support to mark at that instant. Allow the reviewer to mark
a later split landing, a specific braking plant, a push or an unclassified
support. Keep player IDs through a poach in doubles. Use the mark on the
exact image if the camera moved. Save unprojectable observations for
replay and never join the patches of visible evidence into a measured
running path.

- [Mecheri et al.](https://doi.org/10.1080/02640414.2019.1609392)
  reported that world-class players began the split step around the
  serve contact and landed after early flight information became
  available. Preparation and subsequent lateral movement are distinct.
  One person's recorded delay is a poor universal timing target.
- [Avilés et al.](https://doi.org/10.1016/j.psychsport.2018.12.015)
  retained just eight of 62 reviewed studies as highly representative
  of a real first-serve return. Their [methods discussion](https://zenodo.org/records/14650906)
  explains why normal 30 fps recordings are too coarse for fine
  left versus right foot timing. At 30 fps a frame is about 33 ms.
  The support window here uses at least a full working frame of error,
  plus the uncertainty in the contact. Supply larger errors for a slower
  original, duplicated images, motion blur or uncertain brackets.
- [Triolet et al.](https://doi.org/10.1080/02640414.2012.759658)
  found anticipatory behaviours concentrated in unfavourable situations
  in the professional footage they coded. Look for what the opponent
  had forced before comparing an early step with another step.
- [Carvalho et al.](https://doi.org/10.1080/02640414.2013.792944)
  studied relative lateral and longitudinal position during 27 baseline
  rallies from three ATP clay matches. Keep visible marks for both
  players. A few occluded steps cannot support a continuous position
  index or a grade for movement efficiency.

The distribution in a player report includes only the player's first
recorded post-impact split landing on each linked incoming ball. It
describes contacts that player reached, a selected population. Check the
opponent's event file for steps on aces, untouched winners and missing
replies. Stratify by task. Starting a split, landing and choosing a
direction may all differ. A time difference alone cannot identify when
the player saw the cue.

### When the chaser never gets a racket on the ball

Align two drops at the hitter's swing, then at the first bounce. A player
can be further behind the baseline and still be moving toward the ball.
Check visible plants, both players' previous directions, the incoming
depth and whether the drops came off the same wing. Compare the chaser's
replies with the untouched balls. Include the drop errors too before
choosing a tactic. Three different outcomes need three distinct records.

- A return ends the interval at racket contact. Taking a ball early can
  shorten it. No return means this interval is missing.
- A visible second bounce measures an interval on that particular ball.
  A ball struck after one bounce never reveals its unused flight. Do
  not predict what its second bounce or reach deadline would have been.
- The point result needs its own evidence. See Rule 24(b) and the
  wheelchair and para-standing provisions in
  [USTA's 2026 Friend at Court](https://www.usta.com/content/dam/usta/2026-pdfs/2026-friend-at-court.pdf).
  In mixed play the number of permitted bounces may differ by player.
  A documented exception permits a linked two-bounce return. Keep that
  sample separate when comparing contact times.

## Where did the advantage change?

Song, Li, Cao, Wu, Zheng and Liang's [TANS](https://doi.org/10.1007/978-3-032-06167-6_19)
is a close match to the idea of a chess score for tennis. In the
[authors’ paper](https://tennis-ans.github.io/publications/ISACE25-TANS.pdf),
the court is addressable and the ordered actions can be read back. See also
their [analysis agent](https://doi.org/10.1007/978-3-032-27272-0_14).
We take two ideas from that work. Keep a stable frame of reference during
a rally. Connect an address to a chronologically reviewed action with video
evidence. Our codes are local to this chart. They cannot be imported as TANS.

One x–y pair per stroke loses important distinctions. A player can stand
outside the court and strike a ball inside the lines. A volley can end the
previous ball in midair. We keep stance, airborne contact and actual bounce
as independent observations. Use the narrow grid only when supported.
On a low view the observed lateral lane can be much more reliable than
the depth, so the lane transfer matrix accepts partial observations. See
[the geometry study](coach-evaluation.md#court-regions).

Can a player stay in a point after a good attack? Count all the starting
situations first, including outright finishes, mistakes, deflections and
unknowns. Only then compare pressure at two observed turns by the same person.
A volley winner is a finish and offers no second pressure observation. Excluding
it from both displays would bias the reading toward long rallies. Pressure at
impact is an ordinal assessment of the visible situation. Neither the
step size nor its sign is an estimate of a change in win probability.
The rally strip assigns the opposing hitter's attacking contact to the low
row for the selected side and shows the hitter's own label beside the video.
A missing link leaves a break. Earlier attempts and let serves stay separate.
A selected opening can be filtered on any dimension. Its comparison pool
still comes from the full player population, with matching rules independent
of what happened afterward. That lets a reviewer seek the counterexample.

## When part of a flight remains visible

[Short trace tests](coach-evaluation.md#what-can-a-short-trace-tell-us)
support an optional second reading inside the existing flight request.
Keep an accepted flight unchanged. A missed span, insufficient samples
or a sensitive fit leaves two independent questions. Both require a
confirmed, stationary spatial map, a reviewed clock, error estimates,
plausible reach and continuous footage. Never retry a disputed call, bad
projection, possible deflection, inconsistent impact mark or moving camera.

* **How high was the contact?** Intersect rays through the observed
  centre with alternative depth planes, using a recorded airborne serve
  scenario or a planted support. For the latter combine a 1.25 m reach
  scale in quadrature with half the maximum tested ground-depth shift.
  Vary the centre by 1.5 times the larger mark or calibration scale, at
  least 1.5 px. Move the top controls vertically together at their own
  error scale. Retain only heights in 0.0335–4.2 m with span ≤0.85 m.
  The chart's coarser horizontal regions keep their wider test.
* **How much space was there over the net?** Using the horizontal
  progression above, vary start depth and landing depth separately.
  Also test drag at .011, .020 and .029 per metre, lateral curvature at
  ±.005 and zero per metre, and up to 2 m of lateral endpoint shift.
  Combine departures from the nominal time in quadrature with the
  marked clock allowance. Require tracked centres bracketing the
  resulting window and at least one inside it. Exclude impact brackets,
  near-stationary detections, gaps over 90 ms and poor held-out predictions.
  Fit a local quadratic in each image axis for 5–8 marks, a cubic for
  longer traces. Test image errors and the 80th percentile leave-one-out
  error. At 21 times across the window, intersect shifted rays with the
  **vertical net plane**. Test a shared shift of the cord controls.
  Check the lower edge of the ball against linear and quadratic cord
  profiles, reject crossings outside the selected supports, touches,
  nonpositive margins or a range wider than one metre.

These are scenarios. Quadrature is a way to set perturbation scales.
It does not give a confidence level. A camera-facing view of a ball
passing close to the tape can be especially ambiguous. The two readings
stay separate from 3D positions, percentiles, scoring and launch estimates.
