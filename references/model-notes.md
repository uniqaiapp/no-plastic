# Model notes

How the same brief is delivered to each model family. These are our observations as of Nov 2026, not measurements. Results vary by version and settings. Corrections with a reproducing prompt are welcome as issues.

## Summary

| Model | Negative field | Prompt style that works | Where the plastic comes from |
|---|---|---|---|
| Flux (dev / pro, Kontext for edits) | none in most pipelines; "no X" inside the sentence is understood | natural sentences, the full eight-field brief | over-clean skin and symmetric faces when the prompt has no texture sentence; "cinematic" vocabulary |
| Nano Banana (Gemini image) | none; conversational | natural sentences; edits as instructions on the uploaded image | enhancer-style smoothing on edits unless told "natural skin texture, no plastic smoothing" |
| Midjourney (v6 and later) | `--no a, b` | shorter sentences; `--style raw` keeps it photographic; lower `--stylize` | the house "MJ look" (glow, symmetry, painterly skin) at default stylize |
| SDXL and fine-tunes | separate negative prompt, weights `(x:1.2)` | the brief fits in about 77 tokens if the subject/light/texture sentences come first | tag soup and the "masterpiece, best quality" ritual; over-weighted `flawless skin` |

## Flux

- Write the brief as prose. Flux reads full sentences well and keyword lists poorly.
- Negatives: most common Flux pipelines have no separate negative prompt field. Put the avoidances in the last sentence as short clauses: `no retouched plastic look, not over-processed, not a render`. Long negative lists tend to be ignored.
- Texture must be asked for. Without `natural skin texture with visible pores` Flux returns smooth, well-lit, symmetric faces by default.
- Guidance: in our experience lower guidance values keep skin more natural, and high guidance pushes toward saturated, over-defined images. Treat the pipeline default as the ceiling, not the floor.
- Edits (Kontext): one change per prompt, plus the four locks (identity, framing, realism, scope; templates in [edit-prompts.md](edit-prompts.md)). Listing what must stay unchanged by name is the safest wording. See the [outfit change example](../examples/06-edit-outfit).

## Nano Banana (Gemini image models)

- Conversational: you can say `Turn this selfie into a business headshot...` and refer to "the man", "her hair", "the background" directly. The templates in [edit-prompts.md](edit-prompts.md) were written for this model. See the [selfie to headshot example](../examples/09-edit-selfie-to-headshot).
- Identity is strong on edits; the drift to watch is skin smoothing and exposure "correction". The sentence `natural skin texture with no plastic smoothing` fixes most of it.
- No negative field. "No X" inside a sentence works; a trailing list does not.
- Ask for the aspect you need explicitly, for example `portrait 4:5 frame, subject centred`, because the crop is part of the composition field.
- Text, logos and brand marks: say `no text, no logos` in the prompt; it is one of the few negatives worth keeping.

## Midjourney

- Add `--style raw` for anything meant to look like a photograph; the default style layer is where the glow and the painterly skin come from.
- Lower `--stylize` (for example `--s 50`) keeps the brief in charge; the default adds "MJ aesthetic".
- `--no smooth skin, airbrushed, render, text` is honoured but short lists work better than long ones.
- Keep the prose but trim it: Midjourney weights early words more, so subject and light go first, era and negatives last.
- Aspect goes in `--ar 4:5`; do not also write "vertical frame" in the prose, pick one.
- The linter strips `--ar`, `--style`, `--s` before scoring and treats `--no` as the negative part.

## SDXL and fine-tunes (Juggernaut, RealVis, etc.)

- The brief fits: subject, framing, camera, light, texture sentences first, era and palette after. The text encoder reads about 77 tokens at a time, so later words often carry less weight. As a rule of thumb, put the important sentences in roughly the first 50-60 words.
- Negative prompt: `smooth skin, airbrushed, doll-like, symmetrical face, render, 3d, text, logo`. Drop the inherited ritual (`bad anatomy, extra fingers, worst quality, watermark...`): it was written for SD1.5 and in our experience spends tokens without moving an SDXL result.
- Do not weight `(flawless skin:1.2)`; that is the plastic look with a multiplier. If you weight anything, weight the texture: `(natural skin texture, visible pores:1.1)`.
- Tag soup (`portrait, woman, 25yo, freckles, bokeh, 85mm`) still works on SDXL but reads as "render" to the model's photo priors; sentences get you closer to the photographic manifold. The [SDXL tag-soup example](../examples/05-tag-soup-sdxl) shows the rewrite.
- Upscalers and face-restoration passes (GFPGAN, CodeFormer at high fidelity weight) add their own plastic; run them at low strength or not at all on portraits that already have texture.

## Upscaling and enhancement (any model)

Enhancers were trained on "before: noisy, after: smooth". Every enhance prompt needs the realism clause from [edit-prompts.md](edit-prompts.md) (`the same photo taken with a much better camera, natural and not over-processed`), and the review step should compare skin at 100 % before and after. If the after has fewer pores than the before, it is not enhanced, it is retouched. See the [enhance example](../examples/08-edit-enhance).
