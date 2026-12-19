from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from planner import solver
from planner.rules import golden_rules, planner_rules
from planner.services.scheduler import stored_problem


class Command(BaseCommand):
    help = "List the rules the planner operates on, and hold the plan for what is stored now against them."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--golden",
            action="store_true",
            help="Use the golden rules (planner/how-it-works.md): what a right plan is.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        problem = stored_problem()
        book = golden_rules() if options["golden"] else planner_rules()
        report = book.check(problem, solver.solve(problem))
        for rule in book.rules:
            cases = report.cases[rule.name]
            gave_way = sum(breach.rule is rule for breach in report.gave_way)
            asked = any(question.rule is rule for question in report.questions)
            state = "BROKEN" if rule.name in report.broken else "TO ASK" if asked else "kept" if cases else "no case"
            counted = f"{cases} checked{f', gave way {gave_way} times' if gave_way else ''}"
            self.stdout.write(
                f"{rule.name}{' (strict)' if rule.strict else ''}: {state} ({counted})\n  {rule.sentence}"
            )
        if report.questions:
            self.stdout.write("To ask you:\n" + "\n".join(f"  {question}" for question in report.questions))
        if report.breaches:
            raise CommandError("The plan breaks its rules:\n" + "\n".join(f"  {b}" for b in report.breaches))
