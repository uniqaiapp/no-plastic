#!/usr/bin/env python3
"""Build the GitHub Pages site (docs/) from examples/, references/ and scripts/lint_prompt.py. Stdlib only.

    python3 scripts/site.py          # writes docs/
    python3 scripts/site.py --check  # exits 1 if docs/ is out of date

Every score on the site comes from lint_prompt.py, so the site, the CLI and the committed examples cannot disagree.
The in-browser linter (site/checker.js) is a port of that code; tests/test_site.py runs both over every example and
a set of edge prompts and fails on any difference. Static assets live in site/ and are copied as is.
"""
import html
import json
import os
import re
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lint_prompt as lp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs")
STATIC = os.path.join(ROOT, "site")

BASE = "https://uniqaiapp.github.io/no-plastic/"
REPO = "https://github.com/uniqaiapp/no-plastic"
HUB = "https://uniqaiapp.github.io/"
UNIQ = "https://" + "uniqai.app"
CAMPAIGN = "no-plastic"
SITE_UPDATED = "2026-11-26"  # fixed so the output is deterministic; bump when the site content changes
OG_IMAGE = BASE + "assets/social-preview.png"
OG_SIZE = (1707, 853)
POSTHOG_KEY = "phc_AVmhcac2jVRwi9asHEuhzJXnAbQA2hzfUxzWvzjyLPc8"  # public project key (EU), same as uniqai.app
LINKEDIN = "https://www.linkedin.com/in/vlad-yasinski-ua5er/"
AUTHOR = {"@type": "Person", "name": "Vlad Yasinski", "url": "https://www.roimobi.com/",
          "sameAs": ["https://www.roimobi.com", LINKEDIN, "https://github.com/ua5er"]}
SUFFIX = " | no-plastic"
INDEXNOW_KEY = "598526624bf439e5a6e118074de48ce7"

LIVE_TOOLS = {"awesome-ai-video-prompts", "video-director", "ugc-ad-director"}  # have a working GitHub Pages site
TOOLS = [  # other uniqaiapp tools, shown in "More free tools"
    ("awesome-ai-video-prompts", "Prompt gallery", "AI video prompt gallery with model settings."),
    ("video-director", "Storyboard builder", "Timed beats in, paste-ready AI video prompts out for Kling, Veo and others."),
    ("ugc-ad-director", "UGC ad script checker", "Lint a UGC ad script, then copy per-shot prompts for Kling and Veo 3."),
    ("ai-video-pricing", "AI video prices", "Price per second and per clip for AI video models, with a source and date on every row."),
    ("deslop-ru", "Russian AI-text cleaner", "Find and rewrite the phrases that make Russian text sound machine-written."),
    ("suno-producer", "Suno song producer", "Structure, tags and style lines for Suno songs."),
]

BRIEF = [("subject", "Subject"), ("composition", "Composition"), ("camera", "Camera / lens"), ("light", "Light"),
         ("palette", "Palette / grade"), ("texture", "Texture"), ("era", "Era / medium"), ("negatives", "Negatives")]
EDIT_BRIEF = [("change", "The change"), ("preserve", "Keep exactly"), ("framing", "Framing lock"), ("seams", "No seams or halos"),
              ("realism", "Realism clause"), ("scope", "Scope limit")]
LABELS = dict(BRIEF + EDIT_BRIEF)  # display names for coverage rows; the linter's own lowercase labels stay in the CLI
BRIEF_TAIL = "Rewrite as 3-5 sentences in this order: subject and action; framing; camera and light; palette, texture and era; negatives."
EDIT_TAIL = "Write it as one instruction, in this order: the change; what to keep exactly; the framing; no seams or halos; the realism clause; the scope limit."
EDIT_CLOSE = ("Do not change the framing, crop, camera angle, or anything not mentioned. The result must look like an untouched real photograph, "
              "with no smudges, repeated textures, halos or visible seams.")

# What each flag costs, in plain words. {q} is replaced by the quoted words found in the prompt.
# q: "mark" quotes each match, "plain" prints them as is, "none" leaves {q} empty.
INFO = {
    "superlatives": ("Quality buzzwords", "mark", "{q} add no photographic fact. Models read them as 'make it look like a polished render', which is the plastic look. Replace them with one camera sentence and one light sentence."),
    "plastic_skin": ("Plastic-skin words", "mark", "{q} ask the model to smooth skin, and smooth skin is exactly the tell. Ask for the opposite: natural skin texture with visible pores, slight asymmetry, unretouched."),
    "vague_light": ("Vague light", "mark", "{q} says nothing about where the light comes from or how big it is. Name the source and its side, for example: large soft window light from camera left."),
    "vague_adjectives": ("Empty adjectives", "mark", "{q} cannot be photographed. Swap each one for something visible: what the hair does, what the shirt is made of."),
    "boilerplate_negatives": ("Boilerplate negative list", "mark", "{q} is an old Stable Diffusion 1.5 negative list. Current models mostly ignore it and it uses up your prompt. Keep only negatives for a look you have actually seen."),
    "render_words": ("Render vocabulary", "mark", "{q} pushes the result toward illustration or 3D. Fine if you want that; for a photo, drop it."),
    "regen_words": ("Words that invite a redo", "mark", "{q} tells the model to start over, and the face drifts. An edit should describe only what changes."),
    "too_short": ("Too short", "plain", "{q}. Under 15 words the model fills every gap with its default look. A working prompt is usually 40 to 120 words."),
    "too_long": ("Very long", "plain", "{q}. Past about 180 words, later clauses tend to lose weight, so put the most visual sentences first and move the least visual one out."),
    "repetition": ("Repeated phrase", "mark", "{q} appears twice. Saying it twice does not weigh twice; keep one."),
    "tag_soup": ("Tag soup", "none", "Mostly short comma-separated fragments. Current models read these as 'render'. Write sentences a photographer could act on."),
}
INFO_EDIT = {
    "plastic_skin": ("Plastic-skin words", "mark", "{q} in an edit produce the waxy 'enhanced' look. Ask for natural skin texture and no plastic smoothing instead."),
    "vague_adjectives": ("Empty adjectives", "mark", "{q} gives the model nothing to execute. Describe the change as a visible fact instead."),
}
UI = {
    "grade": {"A": "Ready to try", "B": "Almost there", "C": "Needs work", "D": "Weak", "F": "Likely to look plastic"},
    "mode": {"generate": "Generate prompt", "edit": "Edit instruction"},
    "flagsH": "What to change",
    "noFlags": "No flagged words. Nothing here pushes the model toward the plastic look.",
    "covH": {"generate": "The brief: {n} of {t} fields found", "edit": "The edit: {n} of {t} parts found"},
    "found": "+{w} points", "missing": "missing, worth {w} points", "cost": "costs {n} points", "scoreWord": "Score ",
    "labels": LABELS, "long": "long: later clauses count for less",
    "skelH": "Rewrite skeleton", "copy": "Copy skeleton", "nextLabel": "Next:", "add": "add: ",
    "next": {"ready": "Run one pilot image and review it against the checklist before you make a batch.",
             "add": "Add {x}. Then check again and try one pilot image.",
             "fix": "Remove the flagged words, check again, then try one pilot image."},
    "empty": "Paste a prompt to see its score.", "emptyRun": "Paste a prompt first, then press Check prompt.",
    "bar": "Score {s}/100 · Grade {g} · {f}",
    "loaded": "Example loaded: “{t}”. Edit it or paste your own prompt.",
}

