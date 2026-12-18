"""
Tests for the settings registry and the references data.

Run:  python test_settings_references.py
"""
import importlib
from twitch_torque import settings as S
from twitch_torque import references as R

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')


# ── Every setting must actually reach the module it claims to own ────────
for s in S.SETTINGS:
    try:
        v = S.get(s.key)
    except Exception as exc:
        fails.append(f'{s.key}: get() raised {exc}')
        continue
    if v != s.default:
        fails.append(f'{s.key}: initial value {v!r} != declared default '
                     f'{s.default!r} (registry and module disagree)')

# ── Writing a value must be visible in the owning module ─────────────────
S.set_value('plateau_min_ratio', 0.85)
exp = importlib.import_module('twitch_torque.exporter_va_v2')
insp = importlib.import_module('twitch_torque.inspector')
check('exporter sees new plateau threshold', exp.PLATEAU_MIN_RATIO, 0.85)
check('inspector uses the exporter rule', insp.TwitchInspectorWindow._plateau_ratio.__doc__.startswith('(ratio, warning)'), True)

S.set_value('filter_lp', 30.0)
filt = importlib.import_module('twitch_torque.filters')
check('filter dict updated', filt.DEFAULT_FILTER_SETTINGS['lp'], 30.0)
fn = filt.build_filter_fn(filt.DEFAULT_FILTER_SETTINGS, 1000.0)
check('filter still builds', fn is not None, True)

S.set_value('auto_apply_flip', True)
flip = importlib.import_module('twitch_torque.flip_polarity_v2')
check('flip module updated', flip.AUTO_APPLY_WHEN_DECISIVE, True)

# ── Bounds are enforced ──────────────────────────────────────────────────
check('clamped above', S.set_value('plateau_min_ratio', 5.0), 1.0)
check('clamped below', S.set_value('plateau_min_ratio', -3.0), 0.0)
check('int coerced', S.set_value('filter_order', 3.7), 3)

# ── Provenance must name every analysis-affecting setting ────────────────
S.set_value('plateau_min_ratio', 0.75)
txt = S.provenance_text()
for s in S.SETTINGS:
    if s.affects_analysis and s.label not in txt:
        fails.append(f'provenance omits analysis setting: {s.label}')
if 'CHANGED from default' not in txt:
    fails.append('provenance does not mark a changed value')

# ── Round-trip through disk ──────────────────────────────────────────────
import tempfile, os
tmp = tempfile.mkdtemp(prefix='tt_set_')
S.set_value('plateau_min_ratio', 0.72)
p = S.save(tmp)
check('config written', bool(p) and os.path.isfile(p), True)
S.set_value('plateau_min_ratio', 0.99)
S.load(tmp)
check('config round-trips', S.get('plateau_min_ratio'), 0.72)

# Restore defaults so other tests in the same session are unaffected.
for s in S.SETTINGS:
    S.set_value(s.key, s.default)
check('defaults restored', S.get('plateau_min_ratio'), 0.80)
check('nothing non-default', S.changed_from_default(), {})

# ── References must be complete and well-formed ──────────────────────────
need = ('key', 'topic', 'authors', 'year', 'title', 'journal', 'locator',
        'note')
seen = set()
for r in R.REFERENCES:
    for f in need:
        if not r.get(f):
            fails.append(f'reference {r.get("key")!r} missing {f}')
    if r['key'] in seen:
        fails.append(f'duplicate reference key {r["key"]}')
    seen.add(r['key'])
    if not str(r['year']).isdigit():
        fails.append(f'reference {r["key"]}: year {r["year"]!r} not numeric')

for g in R.GUIDANCE:
    for f in ('heading', 'body', 'basis'):
        if not g.get(f):
            fails.append(f'guidance {g.get("heading")!r} missing {f}')

check('has the corrected-VA source', 'strojnik1998' in seen, True)
check('has the reliability source', 'behrens2017' in seen, True)
check('has the RFD source', 'maffiuletti2016' in seen, True)

