"""The generated site: docs/ is current, SEO limits hold, uniqai.app links are tagged, and the in-browser linter matches the Python one."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import lint_prompt as lp  # noqa: E402

# the module name `site` clashes with the stdlib, so load it by path
_spec = importlib.util.spec_from_file_location("np_site", os.path.join(ROOT, "scripts", "site.py"))
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)

DOCS = os.path.join(ROOT, "docs")
ALLOWED = {"/", "/models/nano-banana", "/image/portrait-generator", "/image/text-to-image", "/image/photo-editor",
           "/tools/upscaler-enhancer", "/tools/object-remover", "/tools/background-changer", "/tools/ai-prompt-generator"}


def pages():
    out = {}
    for d, _, names in os.walk(DOCS):
        for n in names:
            if n.endswith(".html") and n != "404.html":
                p = os.path.join(d, n)
                out[os.path.relpath(p, DOCS)] = open(p, encoding="utf-8").read()
    return out


def meta(h, name):
    m = re.search(r'<meta name="%s" content="([^"]*)"' % name, h)
    return m.group(1) if m else ""


class TestSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = pages()

    def test_docs_up_to_date(self):
        self.assertEqual(subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "site.py"), "--check"], capture_output=True, text=True).returncode, 0)

    def test_page_count_and_files(self):
        self.assertEqual(len(self.pages), 13)
        for f in ("llms.txt", "sitemap.xml", "robots.txt", ".nojekyll", "404.html", "site.css", "site.js", "checker.js", S.INDEXNOW_KEY + ".txt"):
            self.assertTrue(os.path.exists(os.path.join(DOCS, f)), f)
        self.assertEqual(open(os.path.join(DOCS, S.INDEXNOW_KEY + ".txt")).read(), S.INDEXNOW_KEY)

    def test_seo_limits(self):
        titles, descs = set(), set()
        for p, h in self.pages.items():
            t = re.search(r"<title>(.*?)</title>", h).group(1)
            d = meta(h, "description")
            self.assertLessEqual(len(t), 60, p)
            self.assertTrue(t.endswith(" | no-plastic"), p)
            self.assertTrue(100 <= len(d) <= 150, "%s %d" % (p, len(d)))
            self.assertEqual(h.count("<h1>"), 1, p)
            titles.add(t)
            descs.add(d)
        self.assertEqual(len(titles), len(self.pages))
        self.assertEqual(len(descs), len(self.pages))

    def test_answer_blocks(self):
        for p, h in self.pages.items():
            m = re.search(r'<p class="ug-answer">(.*?)</p>', h)
            self.assertTrue(m, p)
            self.assertTrue(40 <= len(re.sub("<[^>]+>", "", m.group(1)).split()) <= 60, p)

    def test_faqpage_only_on_home(self):
        for p, h in self.pages.items():
            self.assertEqual("FAQPage" in h, p == "index.html", p)

    def test_uniqai_links_tagged(self):
        n = 0
        for p, h in self.pages.items():
            for m in re.finditer(r'<a [^>]*href="(https://uniqai\.app[^"]*)"[^>]*>', h):
                n += 1
                url = m.group(1).replace("&amp;", "&")
                self.assertIn("utm_source=github&utm_medium=pages&utm_campaign=no-plastic", url, p)
                self.assertIn("data-out=", m.group(0), p)
                self.assertNotIn("nofollow", m.group(0), p)
                self.assertIn(re.match(r"https://uniqai\.app(/[^?]*)", url).group(1), ALLOWED, p)
        self.assertGreater(n, 10)

    def test_no_false_model_claims(self):
        for p, h in self.pages.items():
            text = re.sub("<[^>]+>", " ", h)
            for m in re.finditer(r"UniqAI[^.]{0,80}\b(runs|offers|renders|uses)[^.]{0,80}\b(Flux|Midjourney|SDXL)", text):
                self.fail("%s: %s" % (p, m.group(0)))

    def test_example_pages_have_real_scores(self):
        for slug, b in S.load_examples().items():
            h = self.pages[os.path.join("examples", slug, "index.html")]
            self.assertIn("%d/100" % lp.lint(b["before"])["score"], h)
            self.assertIn("%d/100" % lp.lint(b["after"])["score"], h)

    def test_privacy_and_author(self):
        for p, h in self.pages.items():
            self.assertIn("never leave", h, p)
            self.assertIn("Vlad Yasinski", h, p)
            self.assertIn("https://github.com/hablamusic", h, p)


EDGE = [
    "a photo", "Portrait of a woman, 85mm, soft window light --no plastic, blur --ar 3:2 --v 6",
    "A man in a cafe, window light from camera left, 50mm.\nNegative: lowres, bad anatomy, extra fingers, watermark",
    "A woman reading, no plastic skin, without airbrushing, not smooth, never glossy, flawless skin, 8k masterpiece",
    "Портрет девушки 😀 в кафе, мягкий свет из окна, 85mm, поры кожи, без глянца 🙂 İstanbul ışık",
    " ".join("word%d" % i for i in range(200)),
    "woman, red hair, blue eyes, smiling, cafe, bokeh, 8k, detailed, sharp, cinematic, masterpiece, trending, best quality",
    "soft window light from the left, soft window light from the left, soft window light from the left again",
    "Remove the man in the background and keep the face exactly the same, same framing, no halos",
    "Make the skin smooth and flawless and enhance it, regenerate the face, beautiful, stunning",
    "Portrait of a woman by a window, 85mm, soft light. " + " ".join("detail%d" % i for i in range(450)),
    "", "   ", "Ultra-realistic 8K hyper-detailed beautiful stunning flawless perfect skin, nice lighting, good vibes, amazing, shot on Kodak Portra 400 at golden hour",
]


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestParity(unittest.TestCase):
    def test_js_matches_python(self):
        ex = S.load_examples()
        texts = []
        for b in ex.values():
            texts += [b["before"], b["after"]]
        texts += EDGE
        jobs = [[t, m] for t in texts for m in ("auto", "generate", "edit")]
        out = subprocess.run(["node", os.path.join(ROOT, "tests", "parity.js")], input=json.dumps({"data": S.data_json(ex), "texts": jobs}),
                             capture_output=True, text=True, check=True).stdout
        res = json.loads(out)
        self.assertEqual(len(res), len(jobs))
        for (text, mode), got in zip(jobs, res):
            py = lp.lint(text, mode)
            js = got["result"]
            tag = "%r %s" % (text[:50], mode)
            self.assertEqual((js["score"], js["mode"], js["words"], js["grade"]), (py["score"], py["mode"], py["words"], py["grade"]), tag)
            self.assertEqual([(c["id"], c["ok"], c["matches"]) for c in js["coverage"]], [(c["id"], c["ok"], c["matches"]) for c in py["coverage"]], tag)
            self.assertEqual([(f["id"], f["matches"], f["penalty"], f["severity"]) for f in js["flags"]],
                             [(f["id"], f["matches"], f["penalty"], f["severity"]) for f in py["flags"]], tag)
            self.assertEqual(got["skeleton"], S.skeleton(py), tag)
            self.assertEqual(got["html"], S.report_html(py), tag)


if __name__ == "__main__":
    unittest.main()