EX = {  # slug -> page copy. Scores and coverage are never typed here; they come from the linter.
    "linkedin-headshot": dict(
        chip="LinkedIn headshot", card="An '8k masterpiece' headshot becomes an 85 mm brief with window light and skin texture.",
        h1="LinkedIn headshot prompt without the plastic look", core=["LinkedIn Headshot Prompt Without Plastic Skin"],
        short="an 8k headshot prompt into an 85 mm brief",
        q="How do you write an AI headshot prompt that looks real?",
        gist="Replace quality words like 8k and masterpiece with a lens, one named light source and a skin-texture sentence with pores.",
        why="The original asks for quality instead of a photograph: 8k, ultra realistic and masterpiece say nothing a camera does, and perfect skin requests the plastic look by name. The rewrite swaps them for an 85 mm lens, one large soft key light from camera left and a texture sentence with pores, fine lines and flyaway hairs, then keeps the one negative worth having.",
        cta=("/image/portrait-generator", "Open the portrait generator", "Try the rewritten prompt in UniqAI's portrait generator.")),
    "couple-golden-hour": dict(
        chip="Couple at golden hour", card="'Two people hugging, beautiful lighting' becomes a golden-hour candid with falloff and grain.",
        h1="Couple golden hour photo prompt that looks real", core=["Couple Golden Hour Photo Prompt That Looks Real", "Golden Hour Couple Photo Prompt That Looks Real"],
        short="a golden hour couple photo prompt",
        q="How do you prompt a golden hour couple photo that looks real?",
        gist="Say what the couple is doing, where the frame cuts them and which way the low sun falls, then add the skin and fabric detail.",
        why="Beautiful lighting and perfect faces give the model nothing to photograph, and highly detailed pulls toward a render. The rewrite describes the embrace, the waist-up frame and a backlight with warm bounce on the shadow side, then adds uneven blush on a cheek and a wool coat with visible weave.",
        cta=("/image/portrait-generator", "Open the portrait generator", "Try the rewritten prompt in UniqAI's portrait generator.")),
    "film-era-1970s": dict(
        chip="1970s film photo", card="'Retro vibes' becomes a 1974 Kodachrome slide with period objects and hard sun.",
        h1="1970s film photo prompt for AI images", core=["1970s Film Photo Prompt for AI Images"],
        short="a 1970s Kodachrome picnic prompt",
        q="How do you prompt a vintage 1970s film photo?",
        gist="Name the film stock and the year, list period clothes and objects, and state that no modern things appear anywhere.",
        why="Retro vibes and aesthetic are moods, not facts. The rewrite names a 1974 Kodachrome slide, period clothes, harsh midday sun and a slightly tilted point-and-shoot frame, then adds grain, a vignette and a little dust on the slide. A plain no-modern-objects clause keeps the era from leaking.",
        cta=("/image/portrait-generator", "Open the portrait generator", "Try the rewritten prompt in UniqAI's portrait generator.")),
    "product-teapot": dict(
        chip="Product photo", card="An 'octane render, 4k' product shot becomes a catalogue photograph with real glaze texture.",
        h1="Product photo prompt without the CGI look", core=["Product Photo Prompt Without the CGI Look"],
        short="a product photo prompt without the CGI look",
        q="How do you stop an AI product photo looking like a 3D render?",
        gist="Ask for a catalogue photograph with a real lens, one softbox and the small material flaws a physical object really has.",
        why="Octane render and trending on artstation ask for CGI by name. The rewrite asks for a catalogue photograph instead: a 90 mm lens at f/8, one softbox, true colours, and the glaze speckle and bamboo unevenness that a real teapot has. It ends with not a render, no CGI gloss.",
        cta=("/image/text-to-image", "Open text to image", "Try the rewritten prompt in UniqAI's text-to-image generator.")),
    "tag-soup-sdxl": dict(
        chip="SDXL tag soup", card="An SDXL tag soup with (flawless skin:1.2) and the inherited negative list becomes prose plus a short negative.",
        h1="SDXL prompt without tag soup or flawless skin", core=["SDXL Prompt Without Tag Soup or Flawless Skin"],
        short="an SDXL tag-soup prompt rewritten as prose",
        q="Why does an SDXL tag-soup prompt look plastic?",
        gist="Comma tags, quality words and a weighted flawless skin read as render. Write plain sentences and keep only a short negative.",
        why="Tags, weights and an old negative list are SD1.5 habits that read as render to the model. The rewrite is prose, drops the weight on flawless skin and keeps a short negative: smooth skin, airbrushed, doll-like, symmetrical face, render. The texture sentence sits early, where SDXL's text encoder still weighs it.",
        cta=("/image/portrait-generator", "Open the portrait generator", "Try the rewritten prompt in UniqAI's portrait generator.")),
    "edit-outfit": dict(
        chip="Outfit change edit", card="'Make him wear a green coat' becomes one change with identity, light-continuity and framing locks.",
        h1="AI outfit change prompt that keeps the face", core=["AI Outfit Change Prompt That Keeps the Face"],
        short="an outfit change that keeps the face",
        q="How do you change an outfit with AI without changing the face?",
        gist="Name one change, list by name what stays exactly the same, and end with a framing lock and a realism clause.",
        why="The original asks for professional and high quality, which are not edits. The rewrite names one change, lists the face, hair, pose, background and light as unchanged, makes the coat look real with weave and folds, and ends with the framing lock and the realism clause.",
        cta=("/image/photo-editor", "Open the photo editor", "Try the edit prompt on your own photo in UniqAI's photo editor.")),
    "edit-remove-stranger": dict(
        chip="Remove a person", card="'Remove the guy in the background' becomes a removal that says what fills the hole.",
        h1="Remove a person from a photo with AI: the prompt", core=["Remove a Person from a Photo With AI: Prompt", "Remove a Person from a Photo With AI"],
        short="removing a stranger from a photo",
        q="How do you remove a person from a photo with an AI prompt?",
        gist="Say who goes, say what should fill the space, and forbid any crop or zoom so the whole frame comes back.",
        why="Removing an object leaves a hole, and a model fills it with whatever it likes. The rewrite says what should fill the space, here sand, sea and sky, keeps the subject by name and forbids a crop or zoom so the full original frame comes back unpatched.",
        cta=("/tools/object-remover", "Open the object remover", "Remove an object from your own photo in UniqAI's object remover.")),
    "edit-enhance": dict(
        chip="Enhance a photo", card="'Make it HD and smooth the skin' becomes an enhance that keeps pores and stubble.",
        h1="AI photo enhance prompt without plastic skin", core=["AI Photo Enhance Prompt Without Plastic Skin"],
        short="an enhance prompt that keeps pores",
        q="How do you enhance a photo with AI without smoothing the skin?",
        gist="Ask for the same photo taken with a much better camera, and say that pores and stubble must stay visible.",
        why="Smooth the skin and make it HD are the instructions that produce the waxy enhanced look. The rewrite asks for the same photo from a much better camera, keeps pores and stubble visible, and rules out plastic skin and oversharpening halos.",
        cta=("/tools/upscaler-enhancer", "Open the photo enhancer", "Enhance your own photo in UniqAI's photo enhancer.")),
    "edit-selfie-to-headshot": dict(
        chip="Selfie to headshot", card="'Turn my selfie into a LinkedIn headshot' becomes the selfie-to-headshot template with an identity lock.",
        h1="Selfie to LinkedIn headshot: an AI edit prompt", core=["Selfie to LinkedIn Headshot AI Edit Prompt"],
        short="a selfie turned into a LinkedIn headshot",
        q="How do you turn a selfie into a headshot without changing your face?",
        gist="Name the blazer, the backdrop and the lens look, then list the face, features, skin tone, hair and expression as unchanged.",
        why="A selfie-to-headshot request with no identity lock invites a new face. The rewrite names the blazer and the backdrop, asks for the look of an 85 mm lens with one soft key light, and lists the face, features, skin tone, hair and expression as unchanged.",
        cta=("/image/photo-editor", "Open the photo editor", "Try the edit prompt on your own photo in UniqAI's photo editor.")),
}

PRIVACY = "Your prompt text never leaves your browser. Only anonymous page views, button clicks and scores are counted."

