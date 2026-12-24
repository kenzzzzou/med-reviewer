# Samplex pipeline scripts

The scripts behind two Claude skills that work as one pipeline:

- **pool/**: `pooled-question-bank`. Samplex PDFs go in. Out come the pooled bank PDF (the printable reviewer for
  classmates) and, next to it, `<PDF name>.site.json`, the same bank as data for the site.
- **site/**: `load-samplex-to-site`. The `.site.json` file goes in, and the bank is written into `public/data/*.js` and `index.html`.

This folder holds the official copies. The skills' own `scripts/` folders can be older, so when this folder exists, run
these scripts. When a run has to change a script, change it here (on a branch), so the next run starts from the fix.
Nothing in `tools/` is deployed: only `public/` is served.

## The hand-off: `<PDF name>.site.json`

`pool/build.py` writes it every time it builds the PDF (`pool/site_export.py`), from the same rows and the same
selection of repeat-version additions as the PDF. The site no longer reads the PDF back, so these steps are gone:

| Before (reading the PDF back) | Now (the data file) |
|---|---|
| A sentence split at a line or page end had to be joined back | The text arrives whole |
| Glyph maps were needed for each PDF (U+E0A1 → ±) | Real characters |
| ⚠ notes sometimes ended up as table rows | ⚠ notes are their own field |
| "Why not the others: B: …" needed letters rewritten by regex, by hand when that failed | Why-nots are stored per choice. The site names each choice by its text, and the PDF still prints "B (choice)". |
| "same as under TAG above" had to be resolved | Main rows carry the full table or diagram |
| Topic numbers had to be asked for again at load time | The lecture number (`num` in the pool config) travels in the file |

The PDF still prints exactly what it printed before, apart from the lecture numbers and any ✎ lines written for the bank.
`site/parse_bank.py` stays as the fallback for a pooled PDF that has no `.site.json` next to it.

## What stops a load (since 2026-12-24)

- **Checks are compulsory.** Last steps of the pool, in this order: `trans_check.py --check`, `build.py`, `verify.py`,
  `receipt.py`. The results travel in the `.site.json`; `load_bank.py` and `emit.py` refuse a bank without them, or one changed after
  them. `--unchecked "reason"` is for banks made before this.
- **Semester.** `"semester"` in the pool config must fit the subject on the site (`sem` in `SUBJECTS`). A subject that
  continues in 2nd sem gets its own entry (`ane2`), never a new exam folder in the old one. A bank that does not say its
  semester stops: `plan.py --semester 1` or `--semester 2`.
- **Another exam, or another question under a used tag,** is never merged into what is there. New ids are always unused ones.
- **Corrections** (`samplex-fixes/`) are used only on the question they were written for (`"for"`), and every changed answer is
  printed old → new.
- **A question that needs a case or picture it does not show** blocks, unless `"shown_ok"` gives a reason.

`python3 tools/samplex/test_samplex.py` tests all of this.

## Written parts live in the pool step

Wrong choices that nothing explains get their why-not written **once**, at pool time (`pool/structure_auto.py` fills
matching groups from sibling items, and `pool/structure_todo.py` lists the rest for writing into `structure_*.json`). Both
the PDF (marked ✎) and the site get them. A typed TGC samplex only needs the why-nots (`complete_structure: "why"`).
Mixed sources also need ★ reasons and takeaways. A why-not key can name a group: `"B,D": "are …"`.

## Tested 2026-12-13

These scripts rebuilt the Pharma 2nd Shifting bank (750 items → 560) and the Patho 2nd Shifting bank (452 → 351) from
the saved decisions, then loaded them through the data file against this repo:

- Pharma: 560/560 questions, choices and answers identical to the live site, so study progress is kept. With the stored
  polish, 557/560 rationales are identical: 2 fix a word the PDF had broken at a line end, and 1 names a diagram file differently.
  With no site-side polish, 469/560 rows pass the house-style check, compared with 2/560 when the PDF was read back.
- Patho: 351/351 questions identical. 30 rationales gain a ★ reason, moved from their first bullet.
- `ui_check.py` passes with dotted topic numbers (10.1, 14.2).
