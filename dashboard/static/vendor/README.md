# Vendored browser dependencies

These third-party assets are bundled so the dashboard renders with **no network
access** (air-gapped / egress-restricted containers). They were previously loaded
from CDNs; see `CHANGELOG.md` (0.1.2). All are redistributed under permissive
licenses. Do not edit the minified files — re-vendor from the upstream source
instead.

| Asset | Version | Source | License |
|-------|---------|--------|---------|
| Tailwind CSS (Play CDN standalone build, `forms` + `container-queries` plugins) | v3.4.x | https://github.com/tailwindlabs/tailwindcss | MIT |
| CodeMirror 5 (core + `markdown`/`yaml` modes, `material-darker` theme, `show-hint` addon) | 5.65.2 | https://github.com/codemirror/codemirror5 | MIT |
| Phosphor Icons (duotone, fill, bold weights; stylesheet cut down to the icons in use) | 2.1.2 | https://github.com/phosphor-icons/web | MIT |
| Outfit (400, 500, 600) | Google Fonts | https://fonts.google.com/specimen/Outfit | SIL Open Font License 1.1 |
| JetBrains Mono (400, 500) | Google Fonts | https://fonts.google.com/specimen/JetBrains+Mono | SIL Open Font License 1.1 |

MathJax and the polyfill.io shim were **removed** (unused) rather than vendored.

## Phosphor subset

`phosphor/phosphor.css` holds the font faces and only the icon rules the pages
use (the full upstream stylesheet is 400 KB for 1,500 icons per weight). The
font files are complete. To use an icon that is not in the subset, write its
classes in the page (`ph-duotone ph-<name>`, `ph-fill …` or `ph-bold …`), get
the three upstream stylesheets for the version above concatenated in the order
duotone, fill, bold (the copy that used to be vendored is in git history), and
run:

```bash
python tests/test_frontend_assets.py subset-phosphor <full-phosphor.css>
python tests/test_frontend_assets.py stamp
```

`tests/test_frontend_assets.py` fails if a page uses an icon the subset lacks.

## Tailwind

`tailwind/tailwind.min.js` is the Play CDN runtime build: it generates the CSS
in the browser and logs a "should not be used in production" warning. Replacing
it with a generated stylesheet needs a build step, which this project does not
have.