FAQ = [
    ("Is my prompt sent anywhere?",
     "No. The check runs in your browser and the prompt text never leaves it. The page counts anonymous page views, button clicks and the resulting score, never the words you type."),
    ("Does it use AI?",
     "No. It is a fixed set of word and pattern rules, written from reviewing real AI portraits. That keeps it fast, private and predictable, but it checks wording only. It cannot see your image."),
    ("What does the score measure?",
     "How much the prompt tells the model, not how the image will look. Eight brief fields carry 100 points between them and each flagged word subtracts points. A pilot image reviewed against the checklist is still the real test."),
    ("Which models is it for?",
     "The rules are written for prompts to Flux, Nano Banana, Midjourney and SDXL. Midjourney --no and SDXL Negative: lines are understood. UniqAI itself runs Nano Banana for images."),
    ("What is the difference between generate and edit?",
     "Generate scores a prompt that creates an image from nothing. Edit scores an instruction that changes an uploaded photo, where the identity lock, the framing lock and the realism clause matter most. Auto picks the mode from the first words."),
    ("Is it free?",
     "Yes. The repository is MIT licensed, and the same rules also run as a command-line script and as a Claude Code skill."),
]

HOME_ANSWER = ("To fix a prompt that makes plastic-looking images, cut buzzwords such as 8k and masterpiece, then say what a photographer would: "
               "the lens, one named light source, the skin or material texture and a short list of negatives. The checker scores your prompt out of 100 "
               "in your browser, lists the words to remove and gives a rewrite skeleton.")
EXAMPLES_ANSWER = ("A good anti-plastic prompt names a lens, one light source, the skin or material texture and a short list of negatives, in a few sentences. "
                   "Each pair below shows a typical before prompt, our rewrite and both scores from the same rules the checker uses.")
CHECKLIST_ANSWER = ("An AI image looks fake when it is smoother, more even and more symmetrical than a photograph: pore-free skin, light from nowhere, identical eyes, a centred subject. "
                    "Each tell below pairs what you see with the one prompt line that adds the missing imperfection or physical limit.")
MODELS_ANSWER = ("Write the same eight-field brief for every model, then change the delivery: full sentences for Flux and Nano Banana, short front-loaded prose plus --no for Midjourney, "
                 "and a separate negative prompt for SDXL. The plastic look comes from a different default in each, so the fixes differ.")


# ---------------------------------------------------------------- helpers

def esc(s):
    return html.escape(str(s), quote=True)


def utm(path, medium="pages", content=None):
    q = "utm_source=github&utm_medium=%s&utm_campaign=%s" % (medium, CAMPAIGN)
    if content:
        q += "&utm_content=" + content
    return UNIQ + path + ("&" if "?" in path else "?") + q


def jdump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def cap_first(s):
    return s[:1].upper() + s[1:] if s else s


def plural(n, w):
    return "%d %s%s" % (n, w, "" if n == 1 else "s")


def fmt(tpl, **kw):
    return re.sub(r"\{(\w+)\}", lambda m: str(kw[m.group(1)]) if m.group(1) in kw else m.group(0), tpl)


def fit(options, lo, hi, what):
    for o in options:
        if lo <= len(o) <= hi:
            return o
    raise SystemExit("no %s fits %d-%d characters; lengths %s\n%s" % (what, lo, hi, [len(o) for o in options], options[0]))


def fit_desc(options):
    return fit(options, 100, 150, "description")


def fit_title(cores):
    for c in cores:
        if len(c + SUFFIX) <= 60:
            return c + SUFFIX
    raise SystemExit("no title fits 60 characters: %s" % cores)


def md_href(h):
    if re.fullmatch(r"[\w-]+\.md", h):
        return REPO + "/blob/main/references/" + h
    m = re.fullmatch(r"\.\./examples/(?:\d+-)?([\w-]+)", h)
    return "../examples/%s/" % m.group(1) if m else h


def md_text(s):
    """Escape text and turn [label](target) into links."""
    out, pos = [], 0
    for m in re.finditer(r"\[([^\]]+)\]\(([^)\s]+)\)", s):
        out.append(esc(s[pos:m.start()]))
        out.append('<a href="%s">%s</a>' % (esc(md_href(m.group(2))), esc(m.group(1))))
        pos = m.end()
    out.append(esc(s[pos:]))
    return "".join(out)


def md_inline(s):
    """Backticks to <code>, [label](target) to links, everything else escaped."""
    parts = s.split("`")
    return "".join(("<code>%s</code>" if i % 2 else "%s") % (esc(p) if i % 2 else md_text(p)) for i, p in enumerate(parts))


def word_count(s):
    return len(s.split())


def check_answer(text, what):
    n = word_count(text)
    if not 40 <= n <= 60:
        raise SystemExit("answer for %s has %d words, need 40-60: %s" % (what, n, text))
    return text


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def load_examples():
    out = {}
    base = os.path.join(ROOT, "examples")
    for folder in sorted(os.listdir(base)):
        if not os.path.isdir(os.path.join(base, folder)):
            continue
        slug = re.sub(r"^\d+-", "", folder)
        if slug not in EX:
            raise SystemExit("no copy for example " + folder)
        b, a = read("examples", folder, "before.txt").strip(), read("examples", folder, "after.txt").strip()
        rb, ra = lp.lint(b), lp.lint(a)
        out[slug] = {"folder": folder, "before": b, "after": a, "rb": rb, "ra": ra,
                     "report": read("examples", folder, "before.report.txt"), "report_after": read("examples", folder, "after.report.txt"),
                     **EX[slug]}
    if set(out) != set(EX):
        raise SystemExit("example copy and folders disagree: %s" % sorted(set(EX) ^ set(out)))
    return out


# ---------------------------------------------------------------- shared by the page and checker.js

def pack(cats, flags):
    return {"cats": [{"id": c[0], "label": c[1], "weight": c[2], "re": c[3].pattern, "advice": c[4]} for c in cats],
            "flags": [{"id": f[0], "label": f[1], "sev": f[2], "re": f[3].pattern, "advice": f[4]} for f in flags]}


CTA_MODE = {
    "generate": {"text": "Want to try the rewritten prompt? Run it in UniqAI's portrait generator.", "label": "Open the portrait generator",
                 "href": utm("/image/portrait-generator", content="result-generate"), "place": "result-generate"},
    "edit": {"text": "Want to try the edit prompt? Run it on your own photo in UniqAI's photo editor.", "label": "Open the photo editor",
             "href": utm("/image/photo-editor", content="result-edit"), "place": "result-edit"},
}


def data_json(examples):
    return {
        "version": lp.__version__,
        "gen": pack(lp.GEN_CATEGORIES, lp.GEN_FLAGS), "edit": pack(lp.EDIT_CATEGORIES, lp.EDIT_FLAGS),
        "verb": lp.EDIT_VERB_RE.pattern, "hint": lp.EDIT_HINT_RE.pattern, "negSplit": lp.NEG_SPLIT_RE.pattern,
        "mjNo": lp.MJ_NO_RE.pattern, "mjParam": lp.MJ_PARAM_RE.pattern, "negated": lp.NEGATED_RE.pattern,
        "brief": BRIEF, "editBrief": EDIT_BRIEF, "briefTail": BRIEF_TAIL, "editTail": EDIT_TAIL, "editClose": EDIT_CLOSE,
        "info": {k: {"t": v[0], "q": v[1], "x": v[2]} for k, v in INFO.items()},
        "infoEdit": {k: {"t": v[0], "q": v[1], "x": v[2]} for k, v in INFO_EDIT.items()},
        "ui": UI, "cta": CTA_MODE,
        "samples": [{"slug": s, "title": b["chip"], "mode": b["rb"]["mode"], "before": b["before"]} for s, b in examples.items()],
    }


def skeleton(r):
    by = {c["id"]: c for c in r["coverage"]}
    gen = r["mode"] == "generate"
    lines = ["# Photographic brief (replace each [add: ...] note)" if gen else "# Edit brief (replace each [add: ...] note)", ""]
    for fid, label in (BRIEF if gen else EDIT_BRIEF):
        c = by[fid]
        lines.append("%-18s %s" % (label + ":", "; ".join(c["matches"]) if c["ok"] else "[" + UI["add"] + c["advice"] + "]"))
    lines += ["", BRIEF_TAIL if gen else EDIT_TAIL + " " + EDIT_CLOSE]
    return "\n".join(lines)


