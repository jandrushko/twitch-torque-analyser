"""
twitch_torque.references
~~~~~~~~~~~~~~~~~~~~~~~~
Citations for the methods this tool implements, plus guidance that bears on
the settings.

Every entry here was checked against a published source rather than written
from memory. Where something is a judgement rather than a citable finding it
says so. Verify against the primary source before any of it reaches a
manuscript: these are bibliographic details and paraphrased conclusions, not
a substitute for reading the papers.
"""

from __future__ import annotations

# (key, authors, year, title, journal, locator, doi_or_note)
REFERENCES = [
    dict(
        key="merton1954",
        topic="Twitch interpolation — origin",
        authors="Merton PA",
        year="1954",
        title="Voluntary strength and fatigue",
        journal="Journal of Physiology",
        locator="123(3): 553–564",
        doi="10.1113/jphysiol.1954.sp005070",
        verified=True,
        note="The original description of superimposing a stimulus on a "
             "voluntary contraction to quantify a neural deficit. Everything "
             "the VA columns do descends from this.",
    ),
    dict(
        key="gandevia2001",
        topic="Voluntary activation — review",
        authors="Gandevia SC",
        year="2001",
        title="Spinal and supraspinal factors in human muscle fatigue",
        journal="Physiological Reviews",
        locator="81(4): 1725–1789",
        doi="10.1152/physrev.2001.81.4.1725",
        verified=True,
        note="Standard reference for voluntary activation and central "
             "fatigue. Defines central fatigue as a progressive reduction in "
             "voluntary activation during exercise.",
    ),
    dict(
        key="strojnik1998",
        topic="Corrected VA formula (VA_percent_corrected)",
        authors="Strojnik V, Komi PV",
        year="1998",
        title="Neuromuscular fatigue after maximal stretch-shortening cycle "
              "exercise",
        journal="Journal of Applied Physiology",
        locator="84(1): 344–350",
        doi="10.1152/jappl.1998.84.1.344",
        verified=True,
        note="Source of the corrected formula: VA = (1 − SIT × (Tb/MVT) / "
             "control twitch) × 100, where Tb is the torque immediately "
             "before the superimposed twitch. Used a superimposed DOUBLE "
             "twitch during sustained maximal knee extension, which matches "
             "the F-coded doublet protocol here.",
    ),
    dict(
        key="behrens2017",
        topic="Reliability of the corrected formula",
        authors="Behrens M, Husmann F, Gube M, Felser S, Weippert M, "
                "Bruhn S, Zschorlich V, Mau-Moeller A",
        year="2017",
        title="Intersession reliability of the interpolated twitch technique "
              "applied during isometric, concentric, and eccentric actions "
              "of the human knee extensor muscles",
        journal="Muscle & Nerve",
        locator="56(2): 324–327",
        doi="10.1002/mus.25498",
        verified=True,
        note="Paired supramaximal stimuli to the femoral nerve, knee "
             "extensors, 70° knee flexion. Isometric %VA reliable with "
             "ICC = 0.89 and CV = 4.1%. The closest published match to this "
             "protocol, and the citation to use for measurement error.",
    ),
    dict(
        key="folland2007",
        topic="Limitations of the standard VA formula",
        authors="Folland JP, Williams AG",
        year="2007",
        title="Methodological issues with the interpolated twitch technique",
        journal="Journal of Electromyography and Kinesiology",
        locator="17(3): 317–327",
        doi="10.1016/j.jelekin.2006.04.008",
        pmid="16798011",
        verified=True,
        note="The critique that motivates the corrected formula: the "
             "stimulus is not always delivered at the instant of maximal "
             "torque. Cite alongside Strojnik & Komi when justifying the "
             "correction.",
    ),
    dict(
        key="herbert1999",
        topic="Non-linearity of the twitch–force relationship",
        authors="Herbert RD, Gandevia SC",
        year="1999",
        title="Twitch interpolation in human muscles: mechanisms and "
              "implications for measurement of voluntary activation",
        journal="Journal of Neurophysiology",
        locator="82(5): 2271–2283",
        doi="10.1152/jn.1999.82.5.2271",
        verified=True,
        note="The limitation the correction does NOT fix. At high "
             "contraction intensities the superimposed twitch flattens, so "
             "a large change in excitation produces only a small force "
             "change. Relevant whenever VA is near ceiling.",
    ),
    dict(
        key="maffiuletti2016",
        topic="Rate of force / torque development (RFD columns)",
        authors="Maffiuletti NA, Aagaard P, Blazevich AJ, Folland J, "
                "Tillin N, Duchateau J",
        year="2016",
        title="Rate of force development: physiological and methodological "
              "considerations",
        journal="European Journal of Applied Physiology",
        locator="116(6): 1091–1116",
        doi="10.1007/s00421-016-3346-6",
        verified=True,
        note="Narrative review with practical recommendations. Notes that "
             "early-phase RFD is considerably less reliable than MVC force "
             "and needs a strict methodological approach. The reference for "
             "the RFD_0_Xms and RFD_A_Bms columns.",
    ),
    dict(
        key="allen1995",
        topic="Reliability of twitch interpolation",
        authors="Allen GM, Gandevia SC, McKenzie DK",
        year="1995",
        title="Reliability of measurements of muscle strength and voluntary "
              "activation using twitch interpolation",
        journal="Muscle & Nerve",
        locator="18(6): 593–600",
        doi="10.1002/mus.880180605",
        pmid="7753121",
        verified=True,
        note="Earlier reliability work on the uncorrected technique.",
    ),
    dict(
        key="hamada2000",
        topic="Potentiated twitch / post-activation potentiation",
        authors="Hamada T, Sale DG, MacDougall JD, Tarnopolsky MA",
        year="2000",
        title="Postactivation potentiation, fiber type, and twitch "
              "contraction time in human knee extensor muscles",
        journal="Journal of Applied Physiology",
        locator="88(6): 2131–2137",
        doi="10.1152/jappl.2000.88.6.2131",
        pmid="10846027",
        verified=True,
        note="Background for why the control twitch is taken AFTER the MVC "
             "and why the interval matters: potentiation decays, so the "
             "delay between MVC and control twitch is part of the method.",
    ),
]


