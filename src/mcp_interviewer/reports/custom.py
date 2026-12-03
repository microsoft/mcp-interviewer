"""Custom report generation based on CLI selections."""

from ..constraints.base import ConstraintViolation
from ..models import ServerScoreCard
from . import REPORT_MAPPING, resolve_report_names
from .base import BaseReport, BaseReportOptions
from .functional_test import FunctionalTestReport
from .interviewer import ConstraintViolationsReport


class CustomReport(BaseReport):
    """Custom report based on user-selected components."""

    @classmethod
    def cli_name(cls) -> str:
        return "custom"

    @classmethod
    def cli_code(cls) -> str:
        return "CUSTOM"

    def __init__(
        self,
        scorecard: ServerScoreCard,
        report_names: list[str],
        violations: list[ConstraintViolation] | None = None,
        options: BaseReportOptions | None = None,
        selected_constraints: list[str] | None = None,
    ):
        """Initialize and build the custom report.

        Args:
            scorecard: The server scorecard to report on
            report_names: List of CLI-friendly report names or codes to include
            violations: List of constraint violations (optional)
            options: Report generation options
            selected_constraints: List of selected constraint names/codes (optional)
        """
        super().__init__(scorecard, violations or [], options)
        self.report_names = resolve_report_names(report_names)
        self._selected_constraints = selected_constraints
        self._build()

    def _build(self):
        """Build the custom report by composing selected submodules."""
        self.add_title("MCP Interviewer Report", 1)
        self.add_blank_line()

        for report_name in self.report_names:
            if report_name not in REPORT_MAPPING:
                # Skip unknown report names
                continue

            report_class = REPORT_MAPPING[report_name]

            # Special handling for reports that need violations
            if report_class == ConstraintViolationsReport:
                self.add_report(
                    report_class(
                        self._scorecard, self._violations, self._selected_constraints
                    )
                )
            # Special handling for FunctionalTestReport
            elif report_class == FunctionalTestReport:
                self.add_report(
                    report_class(
                        self._scorecard,
                        include_evaluations=self._options.score_functional_test,
                    )
                )
            else:
                self.add_report(report_class(self._scorecard))