def flag_item(f, mode):
    t, q, x = INFO_EDIT[f["id"]] if mode == "edit" and f["id"] in INFO_EDIT else INFO[f["id"]]
    if q == "none":
        qs = ""
    elif q == "plain":
        qs = esc(", ".join(f["matches"]))
    else:
        qs = ", ".join("<mark>“%s”</mark>" % esc(m) for m in f["matches"])
    text = qs.join(esc(p) for p in x.split("{q}"))
    return ('<li class="%s"><p class="np-fh"><b>%s</b><span class="np-pen">%s</span></p><p class="np-fx">%s</p></li>'
            % ("ug-err" if f["severity"] == 2 else "ug-warn", esc(t), esc(fmt(UI["cost"], n=f["penalty"])), text))


def next_line(r):
    missing = [LABELS[c["id"]].lower() for c in r["coverage"] if not c["ok"]]
    if r["score"] >= 85 and not missing:
        return UI["next"]["ready"]
    if missing:
        return fmt(UI["next"]["add"], x=", ".join(missing[:4]))
    return UI["next"]["fix"]


def report_html(r):
    """The result panel. checker.js renderResult must produce exactly the same string."""
    h = ('<div class="np-score np-g%s"><p class="np-num"><span class="sr">%s</span><b>%d</b><span>/100</span></p><div><p class="np-grade"><b>Grade %s</b> · %s</p>'
         '<p class="np-sub">%s · %s</p></div></div>' % (r["grade"], esc(UI["scoreWord"]), r["score"], r["grade"], esc(UI["grade"][r["grade"]]), esc(UI["mode"][r["mode"]]),
                                                       plural(r["words"], "word")))
    h += ('<div class="np-meter" role="meter" aria-label="Prompt score" aria-valuemin="0" aria-valuemax="100" aria-valuenow="%d"><i style="width:%d%%"></i></div>'
          % (r["score"], r["score"]))
    h += "<h3>%s</h3>" % esc(UI["flagsH"])
    if r["flags"]:
        h += '<ul class="ug-checks">%s</ul>' % "".join(flag_item(f, r["mode"]) for f in r["flags"])
    else:
        h += '<p class="ug-ok">%s</p>' % esc(UI["noFlags"])
    found = sum(1 for c in r["coverage"] if c["ok"])
    h += "<h3>%s</h3>" % esc(fmt(UI["covH"][r["mode"]], n=found, t=len(r["coverage"])))
    rows = []
    for c in r["coverage"]:
        m = ", ".join("“%s”" % esc(x) for x in c["matches"]) if c["ok"] else esc(cap_first(c["advice"]))
        rows.append('<li class="%s"><span class="np-mark" aria-hidden="true">%s</span><div><p><b>%s</b><em>%s</em></p><p class="np-m">%s</p></div></li>'
                    % ("np-found" if c["ok"] else "np-miss", "✓" if c["ok"] else "✕", esc(LABELS[c["id"]]),
                       esc(fmt(UI["found"] if c["ok"] else UI["missing"], w=c["weight"])), m))
    h += '<ul class="np-cov">%s</ul>' % "".join(rows)
    h += ('<h3>%s</h3><pre id="np-skel">%s</pre><div class="ug-actions"><button type="button" class="btn btn-sm" data-copy="np-skel" data-kind="skeleton" '
          'data-mode="%s" data-label="%s">%s</button></div>' % (esc(UI["skelH"]), esc(skeleton(r)), r["mode"], esc(UI["copy"]), esc(UI["copy"])))
    h += '<p class="np-next"><b>%s</b> %s</p>' % (esc(UI["nextLabel"]), esc(next_line(r)))
    c = CTA_MODE[r["mode"]]
    h += ('<div class="ug-cta"><p>%s</p><a class="btn btn-sm" href="%s" data-out="%s">%s</a></div>'
          % (esc(c["text"]), esc(c["href"]), esc(c["place"]), esc(c["label"])))
    return h


def bar_text(r):
    n = len(r["flags"])
    return fmt(UI["bar"], s=r["score"], g=r["grade"], f=plural(n, "flag") if n else "no flags")


# ---------------------------------------------------------------- page chrome

def head(title, desc, path, graph, prefix):
    url = BASE + path
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{t}</title>
<meta name="description" content="{d}">
<link rel="canonical" href="{u}">
<meta name="robots" content="index, follow, max-image-preview:large">
<meta property="og:type" content="website">
<meta property="og:site_name" content="UniqAI open source">
<meta property="og:locale" content="en_US">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{u}">
<meta property="og:image" content="{img}">
<meta property="og:image:width" content="{iw}">
<meta property="og:image:height" content="{ih}">
<meta property="og:image:alt" content="no-plastic: a prompt checker that keeps AI portraits from looking plastic">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{d}">
<meta name="twitter:image" content="{img}">
<meta name="theme-color" content="#0b1113">
<link rel="icon" href="{p}assets/favicon.svg" type="image/svg+xml">
<link rel="preload" href="{p}assets/fonts/Geist-Variable.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{p}site.css">
<link rel="alternate" type="text/plain" href="{b}llms.txt" title="llms.txt">
<script type="application/ld+json">{j}</script>
</head>
""".format(t=esc(title), d=esc(desc), u=url, b=BASE, p=prefix, img=OG_IMAGE, iw=OG_SIZE[0], ih=OG_SIZE[1],
           j=jdump({"@context": "https://schema.org", "@graph": graph}))


def header(prefix, current):
    links = [("", "Checker"), ("examples/", "Examples"), ("checklist/", "Checklist"), ("models/", "Models")]  # the four sections
    nav = "".join('<a href="{p}{h}"{c}>{l}</a>'.format(p=prefix, h=h, l=l, c=' aria-current="page"' if h == current else "")
                  for h, l in links)
    return """<header class="top"><div class="wrap top-in">
<a class="brand" href="{hub}" aria-label="UniqAI open-source tools"><img src="{p}assets/wordmark.svg" alt="UniqAI" width="96" height="28"><span>open source</span></a>
<nav class="nav" aria-label="Sections">{nav}<a href="{repo}" rel="noopener">GitHub</a></nav>
<a class="btn btn-sm" href="{cta}" data-out="header">Make an image</a>
</div></header>
""".format(p=prefix, nav=nav, repo=REPO, hub=HUB, cta=esc(utm("/image/text-to-image", content="header")))


def browse_links(examples):
    out = [("", "Prompt checker"), ("examples/", "All examples"), ("checklist/", "AI tells checklist"), ("models/", "Model notes")]
    out += [("examples/%s/" % s, b["chip"]) for s, b in examples.items()]
    return out


def footer(prefix, examples, builder=False):
    browse = "".join('<a href="{p}{h}">{l}</a>'.format(p=prefix, h=h, l=esc(l)) for h, l in browse_links(examples))
    tools = "".join(
        '<li><a href="{u}" rel="noopener"><strong>{t}</strong><span>{d}</span></a></li>'.format(
            u=HUB + n + "/" if n in LIVE_TOOLS else "https://github.com/uniqaiapp/" + n, t=esc(t), d=esc(d)) for n, t, d in TOOLS)
    scripts = '<script src="{p}site.js" defer></script>'.format(p=prefix)
    if builder:
        scripts += '\n<script src="{p}checker.js" defer></script>'.format(p=prefix)
    return """<nav class="browse wrap" aria-label="Explore this site"><h2>Explore this site</h2><p>{browse}</p></nav>
