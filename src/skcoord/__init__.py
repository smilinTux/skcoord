"""skcoord: sovereign multi-agent coordination + ITIL service management.

Extracted from ``skcapstone`` (CR-4.1) as the standalone coordination core.
Holds the conflict-free task board, the unified kanban Card projection, the
event-sourced CardStore, ITIL (incident/problem/change/CAB/KEDB), the CMDB,
and the shareable agent identity card.

Import-time dependencies flow one way: ``skcapstone`` depends on ``skcoord``.
The few reverse edges into skcapstone internals (skjoule, active_agent_name,
gtd_tools, pubsub, activity) are runtime-lazy inside the methods that use them,
so there is no import-time cycle. ``skcapstone.coordination`` / ``.card`` /
``.card_store`` / ``.itil`` / ``.cmdb`` / ``.agent_card`` / ``.atomic_io``
remain as re-export shims so every existing importer keeps working.

The ``skcoord.scheduler_truth`` subpackage is a namespace shim: it exists so
``python -m skcoord.scheduler_truth`` resolves to the read-only CLI entry
point. The heavy ``skcoord.scheduler_truth`` module with the
SchedulerTruthV1 logic is reachable as an attribute of the package for
``import skcoord.scheduler_truth`` while ``-m`` runs ``__main__`` instead,
avoiding the import cycle between the CLI module and the truth module.
"""

from __future__ import annotations

# Expose the SchedulerTruthV1 read-only CLI as ``python -m skcoord.scheduler_truth``.
# Import the CLI last so the package import stays side-effect free otherwise.
__all__ = []  # placeholder

__version__ = "0.1.0"

from .agent_card import AgentCapability, AgentCard
from .atomic_io import atomic_write_text
from .authorized_card_policy import (
    AuthorizedCardPolicyBackend,
    AuthorizedCardPolicyDocumentV1,
    AuthorizedCardPolicyEntryV1,
    AuthorizedCardPolicyProvider,
    AuthorizedCardPolicySelectionV1,
    FileAuthorizedCardPolicyBackend,
    StaticAuthorizedCardPolicyBackend,
)
from .card import (
    Card,
    CardEvent,
    CardEventLog,
    Column,
    KanbanBoard,
    Kind,
    render_html,
)
from .coordination import (
    AgentFile,
    AgentState,
    Board,
    Task,
    TaskPriority,
    TaskStatus,
    TaskUnclaimable,
    TaskView,
    get_briefing_json,
    get_briefing_text,
)
from .human_gate_close import (
    append_human_gate_decision,
    close_decided_human_gate_cards,
    find_decided_human_gate_cards,
)
from .lifecycle import (
    LifecycleAudit,
    LifecycleConflictError,
    LifecycleIssue,
    LifecycleRepairReceipt,
    audit_lifecycle,
    repair_lifecycle,
    transition_task,
)
from .review_result import ReviewResultReceipt, record_review_result

# SchedulerTruthV1 read-only CLI: run as ``python -m skcoord.scheduler_truth``.
from .scheduler_truth_cli import main as scheduler_truth_main

__all__ = [
    "scheduler_truth_main",
    "AgentCapability",
    "AgentCard",
    "AgentFile",
    "AgentState",
    "Board",
    "Card",
    "CardEvent",
    "CardEventLog",
    "AuthorizedCardPolicyBackend",
    "AuthorizedCardPolicyDocumentV1",
    "AuthorizedCardPolicyEntryV1",
    "AuthorizedCardPolicyProvider",
    "AuthorizedCardPolicySelectionV1",
    "Column",
    "KanbanBoard",
    "Kind",
    "LifecycleAudit",
    "LifecycleConflictError",
    "LifecycleIssue",
    "LifecycleRepairReceipt",
    "ReviewResultReceipt",
    "Task",
    "TaskPriority",
    "TaskStatus",
    "TaskUnclaimable",
    "TaskView",
    "FileAuthorizedCardPolicyBackend",
    "StaticAuthorizedCardPolicyBackend",
    "atomic_write_text",
    "audit_lifecycle",
    "get_briefing_json",
    "get_briefing_text",
    "record_review_result",
    "render_html",
    "append_human_gate_decision",
    "close_decided_human_gate_cards",
    "find_decided_human_gate_cards",
    "repair_lifecycle",
    "scheduler_truth_main",
    "transition_task",
]
