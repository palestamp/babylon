
Main goal of a planner is to help user to schedule their personal time investments in such a way that would allow for optimal
allocation of time considering CONSTRAINTS.

## Structure

* Placement `Time Interval` is always labelled. You can think about time from labelled as "sleep" or time labelled as "work", or time labelled as "free time". We can write it as `TI(free time)`. All time has the Label `default`. Labels made by the user lie over it, so one hour can be covered by several Labels.
* A Label takes no time, it only says where the Chains assigned to it can go. The user gives it Time Intervals, once or repeating, or makes it all time except that of other Labels: `TI(free time)` can be all time except `TI(work)`.
* Events (for example, sleep) take time and should not overlap. When they do, each keeps its time: the planner never moves, shortens or skips an event. It marks the one of lower priority, unless the human operator moved it there, and leaves the choice to them.
* `Chain` is an ordered sequence of `Step`s on one topic, where each `Step` depicts a complete part of topic's activity. Think that `Chain` is a University course and `Step` is a specific Topics being tackled. You can write it as `Ci = Seq[Si1, ..., SiN]`.
* Because of how long `Step` can be, they can be further split into `Part`s. Each `Part` represents no further dividable allocation of time. It can be written as `Si = Seq[Pi1, ..., PiN]`. Here also `duration(Si) = Sum([duration(Pi1), ..., duration(PiN))`. Main driving principle for `Part` size is `max_part_size` attribute (which usually represents amount of productive time without breaks that can be put into work). `Part` is done in one go; the planner may cut the step differently each time it plans (as a part of deadline optimization for example). There is a minimum part size, or a step can crumble into 5-minute pieces. A step shorter than that is one part.
* Chains are always assigned to a single Label (for Time Interval). `C(a).assignedTo(TI(free time))` this is not strict constraint. A Chain the user gives no Label is assigned to `default`.
* Chain can have minimum starting time and deadline.
* Step can have minimum starting time and deadline. Steps min start time and deadline always are within that ones of a parenting Chain.

## Placement (feasibility)

* It is a STRICT condition that `Step(N)` always ends before `Step(N+1)` starts.
* Chains can depend on each other, for example `C(A).dependsOn(C(B))` means that Chain A can only be scheduled after chain B last step was ended. This is a STRICT constraint. If A has already started, its completed work stays intact and its remaining work still waits for B.
* Steps from different chains can interleave, that is not forbidden.
* Parts can not overlap in the future plan (they can overlap in hindsight when work is finished later than it was planned for example). This is STRICT constraint for the future planned work.
* Nothing new can be planned in the past. STRICT constraint
* Work never starts before the minimum start time of its Chain or Step. This is a non-strict constraint.
* Every Part fits completely inside one Time Interval with its Chain's Label. This is a non-strict constraint.

## Prioritisation (preference)

* Priority of planner objectives is: (1) follow constraints, (2) ensure deadline are followed, (3) minimize day tiredness up to a certain threshold (min size of Part), (4) ensure that chains are done as soon as possible.
* Work that can no longer meet its deadline is done as soon as possible, even if that makes days heavier. The same goes for the steps before it.
* Chains competition rule: deadlines first (earliest deadlines first), then Chain's priority, then the older Chain. Here a Chain's deadline is the earliest among its own and those of its unfinished Steps. The competition rule only decides when it makes no deadline missed and no day heavier.

## Energy

* Chains and Events can be marked as draining. A Label can't: it takes no time.
* A day's energy budget covers draining project blocks and events. Count overlapping time once and split it at local midnight. Time counts as it is scheduled or recorded, so a skipped event, rest and work without a place count for nothing. A day can have its own budget. Zero allows no further draining work. An unlimited budget has no cap. Fixed commitments can exceed the budget.
* The planner leaves rest between draining activities. Apply the configured rest per hour and round the result up to a multiple of five minutes. After activities that overlap, the latest end of their rests counts.
* Rest is never longer than the maximum rest duration, however long the activity was. Maximum block duration applies to automatically scheduled project work and has no effect on events.
* Anything that isn't draining may happen during rest.

## Human operator and planner

* Manual intervention (only human operator, never a planner) can override any existing constraint that is not marked as STRICT. What the human operator decided always stays intact: the planner can not touch it in any case, it only plans what the human left open. For example, if work that must come first no longer fits before something placed by hand, that work is marked as having no place, and the human decides.
* The human operator can finish only some of a Part: what is done stays as it is, and the rest is planned again as work that is left.
* Planner helps human operator catch mistakes but gives HO freedom to choose.
* In case it is impossible to conclude a plan - system must delegate decision to human operator - the planner plans everything it can, marks what is late or has no place, and leaves those to the human.
* If a step's deadline goes beyond the chain's, or its min start time is earlier than the chain's, the planner asks the user whether the chain's deadline or min start time should be adjusted or not - this helps to prevent operator mistakes.
* A Chain that others wait for must have its own deadline if any of them, or any of their Steps, has one. It must be early enough to leave time for the waiting Chain's work that is due. Otherwise the planner warns the user, who can correct it or keep it as it is.
