# Planner: system description

All the rules the planner (`webapp/planner/`) currently has. Numbers in brackets are defaults you can change with settings.

## What exists
- **Three kinds of series:**
  - **Single:** one event.
  - **Recurring:** an RFC 5545 rule, optionally ending (`until`), with single occurrences you can skip.
  - **Chain:** an ordered list of steps.
- **Priority:** every series has a priority. Higher goes first, and a tie goes to the older series.
- **Priority levels:** the **Priorities** block on the settings page (`/planner/settings/#priorities`) shows one row per level, highest first, with several series allowed on a row. Drag a series onto a row, or onto the line between rows for a row of its own (the arrows move it one row). Rows are kept dense: after every change the levels are renumbered N … 1 and the plan updates. Only the order of the rows matters.
- **Kind:** an existing series keeps its kind.
- **Horizon:** the planner places 365 days ahead.
- **Dates:** a date entered without a time means 00:00, the start of that day. That holds for deadlines and `until` too, so a deadline of "30 Nov" means "by the start of 30 Nov". The forms say so.

## Fixed events (single and recurring)
- They never move.
- An occurrence that overlaps something of higher priority is suppressed: it stays on screen faded, takes no time, and gets no rest or budget.
- **One occurrence:** you can skip a single occurrence of a recurring event, or move any single or recurring occurrence to another date and time this once (menu "move to", or drag it on the week). It keeps its length, and the rule is untouched, so next week is normal. A moved occurrence is **manually moved** (see below): it wins its new time whatever the priority, and what it lands on is overridden and shown faded. "Unmark manually moved" puts it back.
- Recurring rules expand in local wall-clock time, so 09:00 stays 09:00 across the clock change.
- A chain step of higher priority also suppresses a lower-priority fixed event it lands on.

## Chains and steps
- **Order:** steps are never skipped or reordered. Step n+1 starts after step n ends; the only break between them is the rest a draining series earns (below).
- **Earliest start of a step:** the latest of now, the chain's earliest start, the step's earliest start, the step's pin, the end of what the chain waits for, the previous step's end, and its own finished or running parts. Starts are rounded up to a 5-minute grid.
- **Allowed times:** a step goes in the earliest free slot inside the chain's allowed weekdays and daily window. The window must fit within one day.
- **Re-arranging steps:** on the series page drag a step by its grip (⋮⋮) to another place, or use its ▲ ▼ buttons; a new step can be added at the end or right after a chosen step. Places are renumbered 1…N. A step takes what is its own with it: its pin, its deadline and its parts (parts you placed by hand keep their times, and say so when the new order puts them out of sequence). Steps with finished work (done, or with a finished part) keep their place and nothing can be put in front of them.
- **Pinned steps:** moving a step sets its "not before" pin, and the steps after it follow. A finished step can't be moved. Moving a step that is under way releases it.
- **Under way:** the first unfinished part of the step you are on, once it has started and not yet ended, keeps its time. The plan doesn't slide while you work, and the steps after it stay put. Shortening the step or moving it releases the part.
- **Manually moved:** any unfinished part of any open step can be placed by hand ("move to" in its menu, "move to" on the series page, or drag it on the week), or kept where it is with "commit"/"start now". It then keeps its time, even once that time has passed, until you unmark it or finish it: the planner never moves it again, and the other steps and parts plan around it. It wins over events of higher priority (they are overridden and you get a warning), and over everything the planner would otherwise do (deadline search, freeze, rest). It counts as in progress from when it starts. Moving the whole step ("not before") or finishing it releases it.
- **Chain order is kept:** a manual move can't go before the end of the work in front of it (the earlier part of the step, or the previous step), and you are told when that ends. If the plan later changes so that work now ends after a held part, the part stays and says so.
- **Frozen near plan (setting, off by default):** with a freeze horizon of N hours, an unfinished part that starts within N hours keeps its time, as long as everything before it is finished or held, it hasn't been missed, the step wasn't moved or shortened, and nothing of higher priority now sits on its time (then it is placed again). Committed parts hold even then. A frozen part can't be fixed by the deadline search.
- **Missed steps:** a part whose time is over and that isn't marked done is placed again from now.
- **Finishing:**
  - Steps are finished in order: only the first open step can be finished, and only the latest finished one can be reopened (not while a later step has a finished part).
  - Finishing means the work ended when you ticked it. A part that is already over keeps its time. A part that is not over yet becomes [tick time − its length, tick time]. Finishing a whole step collapses everything not over into one part that ends at the tick.
  - Nothing finished lies in the future, so the rest of the chain moves up at once. A block back-dated like this may sit on top of earlier time; that is only history.
- **Finished work is history:** it keeps its time and is never deleted or made "unplaceable", even when the chain waits for one that fits nowhere. It counts for rest and for the day's budget even where something of higher priority overlaps it. It never suppresses that event.
- **No room:** a step with no slot within a year is "unplaceable", and so is the rest of its chain. A reason is shown where there is one.

