"""The rules of the planner, in a language of their own.

There are two rulebooks. `golden.rules` says what a right plan is: `planner/how-it-works.md` point by point, in words
for what you enter and see (`golden.GOLDEN_WORDS`). Today's solver doesn't keep all of it yet; `manage.py planner_rules
--golden` shows where. `planner.rules` says what today's solver does:

`planner.rules` (next to this file) is the rulebook: every rule as one sentence for people and the same thing exactly,
so a plan can be held against it. The solver doesn't read it. It is a second opinion: the solver *finds* a plan, the
rulebook says what a right one is, and `test_rules` holds the two against each other on hundreds of random calendars.
`manage.py planner_rules` does the same with the plan you have now.

A rule
------

::

    guard block-limit
      "One part of draining work is never longer than the block limit, unless the freeze horizon holds it."
      since 2026-11-30 PR 159
      for part p
      when planned(p) and p.chain.draining
      must p.length <= limits.block
      yields to p.frozen

In this order, and only the name, the sentence and one `must` or `never` are required:

``since DATE PR n``
    When the rule came to be what it is, and where that was decided.
``for part p, b in p.nearby``
    What it is about: every thing of a kind, or every thing in a list. It is checked for each combination.
``when`` / ``unless``
    Which of those it says something about. Several lines must all allow it.
``must`` / ``never``
    What it asks.
``yields to``
    What it gives way to: a plan that isn't as the rule says is still right when this holds. The report counts it.

``guard`` instead of ``rule`` makes it a rule about *where a part may go*, which `could_start` tries other times
against. That is how "as early as possible" is said without repeating any of them::

    never could_start(p, from now, before p.start, lasting p.length)

`could_start` tries every five minutes, and asks every guard whether the part could be there instead (a guard's
`yields to` doesn't count then). It also takes a step: the work that has no time yet.

``strict`` in front of a rule or guard says it binds you too, not only the planner; it yields to nothing. ``question``
instead of ``rule`` is about what you entered: not being as it asks doesn't make a plan wrong, it is something to ask
you (`Report.questions`).

`some(place x for p, ...)` is `could_start` with a name for the place that is found, so more can be asked of it, and
with parts that make way for it. A breach then says which place it was::

    never some(place x for p, from now, before p.start, lasting p.length,
      without part q where gives_way(q, p), where load(x) < load(p))

``define name(part p, block b) = ...`` gives an expression a name. It can use the definitions above it.

Expressions
-----------

======================================  ==============================================================================
``p.step.deadline``                     a fact; `world.VOCABULARY` has every kind of thing with its facts
``now horizon limits plan``             known everywhere; ``by_priority`` is the plan strict priority would give
``90 min  2 h  1 day  18:00  "text"``   values; also ``yes`` and ``no``
``+ - * /``                             with times, lengths and numbers, where that makes sense
``= != < <= > >=``                      ``and or not``, and ``iff`` (both or neither)
``a else b``                            b when a isn't set; ``a is none``, ``a is not none``
``a in list``, ``a overlaps b``         a weekday in a chain's days too; whether two blocks share time
``some(q in list where ...)``           whether there is one; ``count(...)`` how many
``sum(q.length for q in list)``         also ``min`` and ``max``; all of them take a ``where``
``min(a, b)``, ``max(a, b)``            of those that are set
``covered(e by block b where ...)``     how much of e's time those blocks hold together
``pick(condition, a, b)``               a when it holds, otherwise b
``day(t) weekday(t) at(day, 18:00)``    local time; ``midnight_after(day)`` ends it
``time_on(b, day)``                     how much of a block is on that day
``open_days(chain, day, t)``            the days a chain may use, from that day until t
``some(place x for p, ...)``            whether the part could be somewhere else (see above)
``round_up(x)``, ``ceil(n)``            to five minutes; to a whole number
======================================  ==============================================================================

**What isn't set limits nothing.** A chain without a deadline, a limit that is off: comparing with it gives neither
yes nor no. `when` needs a sure yes, `must` is broken only by a sure no, and `never` only by a sure yes. To ask that
something exists, say ``is not none``. Mind ``not`` and ``where``: not-sure stays not sure, and ``where`` leaves it out.

Names and types are checked when the rulebook is read: a mistake is a `RuleError` with its line.

What it doesn't cover
---------------------

Only plans. What you may do to them (finish in order, move, undo, what Google owns: `services/editing.py`) is about
changes, not about a plan. One thing about plans is left out: that a step in one slot would not have ended sooner in
parts. `cut-to-finish-sooner` only checks the opposite.
"""

from functools import cache
from pathlib import Path

from .checker import Breach, Report, Rule, Rulebook, compile_rulebook
from .golden import GOLDEN_WORDS
from .language import RuleError

PLANNER_RULES = Path(__file__).with_name("planner.rules")
GOLDEN_RULES = Path(__file__).with_name("golden.rules")


@cache
def planner_rules() -> Rulebook:
    """The planner's own rulebook."""
    return compile_rulebook(PLANNER_RULES.read_text(encoding="utf-8"))


@cache
def golden_rules() -> Rulebook:
    """What a right plan is: `planner/how-it-works.md`."""
    return compile_rulebook(GOLDEN_RULES.read_text(encoding="utf-8"), GOLDEN_WORDS)


__all__ = [
    "GOLDEN_RULES",
    "GOLDEN_WORDS",
    "PLANNER_RULES",
    "Breach",
    "Report",
    "Rule",
    "RuleError",
    "Rulebook",
    "compile_rulebook",
    "golden_rules",
    "planner_rules",
]