# ── No unverified identifier may be displayed ────────────────────────────
# A DOI written from memory is worse than none: it looks authoritative and
# resolves to the wrong paper. Two were wrong on the first pass, so this is
# pinned rather than trusted.
for r in R.REFERENCES:
    if r.get('doi') and not r.get('verified'):
        fails.append(f'{r["key"]}: DOI shown but not marked verified')
    if r.get('verified') and not r.get('doi'):
        fails.append(f'{r["key"]}: marked verified but carries no DOI')
    if r.get('doi') and not r['doi'].startswith('10.'):
        fails.append(f'{r["key"]}: DOI {r["doi"]!r} is not a DOI')
    if r.get('pmid') and not str(r['pmid']).isdigit():
        fails.append(f'{r["key"]}: PMID {r["pmid"]!r} is not numeric')

# The two the user caught, pinned by value.
byk = {r['key']: r for r in R.REFERENCES}
check('Folland DOI corrected', byk['folland2007']['doi'],
      '10.1016/j.jelekin.2006.04.008')
check('Allen DOI corrected', byk['allen1995']['doi'],
      '10.1002/mus.880180605')
check('Hamada DOI restored', byk['hamada2000']['doi'],
      '10.1152/jappl.2000.88.6.2131')
check('Hamada PMID', byk['hamada2000']['pmid'], '10846027')

# Every entry should now carry a verified DOI. If a future addition does
# not, it must say so rather than show one, which the loop above enforces.
check('all references verified',
      sorted(r['key'] for r in R.REFERENCES if not r.get('verified')), [])

# ── Links ────────────────────────────────────────────────────────────────
# Built from the stored DOI, so a corrected DOI cannot leave a stale link
# pointing at the old paper.
for r in R.REFERENCES:
    u = R.doi_url(r)
    if r.get('doi'):
        if u != f"https://doi.org/{r['doi']}":
            fails.append(f'{r["key"]}: doi_url {u!r} does not match its DOI')
    elif u:
        fails.append(f'{r["key"]}: doi_url returned {u!r} with no DOI')

    pu = R.pubmed_url(r)
    if r.get('pmid'):
        if pu != f"https://pubmed.ncbi.nlm.nih.gov/{r['pmid']}/":
            fails.append(f'{r["key"]}: pubmed_url {pu!r} wrong')
    elif pu:
        fails.append(f'{r["key"]}: pubmed_url returned {pu!r} with no PMID')

check('missing ref yields no link', R.doi_url({}), '')
check('missing ref yields no pubmed link', R.pubmed_url(None), '')
check('link tracks a corrected DOI',
      R.doi_url({'doi': '10.1016/j.jelekin.2006.04.008'}),
      'https://doi.org/10.1016/j.jelekin.2006.04.008')

# Link tags must be unique per reference, or every link in the widget would
# open whichever URL was bound last.
tags = [f"{r['key']}_doi" for r in R.REFERENCES if r.get('doi')]
tags += [f"{r['key']}_pmid" for r in R.REFERENCES if r.get('pmid')]
check('link tag ids unique', len(tags), len(set(tags)))

txt = R.as_plain_text()
for frag in ('REFERENCES', 'GUIDANCE', 'Strojnik', 'Behrens', 'Maffiuletti',
             'verify against the primary source'):
    if frag not in txt:
        fails.append(f'plain-text export missing {frag!r}')

print(f'{len(R.REFERENCES)} references, {len(R.GUIDANCE)} guidance entries, '
      f'{len(S.SETTINGS)} settings '
      f'({sum(1 for s in S.SETTINGS if s.affects_analysis)} analysis-affecting)')
print('ALL CHECKS PASSED' if not fails
      else 'FAILURES:\n  ' + '\n  '.join(fails))

if fails and __name__ == '__main__':
    raise SystemExit(1)