## Splitting
- **Opt-in:** only steps marked "can be split" are cut into parts.
- **Part length:** each part is at least the step's minimum (30 min), or the block limit if that is shorter. The remainder rule never leaves a leftover shorter than that.
- **When to cut:** a step is cut only when that finishes it strictly sooner than one slot. A tie stays whole.
- **Limits:** at most 8 parts, in time order.
- **Progress:** each part is finished on its own. Finished parts keep their time, and only the rest is re-placed.

## Deadlines and lateness
- A step's deadline is the earlier of its own and its chain's.
- A missed deadline still places the step and flags it late. A split step is late only on the parts that end after the deadline, and as a whole if its last part is.
- A deadline must be after the earliest start.

## Deadlines first
Chains are served by priority, but a deadline beats priority when it can.
- When a step would end after its deadline, its chain is tried earlier: ahead of the chain in front of it, then the one before that, and so on. It can also move together with the chains it waits for.
- The first order that leaves fewer steps late (or unplaceable) is kept, and the search repeats until nothing improves. At most 40 orders are tried per plan.
- On a tie the priority order stays. If two chains can't both make their deadlines, the higher-priority one does.
- A chain never moves ahead of a fixed event that outranks it, nor ahead of a chain it waits for.

### Why a deadline is missed
Under the agenda's late warning and on the series page, each late chain says:
- what it needs against what is free: "needs 11 h of work before 30 Nov but only 10 h 20 min is free (40 min short)", counting the chain's days, window, higher-priority events and the daily budget; or, when the time is there, that the steps must follow one another with their breaks, rest and limits;
- what the search tried: "Putting Driving first would make PY1095 – Mill ch3 late instead." (only when an order tied instead of improving).

## Dependencies
- A chain starts after the projected end of the chains it waits for, and follows them if they move.
- If a chain it waits for is unplaceable, so is this one. Its finished work stays.
- A cycle is cut where the best-ranked series goes first, and logged. The form refuses a dependency that would create a cycle.
- A chain that others wait for takes the highest priority among them, so it goes ahead of unrelated series ranked in between.

## Spread evenly (needs a chain with a deadline)
- It is front-loaded, day by day: a day takes up to ⌈steps left ÷ allowed days left⌉ steps, placed as early as possible. "Steps left" are those from the start of the spread that haven't begun on an earlier day, and the days run from that day to the deadline. Five steps over four days make 2, 1, 1, 1.
- Following the plan changes nothing. A day that can't be used (its window has closed, or fixed events fill it) raises the share of the days after it.
- Only days the chain may use count. A split step counts on the day its first part starts.
- Counting starts from the start of today, the chain's earliest start, or the end of what it waits for, whichever is latest.
- A step that the share would push past its deadline ignores the share.
- It is recomputed on every plan, so falling behind raises the share for the remaining days.

## Energy rules (series marked draining)
- **Marker:** unmarked series are never limited and never need rest.
- **Block limit (120 min):** a draining chain block can't be longer. A step that isn't splittable and is longer is flagged with a reason and not placed. A splittable step is cut into blocks within the limit.
- **Daily budget (300 min):** a draining chain gets at most this much per local day, finished parts included. A day that is exactly full takes nothing more. Work and other fixed events don't use the budget.
- **Rest (15 min per hour of a block, rounded up to 5):**
  - Between two draining blocks there is at least the rest the earlier one earned, whichever comes first.
  - It is measured to the next draining block even across a short non-draining event or the end of the chain's window.
  - A fixed event counts as at most one full block (2 h when the block limit is off), so Work earns 30 min.
  - A suppressed event earns no rest.
  - A fixed event can't move. Whoever is placed later keeps the rest, so a chain of higher priority than Work can end right before it.
  - Setting a limit or the rest rate to 0 turns it off.
  - **On the week:** each draining block is followed by a hatched strip in its series colour showing its rest (faint; stronger while you drag or resize, when a strip also follows the block you are moving, at the length it would have). Another draining block can't start inside a strip, but a non-draining event can.

## Explaining the plan
- **Why here:** every part carries the reason it is where it is: the binding rule when it starts as early as it can ("right after step 2", "you moved it: not before …", "it waits for Driving", "the chain starts …", "the first free time from now"), or the first thing in its way when it starts later ("Work until 18:00, then 30 min rest", "Tue has no room left in the 300 min daily budget", "this chain's window opens at 18:00", "Monday is not one of this chain's days", "spread evenly: Mon already has its share", "resting after … until …"), or "committed", "under way", "frozen". It shows under each step on the series page, as a tooltip on agenda and week items, and in their menus.
- **Plan updated message:** after an action that moves other steps, one message lists the first four ("Plan updated: 3 steps moved: Driving – 2. Ch7 Thu 19:00 → Fri 18:30; …"). A step that is only newly placed isn't a move, and nothing is said when nothing moved.

