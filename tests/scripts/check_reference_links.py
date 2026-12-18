"""
Builds the real References tab in a hidden Tk window and checks that every
DOI/PMID is actually a bound, clickable tag.

A link that renders but has no binding looks identical to one that works,
so this asserts the bindings exist rather than eyeballing the colour.

Run:  python test_reference_links.py
"""
import tkinter as tk
from twitch_torque import references as R
from twitch_torque.references_tab import ReferencesMixin

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


class Stub(ReferencesMixin):
    def __init__(self, root):
        self.root = root

    def _log(self, *_a):
        pass


root = tk.Tk()
root.withdraw()
frame = tk.Frame(root)
s = Stub(root)

# Build only the citations pane, which is where the links live.
s._build_citations(frame)
txt = [w for w in frame.winfo_children()[0].winfo_children()
       if isinstance(w, tk.Text)][0]

names = set(txt.tag_names())
expected_doi = [f"link_{r['key']}_doi" for r in R.REFERENCES if r.get('doi')]
expected_pmid = [f"link_{r['key']}_pmid" for r in R.REFERENCES if r.get('pmid')]

missing = [t for t in expected_doi + expected_pmid if t not in names]
check('every DOI/PMID has a link tag', missing, [])

def bound_sequences(widget, tag):
    """Sequences bound to *tag*.

    Text.tag_bind() cannot be called with only a tag in this Tk, so this
    asks Tcl directly, which is what the query form maps to anyway.
    """
    res = widget.tk.call(widget._w, 'tag', 'bind', tag)
    if isinstance(res, str):
        return res.split()
    return [str(x) for x in res]


# Each link tag must carry a Button-1 binding, or clicking does nothing.
unbound = [t for t in expected_doi + expected_pmid
           if '<Button-1>' not in bound_sequences(txt, t)]
check('every link tag is clickable', unbound, [])

nohover = [t for t in expected_doi + expected_pmid
           if '<Enter>' not in bound_sequences(txt, t)]
check('every link tag changes the cursor', nohover, [])

# The DOI text itself must appear, and be inside its own tag.
for r in R.REFERENCES:
    if not r.get('doi'):
        continue
    tag = f"link_{r['key']}_doi"
    rng = txt.tag_ranges(tag)
    if not rng:
        fails.append(f'{r["key"]}: link tag covers no text')
        continue
    shown = txt.get(rng[0], rng[1])
    if shown != r['doi']:
        fails.append(f'{r["key"]}: link text {shown!r} != DOI {r["doi"]!r}')

check('widget is read-only', str(txt.cget('state')), 'disabled')
print(f'{len(expected_doi)} DOI links, {len(expected_pmid)} PMID links')
print('ALL CHECKS PASSED' if not fails
      else 'FAILURES:\n  ' + '\n  '.join(fails))
root.destroy()

if fails and __name__ == '__main__':
    raise SystemExit(1)