<section class="more wrap" aria-labelledby="more-h">
<h2 id="more-h">More free tools from UniqAI</h2>
<ul class="tools">{tools}
<li><a href="https://github.com/hablamusic" rel="noopener"><strong>HablaMusic</strong><span>Sister project: free AI music and DJ tools (Suno prompts, BPM and key finder).</span></a></li>
</ul></section>
<footer class="foot"><div class="wrap foot-in">
<p><strong>UniqAI</strong> makes AI video, image and chat tools at <a href="{home}" data-out="footer">uniqai.app</a>. This tool is open source under MIT on <a href="{repo}" rel="noopener">GitHub</a>.</p>
<p>{priv} Model names are trademarks of their owners; no-plastic is not affiliated with them.</p>
<p>Curated by <a href="https://www.roimobi.com/?utm_source=github&amp;utm_medium=pages&amp;utm_campaign={c}" rel="noopener">Vlad Yasinski</a> · <a href="{li}" rel="noopener">LinkedIn</a> · <a href="https://t.me/ua5er" rel="noopener">Telegram</a></p>
</div></footer>
<script>window.UQ={{key:"{ph}",repo:"{c}"}};</script>
{scripts}
</body></html>
""".format(browse=browse, tools=tools, home=esc(utm("/", content="footer")), repo=REPO, c=CAMPAIGN, li=LINKEDIN,
           ph=POSTHOG_KEY, scripts=scripts, priv=PRIVACY)


def breadcrumb(items):
    return {"@type": "BreadcrumbList", "@id": BASE + items[-1][1] + "#crumbs", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": BASE + p} for i, (n, p) in enumerate(items)]}


def org():
    return {"@type": "Organization", "@id": UNIQ + "/#org", "name": "UniqAI", "url": UNIQ + "/",
            "logo": {"@type": "ImageObject", "url": UNIQ + "/icon-512.png", "width": 512, "height": 512},
            "sameAs": ["https://github.com/uniqaiapp"]}


def website():
    return {"@type": "WebSite", "@id": HUB + "#site", "name": "UniqAI open-source tools", "url": HUB}


def webapp():
    return {"@type": "WebApplication", "@id": BASE + "#app", "name": "no-plastic prompt checker", "url": BASE,
            "applicationCategory": "MultimediaApplication", "operatingSystem": "Any (web browser)",
            "description": "Check an AI image prompt for the plastic look: a 0-100 score, the words that cause plastic skin, and a rewrite skeleton.",
            "isAccessibleForFree": True, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            "license": REPO + "/blob/main/LICENSE", "author": AUTHOR, "publisher": {"@id": UNIQ + "/#org"},
            "codeRepository": REPO, "image": OG_IMAGE, "sameAs": [REPO], "inLanguage": "en",
            "featureList": ["0 to 100 prompt score", "Words that cause plastic skin", "Rewrite skeleton", "Generate and edit modes"]}


def page(path, title, desc, h1, lead, body, examples, crumbs, current="", kind="WebPage", extra_graph=None, buttons=None,
         builder=False, main_entity=None, compact=False):
    prefix = "../" * path.count("/")
    graph = [org(), website(),
             {"@type": kind, "@id": BASE + path + "#page", "url": BASE + path, "name": title, "description": desc,
              "inLanguage": "en", "isPartOf": {"@id": HUB + "#site"}, "publisher": {"@id": UNIQ + "/#org"},
              "dateModified": SITE_UPDATED, "author": AUTHOR, "primaryImageOfPage": {"@type": "ImageObject", "url": OG_IMAGE}}]
    if main_entity:
        graph[2]["mainEntity"] = {"@id": main_entity}
    if len(crumbs) > 1:
        graph.append(breadcrumb(crumbs))
        graph[2]["breadcrumb"] = {"@id": BASE + path + "#crumbs"}
    graph += extra_graph or []
    crumb_html = ""
    if len(crumbs) > 1:
        crumb_html = '<nav class="crumbs" aria-label="Breadcrumb">%s</nav>' % " / ".join(
            '<a href="%s%s">%s</a>' % (prefix, p, esc(n)) if i < len(crumbs) - 1 else '<span>%s</span>' % esc(n)
            for i, (n, p) in enumerate(crumbs))
    out = """<body>
<a class="skip" href="#main">Skip to the content</a>
{header}
<main id="main">
<section class="hero{compact}"><div class="wrap hero-in">
{crumbs}
<p class="pill"><span class="dot"></span>free · open source · MIT</p>
<h1>{h1}</h1>
<p class="lead">{lead}</p>
<p class="byline">Page updated {upd} · Curated by Vlad Yasinski (<a href="{li}" rel="noopener">LinkedIn</a>, <a href="{rm}" rel="noopener">roimobi.com</a>) · Open source on <a href="{repo}" rel="noopener">GitHub</a></p>
<div class="hero-cta">{btns}</div>
</div></section>
{body}
</main>
""".format(header=header(prefix, current), crumbs=crumb_html, h1=esc(h1), lead=esc(lead), upd=SITE_UPDATED,
           rm=esc("https://www.roimobi.com/?utm_source=github&utm_medium=pages&utm_campaign=" + CAMPAIGN),
           li=LINKEDIN, repo=REPO, btns="".join(buttons or []), body=body, compact=" hero-compact" if compact else "")
    return head(title, desc, path, graph, prefix) + out + footer(prefix, examples, builder)


def btn(href, label, ghost=False, out=None):
    return '<a class="btn%s" href="%s"%s>%s</a>' % (" btn-ghost" if ghost else "", esc(href), ' data-out="%s"' % out if out else "", esc(label))


def sec(title, inner, sid="", cls="ug-sec wrap"):
    return '<section class="%s"%s>\n<h2>%s</h2>\n%s\n</section>' % (cls, ' id="%s"' % sid if sid else "", esc(title), inner)


def answer_sec(question, answer, sid="answer"):
    return sec(question, '<p class="ug-answer">%s</p>' % esc(check_answer(answer, question)), sid)


def faq_html(items):
    return '<section class="faq wrap" aria-labelledby="faq-h"><h2 id="faq-h">Frequently asked questions</h2>%s</section>' % "".join(
        "<details><summary>%s</summary><p>%s</p></details>" % (esc(q), esc(a)) for q, a in items)


def faq_graph(items):
    return {"@type": "FAQPage", "@id": BASE + "#faq", "mainEntity": [{"@type": "Question", "name": q,
                                                 "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in items]}


def stack_table(headers, rows, cls="ug-table np-stack"):
    """rows are lists of ready-made HTML cells. On a phone each row becomes a block labelled by its column."""
    th = "".join('<th scope="col">%s</th>' % esc(h) for h in headers)
    trs = "".join("<tr>%s</tr>" % "".join('<td data-label="%s">%s</td>' % (esc(headers[i]), c) for i, c in enumerate(row)) for row in rows)
    return '<div class="ug-tablewrap"><table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, th, trs)


def author_block():
    return ('<section class="author wrap" aria-label="About the author"><p>Curated by <strong>Vlad Yasinski</strong>, AI growth consultant '
            '(<a href="%s" rel="noopener">roimobi.com</a>, <a href="%s" rel="noopener">LinkedIn</a>, <a href="https://github.com/ua5er" rel="noopener">GitHub</a>). '
            'Published with UniqAI under the MIT license. %s</p></section>'
            % (esc("https://www.roimobi.com/?utm_source=github&utm_medium=pages&utm_campaign=" + CAMPAIGN), LINKEDIN, esc(PRIVACY)))


def ex_list(prefix, examples, exclude=None, limit=None, tryit=None):
    """tryit is the relative path to the checker page; when set each card gets a 'Try it' link that loads the before prompt."""
    items = []
    for slug, b in examples.items():
        if slug == exclude:
            continue
        card = '<a href="{p}examples/{s}/"><strong>{t}</strong>{d}<em>{b} → {a} · {m}</em></a>'.format(
            p=prefix, s=slug, t=esc(b["chip"]), d=esc(b["card"]), b=b["rb"]["score"], a=b["ra"]["score"], m=b["rb"]["mode"])
        if tryit is not None:
            items.append('<li class="np-try">%s<a class="np-tryit" href="%s?sample=%s#builder" aria-label="Try the before prompt of %s in the checker">Try it</a></li>'
                         % (card, tryit, slug, esc(b["chip"])))
        else:
            items.append("<li>%s</li>" % card)
    if limit:
        items = items[:limit]
    return '<ul class="ug-list">%s</ul>' % "".join(items)


def quote_list(ms):
    return ", ".join("“%s”" % esc(m) for m in ms)


# ---------------------------------------------------------------- pages

def home_page(examples):
    first = next(iter(examples.values()))
    r0 = first["rb"]
    form = """<div class="ug-form" id="ug-form">