## Acting from the agenda and the week
- **Menu on each item (⋯):** on the agenda, and in a dialog that opens when you click a block on the week page (title and step, when and how long, then the When, Length and Why here groups, and Done, start now, open series and skip at the bottom; it closes with Escape, the ×, or a click outside, and saves without reloading the page). The actions come back to the page you were on.
  - **Any unfinished part of a chain:** "move to" (date and time), and "unmark manually moved" when it is held. The **next part** (first unfinished part of the first open step) also has done, start now (or commit if it has begun), and postpone (an hour, tomorrow, next week).
  - **A single or recurring event:** move to, unmark manually moved when it was moved, postpone this one (an hour, a day, a week). A recurring one can also be skipped.
  - Nothing is offered for overridden items, finished items, or items that are over.
- **Drag and drop (week page):** drag any block you can move to another day or time (it snaps to 5 minutes; a label shows where it will land). Dropping it saves in the background with the same "move to" as the menu, so the same rules apply, and the updated week replaces the old one in place (no page reload). A refusal (chain order) is shown as a message and the block goes back. Click without dragging opens the panel.
- **Resize (week page) and end time:** drag the bottom edge of a block you can move, or change the end time in its dialog, to change how long it lasts (5 minute steps, from 5 minutes to a day; a label shows the new end). It saves in the background like a move. **Only a start time you choose counts as placing something by hand:** changing the length alone does not make it manually moved and does not hold it, so the planner still places it (and a higher-priority event can still override it). For a single or recurring event only that occurrence changes length (the rule and the other occurrences keep theirs). For a chain part, the step's work changes by the difference and its other parts and later steps re-plan; a part that was already held stays held. It can't make the step shorter than the work already finished, nor a part of a split step shorter than its shortest part.
- **Start now:** a part still ahead is brought to the current time and manually moved, so the rest of the chain follows from there. A part that has begun is just committed.
- **Postpone a step:** sets its "not before" to an hour from now, tomorrow 00:00, or next Monday 00:00 (and releases a commitment). The planner then places it at the first slot after that.
- **Today card** (top of the agenda): parts under way (and manually moved ones whose time is over) with a Done button, the next three things today, the daily budget used and left (when the budget is on), and how many steps are late or can't be placed.

## Undo
- **What it does:** every change you make in the planner (done, moves, resizes, postpones, skips, priorities, settings, and creating, editing or deleting a series or step) can be undone. After a change the message shows an **Undo** button, and **Cmd/Ctrl+Z** undoes the latest change on any planner page (not while you are typing in a field). On the week page it is saved in place, without reloading.
- **How:** before each change what you chose is saved (series and what they wait for, steps, parts, the occurrences you changed, the settings); undoing puts it back and re-plans. The last 30 changes are kept in the database, so they survive a reload or restart. Only the latest change can be undone, then the one before it, and so on. There is no redo.
- **Limits:** undo restores your choices and re-plans from now, so anything that moved only because time passed does not return. A refused change or one that changed nothing is not kept. A button for a change that is no longer the latest says to undo the newer ones first.

## Storing and showing
- Writes are followed by a full re-plan. The agenda, series and week pages bring the stored plan up to date if it has gone stale.
- Existing part rows are reused by index, so calendar ids will survive. A finished part row is never deleted.
- The agenda shows 14 days with warnings for steps that can't be placed and for late steps.
- The week grid shows 06:00–24:00 with proportional blocks. Each event is a hairline down its left side with a small tick at its start and its text beside it: ink for chain work, grey for fixed events, dotted for overridden ones, accent for late ones, light for finished parts. The planner pages use two colours and one accent, Computer Modern type, and no series colours.

## Validation
- A single or recurring event needs a start and duration. A recurring one needs a valid rule.
- A chain needs at least one allowed weekday, and its window must end after it starts.
- A step belongs to a chain. Its shortest part can't exceed the step. Its duration can't go below the time already done.
- Spreading needs a chain with a deadline.

## Settings
The planner's global settings are a table on the settings page (`/planner/settings/`). A value you store wins; an empty field uses the default. Saving re-plans everything. Whole numbers only.
| Setting | Default | Meaning |
|---|---|---|
| Longest block | 120 min (`PLANNER_MAX_BLOCK_MINUTES`) | longest block of a draining chain; 0 turns it off |
| Daily budget | 300 min (`PLANNER_MAX_DAILY_MINUTES`) | most draining chain work per day; 0 turns it off |
| Rest per hour | 15 min (`PLANNER_REST_MINUTES_PER_HOUR`) | rest earned per hour of a block; 0 turns it off |
| Rest cap | 120 min | most effort a long fixed event earns rest for, when there is no block limit |
| Freeze horizon | 0 hours (off) | parts starting within this many hours keep their time |
| Deadline search | 40 orders | chain orders tried when a deadline would be missed |

The environment variables are only the defaults. Secrets and infrastructure settings stay in the environment and are not on this page.

## Not implemented yet
- Calendar sync with Google.
