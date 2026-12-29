"""What the model does. Only this package builds agents."""

from .capabilities import SETTINGS, team_skills
from .roles import coder, investigator, planner, reviewer, tester

__all__ = ["SETTINGS", "coder", "investigator", "planner", "reviewer", "team_skills", "tester"]