<label class="ug-f" for="np-text"><span>Your image prompt</span></label>
<textarea id="np-text" rows="6" spellcheck="false" autocomplete="off" aria-describedby="np-count">{text}</textarea>
<p class="np-meta"><span id="np-count">{wc}</span></p>
<fieldset><legend>What is the prompt for?</legend><div class="np-mode" role="group" aria-label="What the prompt is for">
<button type="button" data-mode-set="auto" aria-pressed="true">Auto-detect</button><button type="button" data-mode-set="generate" aria-pressed="false">New image</button><button type="button" data-mode-set="edit" aria-pressed="false">Edit a photo</button>
</div></fieldset>
<fieldset><legend>Try an example prompt</legend><div class="np-samples">{samples}</div></fieldset>
<div class="ug-btns"><button type="button" class="btn" id="np-run">Check prompt</button><button type="button" class="btn btn-ghost" id="np-clear">Clear</button></div>
<p class="ug-status" id="np-status" aria-live="polite">{loaded}</p>
<p class="np-priv">{priv}</p>
<noscript><p class="ug-small">The live check needs JavaScript. The result on this page is the example prompt scored in advance; the CLI in the repository does the same offline.</p></noscript>
</div>""".format(
        text=esc(first["before"]), wc=plural(lp.word_count(first["before"]), "word"), priv=esc(PRIVACY),
        loaded=esc(fmt(UI["loaded"], t=first["chip"])),
        samples="".join('<button type="button" data-sample="%s" aria-pressed="%s">%s</button>' % (s, "true" if b is first else "false", esc(b["chip"]))
                        for s, b in examples.items()))
    builder = """<section class="ug-builder wrap" id="builder" aria-labelledby="builder-h">
