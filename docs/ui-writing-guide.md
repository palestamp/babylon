# Babylon interface writing guide

Babylon uses a quiet, neutral voice. Help people predict what a choice will change. **Explain the main consequence before the person acts**, even when that takes an extra sentence.

This guide covers all five apps and their shared pages. For Planner, use the [page-by-page copy](planner-copy.md) and [behaviour specification](planner-behaviour.md) together. They describe the intended experience. Check that the feature supports each claim before publishing the words.

## Decide whether a note belongs

Read the label, current value and nearby actions together. Ask what someone could reasonably misunderstand.

- **Keep** a useful distinction. Under **Deadline**, “Leave the time blank to include the whole day” tells the reader how the planner interprets a date.
- **Rewrite** shorthand or a hidden rule. “Leave blank to repeat indefinitely” explains both the choice and its effect.
- **Remove** a restatement. **Show in year view** needs no hint explaining that the event appears in Year.

Put the most important consequence beside the control. Show further consequences only when they apply. Someone changing a step’s unit needs to know what happens to recorded quantities. Someone editing the title can skip that warning.

## Voice and form

- Use plain British English, including *colour*, *catalogue* and *synchronisation*. Use **Sync now** for the action. Preserve proper names and user-entered text.
- Address the reader as “you” when it clarifies a choice. Name the actor when responsibility matters, especially for automatic changes and external services.
- Use sentence case for headings, labels and actions. Prefer a verb and an object for actions, such as **Add step**, **Save progress** or **Restore default**.
- Use short labels and statuses without full stops. Write hints and messages as complete sentences. Use natural contractions. Skip congratulations, exclamation marks and filler such as “successfully”.
- Give each concept one name across forms, lists, tooltips, messages, keyboard instructions and screen reader text. Match links to the destination’s name. Internal code names can stay internal.

## Patterns for recurring situations

| Situation | What to say | Example |
|---|---|---|
| Empty state | State what is missing. Give a next step when the way forward is unclear. | Add a step to start planning this project. |
| Hint | Explain a default, restriction or effect. | Only these days will be used, even if your schedule allows others. |
| Explanation | Give the actual reason. Use names, dates or quantities when known. | Rest after “Dutch lesson” ends at 15:30. |
| Warning | Show what will change if the person proceeds. | Changing the unit will remove your recorded page counts. Time already worked will be preserved. |
| Error | Say what prevents saving and how to fix it. Place it beside the relevant field. | Set a deadline to spread work evenly. |
| Confirmation | Name the item and affected records. Name the action on the button. | Delete “Read chapter 4”? This will also delete its scheduled blocks and recorded progress. **Delete step** |
| Success | Confirm the change. Add significant consequences and offer **Undo** when available. | Progress saved. 65 of 100 pages completed. |
| Stale data | State when the data was last reliable and what the app is doing now. | The work calendar last synced at 10:35. The planner is treating all working hours as busy. |

Use the distinction between intended, planned and recorded values consistently. **Deadline** is a target, **Planned finish** is a prediction and **Completed** describes recorded work. Qualify estimates and avoid promising a result the app can only try to achieve.

## Dates, quantities and progress

- Use **Mon 11 Jan** where space is tight and **Monday 11 January 2027** where the full date helps. Include the year when it could be ambiguous. Use a 24-hour clock and ranges such as **19:00–19:45**.
- For scheduling, a start date begins at midnight and an end date includes the whole day. An explicit time takes precedence. Give the relevant half of this rule beside a field when it matters.
- Put units in the label, as in **Duration (min)**. Write elapsed time as **1 h 30 min** and counts as **3 of 12**. Use the correct singular and plural for changing values.
- A number means its literal value. Distinguish zero, missing data and a default. Use **Unlimited** or **Keep indefinitely** for an absent limit. Explain what leaving a field blank does when it affects the outcome.
- Distinguish a running total from an increment. **Total pages completed** asks how far the reader has reached across the step. **Minutes worked in this block** asks how much time to add now.
- On a graph, use the note beneath it to explain what counts, the period and any exclusions that change how to read it. For partial totals, show coverage. Keep the numbers accessible without relying on colour or hover.

