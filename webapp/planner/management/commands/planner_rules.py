from typing import Any

from django.core.management.base import BaseCommand, CommandError

from planner import solver
from planner.rules import golden
from planner.services.scheduler import stored_problem


class Command(BaseCommand):
    help = "Hold the plan for what is stored now against the golden rules (planner/how-it-works.md)."

    def handle(self, *args: Any, **options: Any) -> None:
        problem = stored_problem()
        report = golden.check(problem, solver.solve(problem))
        asked = {question.rule.name for question in report.questions}
        for rule in golden.rules:
            checked = report.checked[rule.name]
            state = "BROKEN" if rule.name in report.broken else "TO ASK" if rule.name in asked else "kept"
            self.stdout.write(
                f"{rule.name}{' (strict)' if rule.strict else ''}: {state if checked else 'no case'} "
                f"({checked} checked)\n  {' '.join(rule.quotes)}"
            )
        if report.questions:
            self.stdout.write("To ask you:\n" + "\n".join(f"  {question}" for question in report.questions))
        if report.breaches:
            raise CommandError("The plan breaks its rules:\n" + "\n".join(f"  {b}" for b in report.breaches))