<h2 id="builder-h">Check your prompt</h2>
<div class="ug-bar {barcls}" id="ug-bar" aria-live="polite"><span>{bar}</span><a href="#ug-out">See full result</a></div>
<div class="ug-layout">
{form}
<div class="ug-out" id="ug-out" aria-live="polite">
<div id="ug-lint">{report}</div>
</div>
</div>
<script type="application/json" id="ug-data">{data}</script>
</section>""".format(barcls="ug-bar-ok" if r0["score"] >= 70 else "ug-bar-bad", bar=esc(bar_text(r0)), form=form, report=report_html(r0),
                    data=jdump(data_json(examples)))
    grades = stack_table(["Grade", "Score", "What it means"], [
        ["<b>A</b>", "85 to 100", "Ready to try. Run one pilot image and review it against the checklist."],
        ["<b>B</b>", "70 to 84", "Almost there. One or two fields or flags left."],
        ["<b>C</b>", "50 to 69", "Needs work. The model will fill several gaps with its default look."],
        ["<b>D</b>", "30 to 49", "Weak. Mostly buzzwords or a very thin brief."],
        ["<b>F</b>", "0 to 29", "Likely to look plastic. Rewrite before you spend a render."]])
    fields = stack_table(["Brief field", "Points", "What to say"], [
        [esc(c[1]), str(c[2]), esc(cap_first(c[4]))] for c in lp.GEN_CATEGORIES])
    body = "\n".join([
        builder,
        answer_sec("How do you fix an AI image prompt that looks plastic?", HOME_ANSWER),
        sec("What does the score mean?", grades + '<p class="ug-small">Each flagged word group also subtracts points: 8 for a serious one such as masterpiece or flawless skin, 3 for a mild one. The score tests the prompt, not the image.</p>', "score"),
        sec("What goes into a photographic brief?", fields + '<p class="ug-small">Edit instructions are scored on six other parts: one named change, an identity lock, a framing lock, no seams or halos, a realism clause and a scope limit.</p>', "brief"),
        sec("Nine example prompts, before and after", ex_list("", examples, tryit="") + '<p class="ug-small">Open any pair to copy the rewrite. Both scores are computed by the same checker that runs above.</p>', "examples"),
        faq_html(FAQ),
        author_block(),
    ])
    return page("", fit(["AI Image Prompt Checker: Fix Plastic Skin" + SUFFIX], 1, 60, "title"),
                fit_desc(["Paste an AI image prompt and get a 0-100 score, the words that cause plastic skin and a rewrite skeleton. Free, runs in your browser.",
                          "Paste an AI image prompt to get a 0-100 score, the words that cause plastic skin and a rewrite skeleton. Free and private."]),
                "Check your AI image prompt for the plastic look",
                "Paste a prompt for Flux, Nano Banana, Midjourney or SDXL. See a score out of 100, the words that make skin look waxy and a rewrite to fill in. Nothing is uploaded.",
                body, examples, [("Checker", "")], current="", kind="WebPage", builder=True, compact=True,
                extra_graph=[webapp(), faq_graph(FAQ)], main_entity=BASE + "#app",
                buttons=[btn("#builder", "Check a prompt"), btn("examples/", "See nine examples", ghost=True)])


def examples_page(examples):
    lo = min(b["rb"]["score"] for b in examples.values())
    hi = max(b["rb"]["score"] for b in examples.values())
    rows = [['<a href="%s/">%s</a>' % (s, esc(b["chip"])), esc(b["rb"]["mode"]), "%d (%s)" % (b["rb"]["score"], b["rb"]["grade"]),
             "%d (%s)" % (b["ra"]["score"], b["ra"]["grade"])] for s, b in examples.items()]
    body = "\n".join([
        answer_sec("What does a good anti-plastic prompt look like?", EXAMPLES_ANSWER),
        sec("All nine examples", ex_list("../", examples, tryit="../") + '<p class="ug-small">Each card shows the before score, then the after score. Open a pair to copy the rewrite, or press Try it to load the before prompt into the checker.</p>', "list"),
        sec("How to read the scores", '<p class="ug-small">The score measures what the prompt tells the model. It cannot tell you how the image came out, so review a pilot image against the <a href="../checklist/">checklist</a>.</p>'
            '<details class="why"><summary>Scores as a table, and how to reproduce them</summary>' + stack_table(["Example", "Mode", "Before", "After"], rows)
            + '<p class="ug-small">For developers: run <code>python3 scripts/lint_prompt.py examples/*/before.txt examples/*/after.txt</code> from the repository root to reproduce every row.</p></details>', "scores"),
        author_block(),
    ])
    return page("examples/", fit(["Anti-Plastic Prompt Examples, Before and After" + SUFFIX], 1, 60, "title"),
                fit_desc(["Nine before and after AI image prompts, from an 8k headshot to an outfit edit, each scored by the checker: %d to %d before, 100 after." % (lo, hi)]),
                "Anti-plastic prompt examples, before and after",
                "Six prompts that make an image, three that edit a photo. Each pair shows the prompt people type, the rewrite and both scores from the real checker.",
                body, examples, [("Checker", ""), ("Examples", "examples/")], current="examples/", kind="CollectionPage",
                buttons=[btn("../#builder", "Check your own prompt")])


def example_body(slug, b, examples):
    rb, ra = b["rb"], b["ra"]
    gen = rb["mode"] == "generate"
    noun = "brief fields" if gen else "edit parts"
    fb, fa = sum(c["ok"] for c in rb["coverage"]), sum(c["ok"] for c in ra["coverage"])
    answer = "%s The checker scores the original %d/100 and the rewrite %d/100, finding %d of %d %s before and %d after." % (
        b["gist"], rb["score"], ra["score"], fb, len(rb["coverage"]), noun, fa)
    meta = ('<p class="np-ex-meta"><span>Mode <b>%s</b></span><span>Before <b>%d/100</b> (%s)</span><span>After <b>%d/100</b> (%s)</span><span>%s → %s</span></p>'
            % (rb["mode"], rb["score"], rb["grade"], ra["score"], ra["grade"], plural(rb["words"], "word"), plural(ra["words"], "word")))
    pair = ('<div class="ug-pair"><div class="ug-fail"><p><b>Before</b> · %d/100</p><pre>%s</pre></div>'
            '<div class="ug-pass"><p><b>After</b> · %d/100</p><pre id="np-after">%s</pre>'
            '<div class="ug-actions"><button type="button" class="btn btn-sm" data-copy="np-after" data-kind="prompt" data-mode="%s" data-label="Copy rewrite">Copy rewrite</button></div></div></div>'
            % (rb["score"], esc(b["before"]), ra["score"], esc(b["after"]), rb["mode"]))
    actions = '<p class="np-ex-actions">%s</p>' % btn("../../?sample=" + slug + "#builder", "Check the before prompt yourself", ghost=True)
    wrong = '<ul class="ug-checks">%s</ul>' % "".join(flag_item(f, rb["mode"]) for f in rb["flags"]) if rb["flags"] else ""
    ids = [c["id"] for c in rb["coverage"]]
    ca, cb = {c["id"]: c for c in ra["coverage"]}, {c["id"]: c for c in rb["coverage"]}
    rows = [[esc(c["label"]), quote_list(cb[c["id"]]["matches"][:3]) if cb[c["id"]]["ok"] else "none",
             quote_list(ca[c["id"]]["matches"][:3]) if ca[c["id"]]["ok"] else "none"] for c in rb["coverage"] if c["id"] in ids]
    cov = stack_table(["Part", "Before", "After"], rows)
    report = ('<details class="why"><summary>The command-line report for the original</summary><pre class="np-pre">%s</pre></details>' % esc(b["report"].rstrip("\n")))
    path, label, text = b["cta"]
    cta = ('<div class="ug-cta"><p>%s</p><a class="btn btn-sm" href="%s" data-out="example">%s</a></div>' % (esc(text), esc(utm(path, content="example")), esc(label)))
    others = [(s, o) for s, o in examples.items() if s != slug and o["rb"]["mode"] == rb["mode"]]
    others += [(s, o) for s, o in examples.items() if s != slug and o["rb"]["mode"] != rb["mode"]]
    rel = {s: o for s, o in others[:3]}
    parts = [
        answer_sec(b["q"], answer),
        sec("The prompt before and after", meta + pair + actions, "prompts"),
    ]
    if wrong:
        parts.append(sec("What was wrong with the original", wrong, "wrong"))
    added = [LABELS[c["id"]].lower() for c in rb["coverage"] if not c["ok"] and ca[c["id"]]["ok"]]
    added_line = ('<p class="ug-small">Fields the rewrite added: %s. Copy the pattern, not the wording: keep your own subject and swap in your own light and lens.</p>' % esc(", ".join(added))) if added else ""
    parts += [
        sec("What the rewrite added", added_line + cov + '<p class="ug-small">Matches are the exact phrases the checker found in each prompt.</p>', "added"),
        sec("Why the rewrite works", '<p class="ug-answer">%s</p>%s%s' % (esc(b["why"]), cta, report), "why"),
        sec("More examples", ex_list("../../", rel), "more"),
        author_block(),
    ]
    return "\n".join(parts), answer


def example_pages(examples):
    pages = {}
    for slug, b in examples.items():
        rb, ra = b["rb"], b["ra"]
        body, _ = example_body(slug, b, examples)
        title = fit_title(b["core"])
        desc = fit_desc(["Before and after: %s. The original scores %d/100 and the rewrite %d/100 on the no-plastic checker. Copy the rewritten prompt." % (b["short"], rb["score"], ra["score"]),
                         "Before and after: %s. The original scores %d/100, the rewrite %d/100 on the no-plastic checker, with the prompt to copy." % (b["short"], rb["score"], ra["score"]),
                         "%s: the original scores %d/100, the rewrite %d/100 on the no-plastic checker. Copy the prompt." % (cap_first(b["short"]), rb["score"], ra["score"])])
        path = "examples/%s/" % slug
        pages[path] = page(path, title, desc, b["h1"],
                           "The prompt people type, the rewrite, and what changed. Both scores come from the real checker, not from a guess.",
                           body, examples, [("Checker", ""), ("Examples", "examples/"), (b["chip"], path)], current="examples/",
                           buttons=[btn("../../?sample=" + slug + "#builder", "Check the before prompt"), btn("../", "All examples", ghost=True)])
    return pages


def parse_sections(text):
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    return parts[0], list(zip(parts[1::2], [p.strip("\n") for p in parts[2::2]]))


def parse_table(block):
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in block.splitlines() if ln.startswith("|")]
    head, body = rows[0], rows[2:]
    if any(len(r) != len(head) for r in body):
        raise SystemExit("ragged table: %s" % body)
    return head, body


def paragraphs(block):
    return [" ".join(p.split("\n")) for p in re.split(r"\n\s*\n", block.strip()) if p.strip()]


def intro_paras(intro):
    return [p for p in paragraphs(intro) if not p.startswith("# ")]


def checklist_page(examples):
    intro, secs = parse_sections(read("references", "checklist.md").replace("`scripts/lint_prompt.py` tests the prompt side", "The prompt checker tests the prompt side").replace("`scripts/lint_prompt.py` flags all of these.", "The prompt checker on the home page flags all of these."))
    ps = intro_paras(intro)
    body = [answer_sec("What makes an AI image look fake?", CHECKLIST_ANSWER)]
    jump = '<p class="np-jump">%s</p>' % " ".join('<a href="#%s">%s</a>' % (slugify(t), esc(t.replace("(remove them)", "").strip())) for t, _ in secs)
    body.append(sec("How to use this checklist", "".join('<p class="ug-model-note">%s</p>' % md_inline(p) for p in ps) + jump, "use"))
    for title, block in secs:
        sid = slugify(title)
        if title.startswith("Words that cause tells"):
            items = paragraphs(block)
            inner = "".join('<p class="np-wordlist ug-answer">%s</p>' % md_inline(p) for p in items)
        elif title.startswith("The five-second review"):
            lines = block.splitlines()
            steps = [re.sub(r"^\d+\.\s*", "", ln) for ln in lines if re.match(r"^\d+\.", ln)]
            rest = [ln for ln in lines if ln.strip() and not re.match(r"^\d+\.", ln)]
            inner = '<p class="ug-model-note">%s</p><ol class="ug-checklist">%s</ol>' % (md_inline(rest[0]), "".join("<li>%s</li>" % md_inline(s) for s in steps))
            inner += "".join('<p class="ug-answer">%s</p>' % md_inline(p) for p in rest[1:])
        else:
            head, rows = parse_table(block)
            inner = stack_table(head, [[esc(r[0]), md_inline(r[1]), md_inline(r[2])] for r in rows])
        body.append(sec(title.replace("(remove them)", "").strip(), inner, sid))
    cta = ('<div class="ug-cta"><p>Fixed the brief? Test it on a portrait and review the result with the five-second review above.</p><a class="btn btn-sm" href="%s" data-out="checklist">Open the portrait generator</a></div>'
           % esc(utm("/image/portrait-generator", content="checklist")))
    body.append(sec("Check a prompt against this list", '<p class="ug-model-note">The prompt checker tests the prompt side of this list. The image side is your eyes.</p>' + cta
                    + '<p class="np-ex-actions">%s</p>' % btn("../#builder", "Open the prompt checker", ghost=True), "check"))
    body.append(author_block())
    return page("checklist/", fit(["AI Image Tells Checklist: Fix Plastic Skin" + SUFFIX], 1, 60, "title"),
                fit_desc(["Every tell that makes an AI image look fake, from pore-free skin to light from nowhere, and the prompt line that fixes each one.",
                          "Every tell that makes an AI image look fake, from pore-free skin to light from nowhere, with the prompt line that fixes each."]),
                "AI image tells checklist: what looks fake and how to fix it",
                "What makes an AI image read as AI at a glance, and the prompt line that fixes each tell. Use it to write the brief and again to review the first image.",
                "\n".join(body), examples, [("Checker", ""), ("Checklist", "checklist/")], current="checklist/")


def models_page(examples):
    intro, secs = parse_sections(read("references", "model-notes.md"))
    ps = intro_paras(intro)
    body = [answer_sec("How should you prompt each image model for realistic results?", MODELS_ANSWER)]
    body.append('<section class="ug-sec wrap" id="note"><p class="ug-small">%s</p></section>' % md_inline(ps[0]))
    for title, block in secs:
        sid = slugify(title)
        if title == "Summary":
            head, rows = parse_table(block)
            inner = stack_table(head, [[esc(r[0])] + [md_inline(c) for c in r[1:]] for r in rows])
            body.append(sec("The four model families at a glance", inner, sid))
            note = ('<p class="ug-model-note">UniqAI runs Nano Banana for image generation and editing. The notes for Flux, Midjourney and SDXL are here because the prompts are written for them, '
                    'not because UniqAI runs them.</p><div class="ug-cta"><p>Try a rewritten prompt on Nano Banana.</p><a class="btn btn-sm" href="%s" data-out="models">Open Nano Banana on UniqAI</a></div>'
                    % esc(utm("/models/nano-banana", content="models")))
            body.append('<section class="ug-sec wrap" id="uniqai">%s</section>' % note)
            continue
        items, paras = [], []
        for ln in block.splitlines():
            if ln.startswith("- "):
                items.append(ln[2:].strip())
            elif ln.strip():
                paras.append(ln.strip())
        inner = "".join('<p class="ug-answer">%s</p>' % md_inline(p) for p in paras)
        if items:
            inner += '<ul class="ug-notes">%s</ul>' % "".join("<li>%s</li>" % md_inline(i) for i in items)
        if title.startswith("Upscaling"):
            inner += ('<div class="ug-cta"><p>Need an enhancer that keeps pores? Try UniqAI\'s photo enhancer and compare skin at 100 percent before and after.</p>'
                      '<a class="btn btn-sm" href="%s" data-out="models-enhance">Open the photo enhancer</a></div>' % esc(utm("/tools/upscaler-enhancer", content="models-enhance")))
        body.append(sec(title, inner, sid))
    body.append(author_block())
    return page("models/", fit(["Flux, Midjourney, SDXL, Nano Banana Prompt Tips" + SUFFIX, "Flux, Midjourney, SDXL Realistic Prompt Tips" + SUFFIX], 1, 60, "title"),
                fit_desc(["How to deliver one realistic image brief to Flux, Nano Banana, Midjourney and SDXL, and where each model's plastic look comes from.",
                          "How to write one realistic image brief for Flux, Nano Banana, Midjourney and SDXL, and where each model's plastic look comes from."]),
                "Realistic image prompts for Flux, Nano Banana, Midjourney and SDXL",
                "The same brief, delivered four ways. Working notes on negatives, prompt style and where each model's plastic look comes from.",
                "\n".join(body), examples, [("Checker", ""), ("Models", "models/")], current="models/")


# ---------------------------------------------------------------- site files

def not_found():
    return """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found | no-plastic</title><meta name="robots" content="noindex"><link rel="icon" href="/no-plastic/assets/favicon.svg" type="image/svg+xml"><link rel="stylesheet" href="/no-plastic/site.css"></head>