## Planner vocabulary

| Use | Meaning |
|---|---|
| Project · Step · Block | A project contains ordered steps. A block is one continuous period of work on a step. Use **Allow splitting** to let the planner divide a step into blocks. |
| Event | An activity with its own time. The planner schedules project work around it. |
| Plan · Schedule | **Plan** names the resulting arrangement. To **schedule** work is to place it in time. |
| Availability · Schedule · Hours | **Availability** names the section and project field. A **schedule** is a reusable set of rules. Its **hours** define when project work can take place. |
| Depends on | Projects that must finish before this work can begin. |
| Dates · Earliest start · Deadline | The date controls for a step and the two limits they set. |
| Planned time · Fixed time · Recorded time | The planner’s choice, a time set by hand and the time actually worked. **Schedule automatically** releases a fixed time. |
| Description | The same text on the step form and in Week, where **Edit** opens it together with the dates. |
| Log progress · Resume · Completed | Record partial work, choose when the rest may start and identify work already done. Use **Complete block** or **Complete step** for the action. |
| Energy · Energy budget · Draining · Rest | Draining activities use energy and require rest before further draining activity. Week shows scheduled time against the daily budget, as in **Energy · 3 h / 5 h**. |
| On track | All remaining project work is scheduled within its deadlines. Use a quiet, visible status. A project without steps has a separate **No steps** state. |

Keep *chain*, *series*, *label*, *part*, *pin* and *freeze horizon* out of Planner copy when they refer to these internal scheduling concepts. For example, use **Set fixed time**, **Avoid rescheduling within** and **Why this time?**.

### Bringing the existing wording checks up to date

The Events table has one approved exception to the restriction on *occurrence*. Its **Next occurrence** column distinguishes the next date of an event from a project’s **Next block**. When implementing this heading, allow that exact phrase in the Events header in `webapp/planner/tests/test_wording.py` from [PR #475](https://github.com/palestamp/babylon/pull/475). Keep the test’s coverage of other uses.

Update the **Wording** section of `webapp/planner/CLAUDE.md` alongside those tests. Replace the old guidance on “length” and “label” with **Duration (min)** and **Schedule**. Map “no free time” and “no room” to the relevant scheduling status and preserve the specific reason in its explanation. Assistant and MCP tool schemas can keep their existing vocabulary. For messages shared with the UI, use plain terms that make sense in both places.

## Applying the voice elsewhere

These are illustrative drafts. Each app still needs a review in context.

| Surface | Example | Why it helps |
|---|---|---|
| Library · Delete list | Delete “Favourites”? The books will stay in your library. | Separates removing a list from removing its contents. |
| Training · Recovery | Recovery estimates use your recent sets. | Identifies the basis of an estimate. |
| Lexicon · Empty stats | Save a word to review it tomorrow. | Explains when the first review happens. |
| Herodotus · Delete canvas | Delete this canvas and its saved searches? This can’t be undone. | Names the related records at risk. |
| Home and login | **Library**, **Training**, **Log in** | Direct links and familiar actions need little explanation. |
| Feedback | Your feedback and screenshots may be public on GitHub. | Makes the audience clear before sending. |

## Review before release

1. Read each note on the page with real values. Record whether to keep, rewrite or remove it. Check generated messages and accessible names as well as visible templates.
2. Verify each claim against the action it describes. Check defaults, blank values, zero, one, many, exceptional states and what survives a change. Only give precise reasons the app can establish.
3. Keep essential consequences visible before the action. Make extra detail available by touch and keyboard. Ensure a screen reader can identify the field, hint, error and status.
4. Check a 320 px viewport with long names, warnings and expanded controls. Preserve meaningful distinctions when shortening copy. Update tests that assert wording and verify the behaviour behind it.
5. Track larger changes to other apps separately from the wording review in [issue #471](https://github.com/palestamp/babylon/issues/471).
