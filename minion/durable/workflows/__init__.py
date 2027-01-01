"""The workflows. Their class names are part of every task's history."""

from .address import AddressWorkflow
from .approval import ApprovalWorkflow
from .main import MainWorkflow
from .task import TaskWorkflow

__all__ = ["AddressWorkflow", "ApprovalWorkflow", "MainWorkflow", "TaskWorkflow"]