# ── Guidance ─────────────────────────────────────────────────────────────────
# Each entry: (heading, body, basis)
#
# "basis" is deliberately explicit about where each recommendation comes
# from. Literature-backed, measured on this dataset, and reasoned judgement
# are three different levels of confidence and should not be presented as
# one.

GUIDANCE = [
    dict(
        heading="Report both VA columns, and say which is primary",
        body=(
            "VA_percent and VA_percent_corrected differ only by the factor "
            "Tb/MVT. The shift is (100 − VA) × (1 − Tb/MVT), so it grows "
            "both as the stimulus lands further below peak AND as voluntary "
            "activation falls. At a plateau ratio of 0.95 and VA of 95% the "
            "correction is about 0.25 percentage points; at a ratio of 0.82 "
            "and VA of 70% it is about 5.6 points.\n\n"
            "That means the correction matters most where activation is "
            "lowest, which in an immobilisation study is where the effect "
            "is expected. Decide which column is primary before looking at "
            "group results, and report the other as a sensitivity check."
        ),
        basis="Literature (Strojnik & Komi 1998; Folland & Williams 2007) "
              "plus arithmetic.",
    ),
    dict(
        heading="The correction does not fix non-linearity",
        body=(
            "The interpolated twitch assumes the evoked twitch scales "
            "linearly with voluntary force. Most studies report that this "
            "relationship is actually non-linear, and the superimposed "
            "twitch flattens at 80–100% MVC. Where VA is near ceiling, "
            "small differences between conditions may not be detectable "
            "regardless of which formula is used. The correction addresses "
            "WHEN the stimulus landed, not what it measures."
        ),
        basis="Literature (Herbert & Gandevia 1999).",
    ),
    dict(
        heading="Plateau threshold is an exclusion criterion",
        body=(
            "Plateau_Warning sets Overall_Quality = FLAG, and Stage 2 drops "
            "flagged trials from the primary group summary. So this "
            "threshold decides which data reach the result.\n\n"
            "Measured on 510 MVC trials from this study (ses-2 and ses-3), "
            "the plateau ratio ran median 0.951 and p10 0.815. A threshold "
            "of 0.90 flagged 26% of trials; 0.80 flags about 9%. The "
            "default is 0.80 on the reasoning that a stimulus at 92% of "
            "peak is a trial to correct, not a trial to discard.\n\n"
            "Whatever you choose, fix it before seeing group results. The "
            "value used is written into every metric definitions file."
        ),
        basis="Measured on this dataset; the choice of where to draw the "
              "line is a judgement.",
    ),
    dict(
        heading="Filtering: low-pass only",
        body=(
            "The default is a 50 Hz low-pass, 2nd order Butterworth, "
            "applied zero-phase (filtfilt), so there is no phase shift and "
            "the effective order is doubled. Twitch and MVC torque are "
            "mechanical signals an order of magnitude slower than 50 Hz, so "
            "this removes transducer and mains noise without touching the "
            "signal of interest.\n\n"
            "High-pass filtering torque is normally wrong: torque has real "
            "DC content, and a high-pass removes part of the measurement "
            "rather than noise. The default is 0 (off).\n\n"
            "Filter choice matters more for RFD than for peak amplitudes, "
            "because differentiating amplifies high-frequency noise. If you "
            "report RFD, state the filter in the methods."
        ),
        basis="Standard signal-processing reasoning plus Maffiuletti et al. "
              "2016 on RFD methodology. Not a specific cut-off "
              "recommendation from that paper.",
    ),
    dict(
        heading="Early-phase RFD is the least reliable thing here",
        body=(
            "RFD measures, especially in the early contraction phase, can "
            "be significantly less reliable than MVC force, and need a "
            "strict methodological approach. Treat RFD_0_30ms and "
            "RFD_0_50ms with more caution than the later windows, and "
            "consider whether your trial count supports them."
        ),
        basis="Literature (Maffiuletti et al. 2016).",
    ),
    dict(
        heading="Control twitch timing is part of the method",
        body=(
            "The control twitch is taken after the MVC so that it is "
            "potentiated. Potentiation decays, so the interval matters: a "
            "control twitch delivered much later is a smaller denominator "
            "and inflates VA.\n\n"
            "This tool measures that interval from MVC OFFSET and records "
            "it in VA_Control_Gap, with VA_Gap_Reference saying which "
            "landmark was used. In this study the protocol target was 5 s "
            "and the observed range was 1.8 to 8.4 s. Report the interval "
            "in the methods."
        ),
        basis="Literature (Hamada et al. 2000 for potentiation) plus "
              "measurement on this dataset.",
    ),
    dict(
        heading="Polarity is a recorded decision, not a warning",
        body=(
            "On an isokinetic dynamometer the sign of the torque depends on "
            "which limb is being tested, so a negative-going trace is "
            "expected rather than a fault. About 43% of the files in this "
            "study are inverted.\n\n"
            "The flip decision is stored in the session JSON so a re-run "
            "reproduces it. A session saved before that was recorded is "
            "ambiguous, and the re-run refuses those rather than guessing, "
            "because an upside-down trace still produces a full set of "
            "plausible numbers."
        ),
        basis="Measured on this dataset; the handling is a design decision.",
    ),
]


