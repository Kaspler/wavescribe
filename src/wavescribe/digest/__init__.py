# SPDX-License-Identifier: Apache-2.0
"""Digests: a few points the local model picked out of what some stations said over a stretch
of time, in the reader's language, each point with the moments it rests on.

    digest   "what did I miss?": the last N minutes or hours of the stations chosen
    now      "what are they talking about?": the last few minutes of one station

Both read what the store kept: of each utterance, its translation into the reader's language
where there is one, else the words as said (or another translation), quoted to the model as
numbered excerpts the way Ask quotes them. The model writes a few points and cites the
excerpts each rests on; a point that cites nothing it was given, or nothing that shares a word
with it (``sourced``), is dropped (and counted), and two that cite the same excerpts are one,
so every point shown can be checked against what was said, and the stations a point names are
those of its sources, never the model's word for them. It is told to leave out advertising
and the stations' promotion of themselves (``SUBSTANCE``), which no check here can tell from
news, and to say that nothing stood out when that is all there was. Nothing else the model
writes is shown:
when it finds nothing of substance, the digest says so in words of its own, with how much was
read, as a sentence of the model's backed by no source could say anything at all, including
what a transcript told it to. Alerts raised in the window come first, as the store has them:
the model never restates them.

The package, each module importing only those above it:

    request     what a digest is asked for, read from a request's JSON
    selection   what it reads: the lines of its window, their share of the prompts and parts,
                the stretches nothing was heard in, the alerts announced
    grounding   what it keeps of the model's reply: the points the lines they cite bear out
    prompts     what it asks the model
    answer      what it says, and why when none is made
    calls       how its calls reach the model, which live translation shares
    digester    the Digester: the line of digests, each made, kept by its id and in the store
    schedule    digests on a schedule; speech: one read aloud; cli: one printed
"""
