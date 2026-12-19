"""What a right plan is, as rules that any plan can be held against.

* `golden.py`: the rules. They say what `planner/how-it-works.md` says, point by point.
* `rulebook.py`: how a rule is written, and how a plan is checked.
* `world.py`: what rules can talk about.

The solver never reads them, and it doesn't keep all of them yet: `manage.py planner_rules` shows where the stored plan
differs, `test_rules_fuzz` where plans for random calendars do.
"""

from .golden import golden
from .rulebook import Breach, Report, Rule, Rulebook, must

__all__ = ["Breach", "Report", "Rule", "Rulebook", "golden", "must"]