<body><main class="wrap" style="padding:20vh 24px 10vh"><h1>Page not found</h1><p class="lead">That page does not exist. The prompt checker is here: <a href="/no-plastic/">no-plastic prompt checker</a>.</p>
<p class="byline">Or try: <a href="/no-plastic/examples/">before and after examples</a> · <a href="/no-plastic/checklist/">AI tells checklist</a> · <a href="/no-plastic/models/">model notes</a> · <a href="https://uniqaiapp.github.io/">all UniqAI open-source tools</a></p></main></body></html>
"""


def llms_txt(examples):
    lines = ["# no-plastic: AI image prompt checker (UniqAI, open source)", "",
             "> Free in-browser checker that scores an AI image prompt from 0 to 100 against an anti-plastic checklist, names the words that cause plastic skin and writes a rewrite skeleton. "
             "%d before and after examples scored by the same checker. Prompts never leave the browser. Code MIT. Curated by Vlad Yasinski (%s)." % (len(examples), LINKEDIN),
             "", "## Pages", "", "- [Prompt checker](%s): paste a prompt, get a score, the flagged words and a rewrite skeleton" % BASE,
             "- [Examples](%sexamples/): %d before and after prompts" % (BASE, len(examples)),
             "- [AI tells checklist](%schecklist/): what makes an AI image look fake and the prompt line that fixes each tell" % BASE,
             "- [Model notes](%smodels/): Flux, Nano Banana, Midjourney and SDXL delivery notes" % BASE,
             "", "## Examples", ""]
    for slug, b in examples.items():
        lines.append("- [%s](%sexamples/%s/): %s, score %d to %d" % (b["chip"], BASE, slug, b["rb"]["mode"], b["rb"]["score"], b["ra"]["score"]))
    lines += ["", "## Notes", "",
              "- The score is rule-based (word and pattern matching, no AI model). It tests the prompt, not the finished image.",
              "- Written for Flux, Nano Banana, Midjourney and SDXL prompts. UniqAI itself runs Nano Banana for images.",
              "- Prompt text stays in the browser; only anonymous page views, clicks and scores are counted.",
              "", "## Source", "", "- [Repository](%s): lint_prompt.py (stdlib CLI), SKILL.md, examples and references" % REPO,
              "", "## Run a prompt", "",
              "- [UniqAI Nano Banana](%s): run image prompts" % utm("/models/nano-banana", medium="llms"), ""]
    return "\n".join(lines)


def sitemap(paths):
    urls = "".join("<url><loc>%s%s</loc><lastmod>%s</lastmod></url>" % (BASE, p, SITE_UPDATED) for p in paths)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>\n' % urls


def build_pages(examples):
    pages = {"": home_page(examples), "examples/": examples_page(examples)}
    pages.update(example_pages(examples))
    pages["checklist/"] = checklist_page(examples)
    pages["models/"] = models_page(examples)
    return pages


def render_all():
    examples = load_examples()
    pages = build_pages(examples)
    files = {p + "index.html": c for p, c in pages.items()}
    files["404.html"] = not_found()
    files["llms.txt"] = llms_txt(examples)
    files["sitemap.xml"] = sitemap(list(pages))
    files["robots.txt"] = "User-agent: *\nAllow: /\n\nSitemap: %ssitemap.xml\n" % BASE
    files[".nojekyll"] = ""
    return files


def write_tree(out):
    for rel, content in render_all().items():
        dst = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
    for dirpath, _, names in os.walk(STATIC):
        for n in names:
            src = os.path.join(dirpath, n)
            dst = os.path.join(out, os.path.relpath(src, STATIC))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
    og = os.path.join(out, "assets", "social-preview.png")
    os.makedirs(os.path.dirname(og), exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "assets", "social-preview.png"), og)


def tree(root):
    out = {}
    for dirpath, _, names in os.walk(root):
        for n in names:
            p = os.path.join(dirpath, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = f.read()
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="np-site-")
    try:
        write_tree(tmp)
        new = tree(tmp)
        if "--check" in sys.argv:
            old = tree(OUT) if os.path.isdir(OUT) else {}
            stale = sorted(k for k in set(new) | set(old) if new.get(k) != old.get(k))
            if stale:
                print("docs/ is out of date, run: python3 scripts/site.py\n  " + "\n  ".join(stale))
                return 1
            print("docs/ up to date (%d files)" % len(new))
            return 0
        if os.path.isdir(OUT):
            shutil.rmtree(OUT)
        shutil.copytree(tmp, OUT)
        print("wrote %d files to docs/" % len(new))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
