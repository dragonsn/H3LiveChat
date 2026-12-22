# Director guide

Use this guide before changing how H3LiveChat turns a user instruction into a shot. It describes the working tree on 2026-12-23, including explicit camera and attribute ownership. It makes no claim about a deployed build. Start with [field ownership](#field-ownership), then check [conflicts](#conflict-decisions) and [continuity](#references-tails-and-anchors) before changing a prompt.

## Explicit user instruction supremacy

**Explicit user instructions are always highest priority.** Apply the latest instruction for each property immediately to planned state and the current render. Publish the fields with the successful segment. Keep them across split windows, conversation, idle, re-anchors and compatible cast changes within the current world. Explicit travel ends the old setting, motion and framing. Apply destination overrides from that same instruction. A local prop belongs to its current scene and expires at a scene, world or cast boundary unless the destination instruction requests it again. Users can request physically impossible lighting, colors, clothing or movement. Never correct those choices for realism.

The same director pass supplies complete replacements in `changes`, requested keys in `explicit_fields`, individual object edits in `attributes` and movement intent in `user_action`. Within a world an explicit camera request changes the actual `framing` endpoint. The path runs once. For direct crop commands, `requested_crop` and `bind_crop` repair missing or incompatible structured output locally. A spoken acknowledgement alone never establishes a shot.

The following automatic rules may **never override explicit user values**.

- Whole-body detection (`_WHOLE_BODY`), gestures, `summary.full_body`, `active_full_body`, `FOLLOW_BODY` and wardrobe widening yield to user framing. Adapt visible action to the crop.
- Camera omission, world rig defaults, idle holds, recast cleanup, close-up projection and cached references cannot replace a requested endpoint. A new crop changes refresh scope. A camera reset releases it.
- Catalogue appearance, preset hats and clothes, generated palette, world rules, runtime styling, action prose and engine defaults supply only missing details. Never let an old picture pin a replaced garment or object attribute.
- Summary removal, automatic travel, sky reconciliation, scene lighting cleanup and visibility projection must preserve explicitly owned values. Never infer a reset from a continuation or an unusual combination.

## Invariants

1. **One lead.** The user directs a fictional performance. A recast replaces the lead, old anatomy, subject-specific motion and visual history. Carry explicit geometry and user-owned styling. Leave old scene props behind. An independently staged rival can exist in a world. Never render a second copy of the lead or retain the former lead as scenery.
2. **One planning pass.** A normal turn uses one director LLM call for all decisions and windows. Never add a second call for summarization, arbitration, translation of fields, a continuation or idle. Keep recovery separate from normal planning.
3. **One owner per fact.** The model supplies structured data. Code validates, merges, projects and selects conditioning. State describes the result. A transient path, an action, a vocal cue and a costume each have their own slot. Compose one compatible view.
4. **Latest applicable instruction wins.** Explicit user intent outranks compatible saved state, which outranks defaults. Compare actual field changes by revision. Preserve unrelated facts. Never let a later playback timestamp, repeated dialogue or a default refresh a stale instruction.
5. **Preserve continuity selectively.** Continue ordinary conversation from its actual parent. Break the old visual chain at least once for a recast or effective wardrobe edit. Show the new clothes in the prompt and leave room for them. Cosplay and mixed costumes are valid appearance edits without a cast change.
6. **Keep evidence honest.** Never invent a state change, parent, published segment, playback event or `clip_start`. Solve composition in direction and conditioning. Leave the render pipeline unchanged and never crop the image at publication to simulate a camera decision.
7. **Project language.** All project code, comments, documentation and commit messages are in English. Chinese is only for user-facing localized UI strings and chat reports to the user.

See [Project purpose](../PROJECT_PURPOSE.md) for the simulation context. The invariants are review requirements. The limitations below identify where the implementation relies on structured model output or narrow compatibility repairs.

## Field ownership

`director.STATE_FIELDS` is the allowed set inside `shot.json` at `fields`. Only `FIELDS` belongs in `shots[].changes`. A change supplies the complete replacement value. Omission preserves a compatible value and an empty string deletes it. Catalogue `initial_fields` seed a new shot once. Reloading does not restore deleted clothes.

- `WARDROBE` contains `eyewear`, `hat`, `outfit` and `accessories`.
- `ENVIRONMENT` contains `scene`, `lighting`, `style` and `color_grade`. Together with `WARDROBE` these form `STYLING_FIELDS`.
- `AMBIENCE` contains `time_of_day`, `weather`, `ambient_light` and `surroundings`. `FIELDS` combines `STYLING_FIELDS`, `pose`, `framing` and `AMBIENCE`.
- `WORLD_FIELDS`, cast identity and active-action keys and ownership metadata are managed separately.

### Durable fields

Each row persists within a session after successful publication until replaced or cleared. In the writer column, **edit** means a structured change applied by `director.plan`. **Carry** means subject-neutral content can survive `recast_fields`. **Close** describes ordinary `describe` output after `visible_fields`. A prompt can retain an item even when only part of it fits in frame.

| Field | Writer and scope | Recast | Close | Override, cleanup and exclusions |
| --- | --- | --- | --- | --- |
| `identity` | `cast_identity` from catalogue or guest, restored on load and commit | Replace | Keep | Only role selection changes the lead. Keep styling, set and camera out of identity and guest `visual`. |
| `eyewear` | Edit, glasses | Carry | Keep | Replace or clear here. Do not bake glasses into facial traits. |
| `hat` | Edit, headwear | Carry | Keep | Replace or clear here. A changed hat can strip a detachable trailing cap or hat from inherited `outfit`. |
| `outfit` | Edit, garments and costume | Carry | Keep | Supply the whole new outfit. Avoid duplicating dedicated slots or summoning a costume owner. |
| `accessories` | Edit, other worn items | Carry | Keep | Replace the collection or clear it. Exclude eyewear, hats and set props. |
| `scene` | Edit or world transition, place and local set details | Carry cleaned set | Omit if unowned | A different place clears unowned local lighting. An exact pose echo can be discarded. Exclude the actor and sky defaults. |
| `lighting` | Edit or transition, location fallback | Carry | Conditional | Explicit lighting remains visible alongside time, weather or ambient light. Sky changes clear unowned lighting. |
| `style` | Edit or transition, rendering medium | Carry | Keep | Change the medium independently of cast and palette. A non-live-action style suppresses stale live-action wording in projected set details. |
| `color_grade` | Edit or transition, palette | Carry | Keep | Keep time and weather out. Projection can remove contradictory defaults. |
| `pose` | Edit, static endpoint | Drop | Omit if unowned | Automatic travel and movement may clear unowned poses. An explicit replacement can clear an old pose. Do not freeze a moving subject. |
| `framing` | Grounded camera endpoint or local repair | Keep geometry | Controls crop | Persist the requested absolute composition even without a model path or inside a world. Keep movement in `camera`. |
| `time_of_day` | Edit, current world clock | Carry | Keep | Replace day with night or vice versa. Keep weather separate. |
| `weather` | Edit, sky and precipitation | Carry | Omit if unowned | Replace or stop precipitation. Trim conflicting unowned defaults by age. |
| `ambient_light` | Edit, explicit illumination in this world | Carry | Keep | Preserve deliberate combinations. Reconcile unowned defaults. Do not duplicate local lighting. |
| `surroundings` | Edit, persistent surrounding details | Carry | Omit if unowned | Independent of the saved home set. Project away obsolete sky cues. Exclude posture and choreography. |
| `active_action` | `apply_action`, one sustained slot | Drop | Face detail only | Replace with `ongoing` or `silence`, clear on `stop` or conflict. Keep camera and vocal delivery separate. |
| `active_action_silent` | `apply_action`, latched silence | Drop | Audio control | Set by `silence`, clear with the slot. A quiet transition does not latch it. |
| `active_full_body` | `plan`, sustained movement needs space | Drop | Space hint | Yields to `user_framing`. Only true with an active action. Clear with its action. Never latch a one-off just because it needs room. |
| `user_framing` | Grounded explicit endpoint | Carry | Controls crop | True only with nonempty framing. An explicit camera reset releases the override. Legacy records lack this flag. |
| `user_fields` | Owned fields from accepted changes and sustained action | Carry applicable keys | Keep | Preserve explicit absences too. An unmarked proposal cannot reintroduce a deleted hat. |
| `attributes` | Object properties keyed by target and property, with a lifetime in `scope` | Drop `scene_prop` | Keep visible values | Empty releases one property. Absence clears the target from the visual description. The previous modifier is matching metadata. |
| `world` | `transition`, active setting name | Keep | World rig | Enter or replace on travel, remove on exit. Use a cast-neutral name. It is copied as supplied on recast. |
| `world_title` | Optional source title from `decode` when it differs from the English name | Keep | Hidden | Use only for matching a repeated localized destination. Replace on entry and remove on exit. |
| `world_rules` | `transition`, setting physics and reactions | Replace matched old terms with `the lead` | Director only | Remove on exit. Never replay a script as current action. |
| `camera_mode` | `transition` and `resolve_view`, world geometry | Repair matched old targets | World rig | Widen incompatible defaults only without user framing. Remove on exit. Exclude medium, costume and lighting. |
| `world_return` | `transition`, home `ENVIRONMENT` snapshot | Clean carried values | Hidden | Preserve original home across world switches, restore on exit. Never snapshot cast, wardrobe, action, scene prop attributes or global ambience here. Clean inherited prop references before storing or restoring the home set. |

Outside a world, a full reset retains identity, ambience and user framing before new edits. Reset the camera separately to release the crop. `world_direction` collapses exit and style to one shot while retaining explicit edits, attributes and ambience. Exit uses `CHAT_CAMERA` only if no home or newly requested framing exists.

### World entry and environment persistence

Treat `enter` and `enter_goal` as a new setting even when the requested title is already active. This covers the first entry from chat, switching between worlds and deliberately entering the same game, anime or film again. A mention, a style reference, an ordinary change of place or an in-world mission leaves the current world active.

1. For a direct named arrival, `prepare` sends the current cast, clothes and world name with the requested title. It omits the old local state and recent conversation from this planning context. Use the same director pass to stage a recognizable location with its own rules, camera, art direction, light and palette.
2. Retire local props before saving the cleaned home set. Keep the original hidden `world_return` across switches. Release both values and ownership for scene, surroundings, weather, time, ambient and local light, style, palette, pose, sustained motion, silence, full-body hints and framing. Remove legacy posture and stance attributes too. Install the destination before resolving the first action.
3. Preserve identity, compatible costume or cosplay, character traits and persistent effects. Apply new `explicit_fields`, attributes, `user_action` and a grounded crop in the destination. For example, entering a game in a jacket at medium distance retains both the jacket and the requested crop. Otherwise use the world rig. A newly requested prop starts a new local lifetime.
4. The first arrival shot has `reset=true` and scene intent even if the effective values repeat. Start a fresh visual chain. Continue subsequent windows, idle and dialogue from the new state. Preserve the first-entry budget and mission beats. Merge excess shots of a plain switch into the first window, carrying directed changes forward.
5. If the director misses a direct named arrival, `arrival_title` and `recover_arrival` can repair narrow English and Chinese forms locally. Reuse the saved source title to identify a translated repeat. The legacy Star Wars alias also works without metadata. Unknown translations and ambiguous wording still depend on the structured decision. Keep transcript formatting and explicit speech intact.

### Scene props vs character attributes

The joint director response assigns `attributes[].scope` in the same shot as the edit. Constrained generation requires the enum. Use a stable English target across changes. Only return edits directed by the current instruction. Repeating the entire saved list would incorrectly authorize props in the destination.

| Scope | Owner and examples | Lifetime |
| --- | --- | --- |
| `scene_prop` | Local objects such as a handheld microphone, calligraphy brush, teacup or piano. Holding one does not make it wardrobe. | Same set, including conversation, camera moves, idle and splits. Retire before a changed or cleared scene, reset, world entry, switch, exit or recast. |
| `character` | Body and wearable details such as hair, glasses, rings and clothing. Use dedicated wardrobe slots for complete replacements. | Follow compatible styling across travel and recast. Existing garment removal and full reset rules still apply. |
| `persistent` | An ongoing effect such as the user-directed color of flames. | Keep across compatible changes until edited or released. |

Old recordings can omit scope. `scoped_attribute` uses known nouns and properties such as held or worn. Unknown legacy properties keep their previous lifetime. Load classifies in memory after recovering field ages. Only normal successful publication writes a successor. Keep prop names out of accessories and framing. Local cleanup recognizes common legacy phrases and exact targets, with no general paraphrase or coreference resolution.

### Turn and window data

| Input or derived data | Owner and lifetime | Contract |
| --- | --- | --- |
| `role`, `language`, `world.op`, `requested_seconds`, `shots` | `conversation.SCHEMA`, one plan | Select cast, language, travel and timing. `role.target` selects `keep`, a catalogue ID or `guest`. A guest supplies `name`, `persona`, `identity` and `visual`. |
| `reply`, `vocal`, `sound` | Model, then `decode` and `latent.request` | Spoken text or lyrics, delivery and cutscene sound respectively. Preserve vocal mode on lyric splits. Never put movement in lyrics to direct the body. |
| `action_mode`, `action_name`, `action`, `conflicts_active`, `user_action` | Model decision, then `stage_action` and `apply_action` | `keep` inherits, `once` adds a beat, `ongoing` replaces, `silence` latches closed lips, `stop` clears. A conflicting beat displaces the held action. `user_action` distinguishes explicit travel instructions from automatic staging. |
| `camera`, `camera_source` | Model, then `ground_camera` and `resolve_view` | One path for this window and its evidence in the latest instruction. Only the resolved endpoint can persist. |
| `summary.full_body`, `summary.omit_camera`, `summary.remove` | Same shot response, consumed locally | Space requirement, incompatible path removal and exact older fragments to remove. No replacement prose. |
| `explicit_fields`, `attributes` | Same shot, before summary | Mark requested deltas and object properties. Each attribute has an English target, property, value, previous modifier and scope. Use empty arrays when absent. |
| `changes`, `reset` | Model input to `plan` | Typed deltas and reset request. Do not write derived state keys through `changes`. |
| `fields`, `edits`, `changed`, `full_body` | `plan` result for the worker | Resulting snapshot, effective edits including removals, source invalidation and shot space requirement. Pose and framing alone do not set `changed`. A reset or transition does. |

## One plan from input to publication

1. **Read the committed parent.** `conversation.prepare` captures `s.revision` and `director.load(s)`. Context includes the projected current fields, `field_versions`, cast, persona, current language, runtime prompt, latest user input and up to four recent history entries when versions match. Timing and entry budgets constrain the same plan.
2. **Plan once.** `conversation.call` obtains the structured response. `FirstSegment` can release a private first part from the stream. The completed plan must agree with that part. A whole-command `quoted_song` shortcut can avoid the call. Existing provider fallback and a bounded repair attempt can cause extra requests on failure. Never spend those retries on routine arbitration.
3. **Validate and bind.** `normalize_model_plan` normalizes protocol names, booleans, changes and motion. Validate role, language, world and shot shape. Visual text must be printable ASCII English without angle brackets or vertical bars. Dialogue stays in its chosen language. Select the effective role before applying edits. A recast clears the provisional tail.
4. **Decode sequentially.** `decode` cleans echoed recast edits, recovers simple environment declarations, grounds camera requests and binds explicit crops and resolves travel. `plan` works on a copy, stages travel, applies action and changes, processes the same-shot summary, reconciles the sky, resolves movement and framing, then checks effective wardrobe edits. Each shot feeds the next with updated field ages.
5. **Split without replay.** `dialogue.split` creates windows. The first takes the shot. `dialogue.continuation` copies its resulting fields with `keep`, empty action, camera and edits, and no reset. A separately directed next shot still has its own changes. `decode` calls `latent.request` for local assembly checks without a reference. Inspect the worker's actual request for conditioning.
6. **Compose and condition.** `native_worker.worker` selects the parent. `latent.request` calls `director.screen_direction` for the view, movement and lead. `performance` removes legacy locks and stray delivery cues. `describe` projects visible details on a copy. `orient_prompt` uses output geometry. The final cue omits automatic realism and fluid motion for explicit movement, pose, style or object attributes. Sound, `vocal_cue` and the transcript complete the window. `handoff.condition` may then replace picture conditioning.
7. **Publish and commit.** Stale work must lose on revision or version mismatch. At successful publication `director.commit` checks the prior version, sets cast identity, advances the version and atomically writes `shot.json` with the new tail. A completed recast clears old history and anchor references. `prompt_info` records the actual segment's prompt and state. Only the player reports playback.

### Consumers of the resolved state

| Path | Reuse | Do not replay |
| --- | --- | --- |
| Dialogue head and split continuation | Effective cast, fields, active motion and compatible parent | A split never repeats the first beat, camera path or wardrobe cut. |
| Idle | `idle_cue` and `idle_request` rebuild from committed fields. Continuing idle omits unowned scene, pose and surroundings, keeps clothing and follows held motion or quiet natural movement. | Never re-stage the room, reset to a catalogue crop or repeat the last gesture. Initial catalogue beats are a separate case. |
| World and mission | `worldcam.framing` supplies the fallback axis when there is no explicit endpoint. `movement` translates a compatible path. `stage_action` protects held motion from incidental travel. | No ordinary camera lock, automatic replacement of a held action or world rules read as choreography. |
| Re-anchor | `refresh.plan` works on the selected latent lineage and existing request. | No independent director, new camera or history lookup for a nicer frame. |
| Singing | `vocal_cue` handles `sing`, `aria` or `folk`. The same visual composer handles motion. | No persistent singing in `active_action` and no vocal cue on silent or effects-only windows. |

## Conflict decisions

**Resolve intent first, then check visibility.** A newer instruction can replace an old action. A requested crop controls how much of a continuing action is visible. A new close-up alone does not stop a dance.

`s.revision` identifies live work that can be superseded. `shot.json.version` orders committed snapshots. `field_versions` records the last real change for each surviving field except `world_return`. `next_versions` does not advance unchanged values. For old records `legacy_versions` dates only matching values across contiguous published snapshots. Unknown ages default to zero. There is no general wall-clock or arbitrary free-text conflict solver.

| Conflict | Decision | Check in the result |
| --- | --- | --- |
| New explicit value vs inherited value or default | Apply the replacement or deletion in the owning field. Preserve compatible neighbors. | A removed hat stays removed on reload. A repeated value alone produces no wardrobe cut. |
| New fact contradicts an older phrase elsewhere | `summarize` accepts a unique exact fragment with a strictly newer, present winner. Protect current edits and framing. A transient action or camera may trim only pose. | Never rewrite prose, erase a whole wardrobe slot, scene or style via summary, or treat a tie as permission. Use an explicit edit for removal. |
| Night vs sunshine, rain vs moonlight | Preserve explicit combinations, including impossible ones. For defaults `reconcile_sky` prefers the newest recognizable condition. Stored ties prefer `time_of_day`, then `weather`, then `ambient_light`. Within malformed same-shot sky changes, later explicit entries get priority, including reaffirmations. | Preserve compatible rain at night. Remove opposite light, trim stale time from weather and suppress obsolete set defaults in `visible_fields`. |
| Old prop vs new set, world or lead | After filtering rejected edits and pose echoes, expire the previous scene props before merging destination attributes. Remove inherited prop clauses from the home set, motion, clothing and framing. Preserve compatible action and crop. | A style-only change or identical scene keeps a held prop. A fresh positive destination edit can add it back. |
| Negative presence vs old visible details | Treat `held=no`, `present=no` and analogous absence values as removal cues. Suppress the target and its old modifiers. | Check the projected director state, visual text, next window and idle. Never print a negative object label. |
| New location vs existing action | Change `scene` and clear stale local lighting. Ordinary movement within a world preserves held motion. Entry clears it before new staging. Use `user_action` for an explicit concurrent change. | A seated pose echoed into the same scene must not create a new set. |
| Static pose vs movement | `resolve_view` removes incompatible unowned static blocking. An explicit landing after a standalone one-off can persist while `screen_direction` omits it during the movement. | No simultaneous frozen pose and running. Check both the beat and its successor. |
| Tight crop vs full-body action or stance | Keep a requested medium shot or close-up during dancing. Only unowned crops can widen automatically to `FULL_VIEW`. | Verify the saved endpoint, head, successor and idle. No `FOLLOW_BODY` under an explicit crop. |
| Camera path vs endpoint | Ground ordinary movement in the current turn. `camera_target` examines the destination. Drop a contradictory path, honor a compatible pullback and supply the endpoint only when needed. In v2 place it before the path. | One path or one continuation cue. Never stack a fixed lock with a zoom. |
| Effective wardrobe edit vs tight crop | Keep explicit framing. Outside worlds replace an unowned close or head-only endpoint with `WARDROBE_VIEW` and discard incompatible inward moves. Preserve adequate medium or full views. | With no endpoint or path, add the waist-up cue for this shot only. A later close view still describes all four wardrobe slots. |
| Ordinary view vs world rig | Explicit framing supersedes world geometry. Otherwise fixed rigs suppress camera moves. Moving leads can relax the rendered lock. Side views preserve profile and scale, rear views follow actual movement. | Never stack chat framing on the rig or store temporary tracking as the home view. |
| Old picture vs new appearance | Effective wardrobe edits take priority over every old image source. A recast severs the former cast's chain. | Verify the submitted request as well as the saved fields. The following ordinary turn should use the new parent. |

## H3 prompt syntax and version selection

Explicit user instructions still win. Resolve edits, remove stale objects, project the current lead and select the real parent before interpreting any reference label. The formatter does no planning. The normal director pass supplies optional audio and timing data with the rest of the shot.

**Prompt version** lives in generation settings on both pages. The server persists `debug.prompt_version` and updates open sessions. Missing values and Reset select `v1`. The UI omits a default value on save. The next request takes the new setting. A queued or playing clip keeps its original text. A turn already planned cannot acquire new timing information until the next director pass. Keep this selector out of Tela options.

- **v1** preserves legacy prose, including its camera phrasing, world sound cue and transcript tags.
- **v2** writes English sections in `app/h3_prompt.py`. It keeps the original spoken language, user-owned styling and the one-lead rule. When a path needs an endpoint, put the target before the path. Never append a second final composition in v2.

### Base and reference text

For text starts, ordinary worlds and latent continuation, use this order inside each window.

```text
integrated_multimodal_description: [Shot 1] A medium shot frames the lead by a rain-streaked window. The person (S1) speaks in English: <d>[English] It's raining.</d>
[Shot 2] At 00:02.500, the shot cuts to a close-up.

overall_soundscape: Rain taps the glass.

non_diegetic_music: N/A
```

For a single take omit the second line. The first shot has no timestamp. Preserve each exact transcript, including `<d>[Chinese] ...</d>`. The same voice keeps `(S1)` for speech and singing across windows. The H3 convention also permits `(S2)` for another voice. This director has one transcript and one lead per spoken window. Do not invent extra voices. Describe ambience, physical effects and nonverbal sounds in one to four short English sentences. Keep words and lyrics out of the sound fields. Use `music` only for a requested audience-only score. The default score and both fields on silent renders are `N/A`. Effects-only world shots keep generated audio without dialogue.

When the payload contains an actual reference, emit these six sections in order.

| Section | Contents |
| --- | --- |
| `subject_definitions` | Bind the lead to `<Picture 1>` through `<Subject 1>`, or identify the real frame, layout or video. |
| `summary` | Name the task in brackets and describe how the reference relates to the result. This is independent of the director's internal cleanup summary. |
| `retention_analysis` | Explain what carries over. A layout supplies geometry only. A first frame pins the opening. |
| `detailed_description` | Use the same shot timeline and dialogue syntax as the base description. |
| `overall_soundscape` | Apply the same physical sound rules. |
| `non_diegetic_music` | Use the requested score or `N/A`. |

### Time, handoff and reuse

Only an explicitly directed in-window cut uses `cuts[]` with an integer `at_ms` and short geometric `view`. Ground `camera_source` in the current instruction. Keep the opening view separate from the final crop that successors inherit. A state change, handoff boundary, continuous pan or zoom alone never schedules a cut. Time starts at zero in each independently conditioned window. Accept entries in supplied order only when later than the last accepted cut and strictly before the visible end. Format minutes, seconds and milliseconds as `MM:SS.mmm`. Skip invalid times without sorting or clamping. Count published frames, excluding a frozen prefix and respecting any shorter world entry budget.

| Path | Text and conditioning |
| --- | --- |
| Speech, split and song | The worker submits one request per segment. Split successors carry voice mode and an explicit score without replaying the original cut list. The standalone multi-window API joins complete sections with literal ` || `. Keep 124 frames initially and 102 fresh frames per extra window. DWD stays single-window. |
| Recast and wardrobe | Reuse only the eligible new portrait or start from text. An effective wardrobe change still drops the previous picture and history. |
| World and idle | Retain the world rig unless user framing supersedes it. A verified layout uses weak reference guidance. Idle starts from the actual frame when present and rebinds the text when history replaces it. |
| History and redraw | Video continuation uses `<Video 1>`. Latent history, near/root refresh and re-anchor data do not create media labels. Keep the existing canvas, audio and frame controls. |

Image and latent idle keys include the formatted payload and a v2 policy suffix. The published-child shortcut rebuilds the expected prompt for the current version. The settings viewer shows the selected clip's full `director_prompt.prompt`, version and syntax. Its state snapshot is separate. For transport details compare the request log with the recorded conditioning summary. Switching to v1 affects future requests without rewriting history or clearing the actual parent.

## References, tails and anchors

A **tail** is the endpoint of a particular rendered parent. `refs` supplies visual guidance, `first_frame` pins an opening image, and `_context` identifies continuation history. These are separate controls. A prompt cut can change composition without severing history. In `native_worker.worker`, a source cut is `changing` or `shot.reset` or `shot.changed`. Motion, a camera move or a new crop can be directed without a source cut.

| Situation | Picture and first frame | History and next parent |
| --- | --- | --- |
| Ordinary dialogue or split, no cut | Start from the selected tail. An undirected image continuation can use both `refs` and `first_frame`. With no suitable image, an ordinary catalogue character may use its portrait as a reference. | Prefer the approved reply parent or version-matched idle anchor over the recorded tail when applicable. Valid latent history replaces both image inputs. |
| Pose, action or ordinary camera only | Keep a compatible parent reference. In ordinary image mode a directed window skips `first_frame`. DWD uses it for non-cut ordinary shots with an anchor. | Keep eligible context. For unowned crops `HOLD_VIEW` preserves actual composition and `FOLLOW_BODY` allows motion. An explicit path or new endpoint supersedes the hold. |
| Recast | Clear the old tail and bypass old idle and reply anchors. No old first frame. A new catalogue portrait is eligible outside worlds unless wardrobe changed. A guest without an image starts from text. | No previous cast context. Publish the new lead before continuing from its tail. |
| Effective wardrobe or object attribute edit, including removal | Text start. No `refs`, `first_frame`, `<Picture 1>`, old portrait or side-layout image, even in a world. | No old latent or video history. Resume from the new output. Repeating an unchanged value does not repair an already contaminated parent. |
| Other ordinary set or style cut | No old first frame. In latent mode a same-cast, non-reset cut with retained framing, no new crop and no camera may reuse the displayed image for composition. Otherwise catalogue fallback may apply. | No old context on a source cut. Never extend this exception to a wardrobe edit. |
| Ordinary idle | `resolve_anchor` selects the validated direct idle parent or current speech tail. Initial idle can use a catalogue motion endpoint. `idle_request` starts with both image inputs. | Continue from that parent's own sidecar when enabled. Skip invalid or stale children. Do not reconstruct a different composition from saved prose. |
| World entry, continuation and exit | No ordinary portrait or image lock in a world. Entry starts from text. A verified same-world side-view style cut may use a layout-only picture. Exit returns to ordinary selection on a reset. | For a disk parent `worldcam.trusted` checks latent kind, size and world scope. Untrusted speech history starts fresh. Idle with a missing required parent skips. |
| Re-anchor or redraw | No extra picture or first frame. Keep the direct latent prefix. | `refresh.plan` may add verified root or near history in the same motion scope. `refresh.commit` records the successful lineage and consumes an applied redraw ticket. |

### Conditioning checks

- `handoff.mode` supports `off`, `latent` and `video`. DWD uses `off`. `handoff._continue` removes `first_frame`. Latent continuation removes image refs and rewrites the picture cue. Video continuation uses a video ref and replaces a picture token with `<Video 1>`.
- `handoff.condition` checks marker, mode, digest and geometry. A legacy parent without marker or sidecar can bootstrap. A mismatched size can bootstrap from a fitted ordinary image. Incomplete or corrupt history must not trigger a search for older footage. A speculative `handoff.candidate` is usable only along its pending parent's successful publication path.
- `worldcam.edit_layout` accepts a limited set of edits internally. The worker excludes all effective wardrobe edits before calling it. Check both layers before changing either one.
- `handoff.plan_anchor` uses the optional session reference keyed by the selected context. `refresh.scope` includes cast, wardrobe, set and camera policy but excludes pose and action keys. `motion_scope` adds sustained action, silence and full-body status when active. `refresh.active` also checks latent mode, enabled state, size, steps, denoise and sigmas. Never force a refresh across a failed scope or digest check.
- A contaminated published tail is historical evidence. Never backtrack through events to find a cleaner image, patch a prior clip or fabricate a playback acknowledgement. Start a clean chain on a real change. Text conditioning can still drift in fine facial details.

## Worked decisions

The examples show English intent and selected fields or prompt excerpts. They are partial records, not complete schema submissions.

### Recast a squirrel as Zhao Benshan

Start with `identity` set to `a red squirrel`, `pose` set to `Paws on the desk.` and a held tail flick. The stored framing reads `Tight frontal close-up, the squirrel's face fills the frame from ears to chin.`

1. Select the new guest with `identity` set to `Zhao Benshan, Chinese comedian and actor` and physical traits in `visual`.
2. `recast_fields` keeps neutral set and wardrobe, removes old pose and active keys, and extracts `Tight frontal close-up.` via `recast_view`. `recast_edits` checks every incoming shot for echoed changes, camera targets and action text.
3. Check the head, continuation and idle. Each should describe one current lead with no squirrel, paws, fur or tail. Check the old image is absent too. Matching known terms is limited. Inspect free text and `world_return` even when the top-level identity is correct.

### Change a robe and cap, then talk

From an unowned face close-up, request a bright red robe and a green cap. The relevant change list is

```json
[
  {"field": "outfit", "value": "Wearing a bright red wide-sleeved robe with a dark sash."},
  {"field": "hat", "value": "Wearing a bright green cloth cap."}
]
```

Expect `Waist-up shot with ample headroom, the entire head and upper body clearly visible.` plus both clothing descriptions and one lead. Inspect the request for a text start. On the next ordinary reply expect the new tail, both descriptions and no second wardrobe cut. Clearing `hat` with an empty string is another effective edit if the cap exists.

When changing only the hat, `_OUTFIT_HAT` can remove an inherited suffix such as `and a simple cloth cap`. It does not parse arbitrary costume prose or rewrite a newly edited outfit. For lower-body clothing request sufficient framing explicitly. Waist-up alone cannot show shoes.

### Mix costume references

For "Keep this actor in a detective's coat and a space pilot's helmet", use `role.target` of `keep`, `outfit` for the coat and `hat` for the helmet. Describe the garments. Keep both costume owners out of cast, scene and camera. Apply the same visibility and text-start checks as for the robe.

### Move from night to day

At version 12 set `time_of_day` to `Nighttime`. At 13 ordinary dialogue retains the value and its field age of 12. At 14 set it to `Daytime`. Remove conflicting default moonlight and retain compatible rain. Verify the new sky on the next wide shot. A later world entry releases that sky. A close-up can omit unowned weather without deleting it. `recover_environment` only fills missing or empty values for recognized standalone declarations. Complex input stays with the structured planner.

### Enter Star Wars twice

In session `cde8f55959ca`, the request at 1499 moved from Assassin's Creed to Star Wars. The original first response specified a rain-slicked landing platform on Coruscant. Old user-owned rooftop scenery, parkour, selfie styling, coastal sunlight and backstage light had displaced the destination. Use the platform and world rig for 1499. At 1500 add the leather jacket while keeping the new set. At 1501 a repeated arrival must produce another scene cut even if the director returns `keep`. The local fallback stages a starship hangar and retains the jacket. Check the visual description, sound and transcript separately. A replay that inserts an old recorded line verbatim still contains its words.

### Rotate the output

For `640x384` expect `Horizontal landscape video, 5:3.` For `384x640` expect `Vertical portrait video, 3:5.` `orientation.orient_prompt` manages one cue per visual window and leaves text after `<d>` alone. Square output or `H3_ORIENTATION_PROMPT=0` omits the cue. Never store orientation in `framing` or infer it from a portrait subject.

### Dance at medium distance

Start with `active_action` set to dancing, `active_full_body` true and an automatic full-body view. For “Switch the camera to medium distance” write `framing` as `Medium shot.` and set `user_framing` true. The head may say `The camera reframes the lead. Final composition: Medium shot.` Feet may leave the frame. The next split, idle and re-anchor retain `Medium shot.` without replaying the move. Check the framing change in `field_versions` at publication.

For “Zoom in” use a close-up and show head and shoulder motion. For “Pull back” write a wide endpoint. Without an explicit camera choice, continuing dance still widens an inherited tight crop and follows the moving figure. A camera reset restores that automatic behavior.

### Leave the microphone behind

For “Hold the silver handheld microphone on stage” supply the following attribute.

```json
{"attributes":[{"target":"silver handheld microphone","property":"held","value":"yes","previous":"","scope":"scene_prop"}]}
```

A camera move keeps “Holding the silver handheld microphone.” For “Go to the study and sit at the piano” replace `scene`, mark it in `explicit_fields`, set the requested pose and send `attributes: []`. Keep earrings and the requested crop. Check that the microphone is absent from the state, visual prompt, idle and subsequent world return. For “Take the microphone into the study” include the positive attribute in the destination shot. For “Put the microphone away” in the same room use `held` with value `no` and previous `yes`. Remove stale holding prose and leave the piano visible.

### Green flames beside a red door

Suppose a world normally summons red flames. For “Make the flames green” supply the following in the same shot and use green in every affected scene or action description.

```json
{"attributes":[{"target":"flames","property":"color","value":"green","previous":"red","scope":"persistent"}]}
```

Check the prompt for green flames and the unchanged red door. No old red flames should remain in the motion, set or character description. Continue through idle and reload. A later blue request replaces green for flames only. Replace complete wardrobe or environment fields in `changes` and name those keys in `explicit_fields`.

Local repair recognizes a limited set of direct camera commands and simple English object modifiers. It cannot infer arbitrary missing translations, synonyms or the intended referent of ambiguous prose. Supply stable targets, complete field replacements and explicit property releases in the original response. Legacy recordings without provenance rely on their deltas and camera evidence. Do not infer user ownership from the age of a saved full-body view.

### Sing over movement

For "Sing this line while continuing the dance", use `vocal` of `sing`, lyrics in `reply` and `action_mode` of `keep`. For a new one-beat wave use `once` with `conflicts_active` false if compatible. Each lyric window retains delivery and the dance. Only the first gets the wave. The next spoken reply drops singing unless newly requested.

## Change checklist

Before editing, trace one instruction through the owner, resulting state, final prompt, conditioning and published successor. Update this guide with any intentional contract change.

- [ ] Does each explicit field or property win over cleanup and defaults? Check green flames beside a red door, impossible weather, a changed hat, and a dancing lead at medium distance through reload and idle.
- [ ] Does a valid ordinary turn still make one director call? Check streaming, local shortcuts, split lines and existing recovery separately.
- [ ] Is each fact owned once? Check schema, normalization, validation, load, initial values, reset, deletion and version aging.
- [ ] Does recasting clean carried prose, home snapshot, incoming edits, transient motion, camera and old references? Test repeated casts and a mixed costume.
- [ ] Do compatible instructions survive? Test night to day, rain, scene change, world entry and exit, full-body movement, stopping and a landing pose.
- [ ] Does each path emit one camera decision and the right visible wardrobe? Inspect speech head, split, idle, world, re-anchor and song in both orientations.
- [ ] Does a real appearance edit sever every old source exactly where necessary? Test addition, replacement, deletion, repeated values, a new image parent and a new latent parent.
- [ ] Can old cache entries still match after a semantic change? Review `idle.IDLE_POLICY`, `latent_key`, image cache inputs, `refresh.CHAT_CAMERA_VERSION`, `refresh.WORLD_CAMERA`, `scope` and `motion_scope`. Bump the affected policy when identical inputs could select incompatible old output.
- [ ] Are cancellation, stale versions, pending children and failed publication unable to promote the wrong parent? Verify playback evidence independently.
- [ ] Add focused offline regressions for both the changed window and its successor. Inspect request payloads as well as state. Do not claim pixel quality from a mocked render.

### Regression traps and evidence

| Symptom | Inspect first | Avoid |
| --- | --- | --- |
| Two leads after a recast | `recast_fields`, `recast_view`, `recast_edits`, guest traits and old anchors | Assuming a key whitelist sanitizes free text. The current repairs match specific terms and geometry. |
| Clothes saved but missing from the prompt | `describe` close projection and `idle_cue` | Reintroducing the former filter that dropped outfit and accessories. |
| Correct prompt but old clothes remain | Worker wardrobe branch, `refs`, `first_frame`, `_context` and world layout | Letting the old picture or default portrait lock the costume. A repeated value is a no-op. |
| Camera freezes or drifts | `performance`, `resolve_view`, `screen_direction`, `worldcam.framing` and actual idle parent | Adding independent framing locks to dialogue, song, idle or cached prompts. |
| Sky reverts on a later shot | `field_versions`, `reconcile_sky`, projected scene and home restoration | Dating every field on every window or saving a close projection as the complete state. |

For a disputed segment, match session, sequence, revision and `shot_version`. Compare `segment.director_prompt.state` with `segment.director_prompt.prompt` and the corresponding `.request.json` produced through `handoff.request_log`. Check `handoff_input` when present. A later `shot.json` can describe another shot. A queued clip or server commit cannot establish `clip_start`.

## Appendix

### Source and regression index

Paths below are relative to the repository root. Test names identify review targets, with no implication that they ran during documentation work.

| Source | Start here | Offline regression targets under `scripts/` |
| --- | --- | --- |
| [app/conversation.py](../app/conversation.py) | `SCHEMA`, `prepare`, `FirstSegment`, `decode`, `world_direction`, `ground_camera` | `test_camera_priority.py`, `test_first_segment.py`, `test_prompt_authority.py` |
| [app/director.py](../app/director.py) and [app/identity.py](../app/identity.py) | `load`, `recast_fields`, `plan`, `summarize`, `resolve_view`, `visible_fields`, `screen_direction`, `commit`, `stable_traits` | `test_director_state.py`, `test_recast_subject.py`, `test_prompt_authority.py`, `test_prop_scope.py` |
| [app/dialogue.py](../app/dialogue.py) and [app/latent.py](../app/latent.py) | `continuation`, `request`, `vocal_cue`, `validate` | `test_singing.py` |
| [app/native_worker.py](../app/native_worker.py) and [app/handoff.py](../app/handoff.py) | `worker` and its nested `render`, `condition`, `candidate`, `plan_anchor`, `remember_anchor` | `test_continuity_policy.py`, `test_dwd.py` |
| [app/idle.py](../app/idle.py) | `resolve_anchor`, `screen_tail`, `idle_cue`, `idle_request`, `published_child` | `test_idle_framing.py`, `test_idle_prefetch.py` |
| [app/worldcam.py](../app/worldcam.py) | `trusted`, `framing`, `movement`, `edit_layout` | `test_world_state.py`, `test_world_reset.py`, `test_world_continuity.py` |
| [app/refresh.py](../app/refresh.py) | `scope`, `motion_scope`, `plan`, `commit` | `test_reanchor.py` |
| [app/orientation.py](../app/orientation.py) | `orientation_phrase`, `orient_prompt` | `test_orientation.py` |
| [static/player.js](../static/player.js) and [static/app.js](../static/app.js) | Playback emission and observation of `clip_start` | Compare real playback events with published segment IDs. |

Historical notes on [director state](director-state.md), [wardrobe](wardrobe.md) and [world state](world-state.md) describe earlier work. Check current source and regressions before reusing older behavior.

### Glossary

- **Turn** means one user instruction and its plan. A **shot** is a directed unit within that plan. A **window** is a generation interval. One shot can span several windows.
- **Projection** means a temporary selection of visible details. **Endpoint** means the intended final crop or pose. The displayed parent supplies the actual composition on continuation.
- **Effective edit** means a real change after reconciliation, including deletion of an existing value.
- **Bootstrap** starts a chain without prior handoff history. It can use a picture when eligible. A **text start** also excludes picture guidance.
- **Scope** identifies compatible state for reuse. **Lineage** records which parent produced a child. **Re-anchor** supplements an eligible latent continuation with verified earlier detail from that lineage.