def doi_url(ref) -> str:
    """Resolver URL for a reference's DOI, or '' if it has none.

    Built from the stored DOI rather than kept as a second field, so a
    corrected DOI cannot leave a stale link pointing at the old paper.
    """
    d = (ref or {}).get('doi') or ''
    return f"https://doi.org/{d}" if d else ""


def pubmed_url(ref) -> str:
    p = str((ref or {}).get('pmid') or '')
    return f"https://pubmed.ncbi.nlm.nih.gov/{p}/" if p else ""


def as_plain_text() -> str:
    """The whole thing as text, for export."""
    out = ["TWITCH TORQUE ANALYSER — REFERENCES AND GUIDANCE", "=" * 72, ""]
    out.append("REFERENCES")
    out.append("-" * 72)
    for r in REFERENCES:
        out.append(f"\n[{r['topic']}]")
        out.append(f"{r['authors']} ({r['year']}). {r['title']}. "
                   f"{r['journal']}, {r['locator']}.")
        if r.get('doi'):
            out.append(f"doi: {r['doi']}")
            out.append(f"     {doi_url(r)}")
            if r.get('pmid'):
                out.append(f"PMID: {r['pmid']}")
                out.append(f"     {pubmed_url(r)}")
        else:
            out.append("DOI not verified — look it up before citing")
        out.append(f"  {r['note']}")
    out += ["", "", "GUIDANCE", "-" * 72]
    for g in GUIDANCE:
        out.append(f"\n{g['heading']}")
        out.append(g['body'])
        out.append(f"  [Basis: {g['basis']}]")
    out += ["", "-" * 72,
            "Bibliographic details were checked against published sources, "
            "but verify against the primary source before citing."]
    return "\n".join(out)
