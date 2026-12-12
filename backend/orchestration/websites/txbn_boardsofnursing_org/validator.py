"""Texas Board website input validation before engine execution.

This module reuses the existing offline Texas search validator and adds the
supported license-type mapping and full-name-only handling required before an
engine session is opened.
"""

from __future__ import annotations

from ....sites.texas_board.validator import SearchMethod, validate_texas_search
from ...contract import (
    ValidationIssue,
    ValidationResult,
    VerificationRecord,
    normalized_text,
)

LICENSE_TYPE_VALUES = {
    "6 month aprn permit": "10",
    "aprn-cnm": "5",
    "aprn-cnp": "4",
    "aprn-cns": "3",
    "aprn-crna": "1",
    "lvn/lpn": "6",
    "refresher permit": "9",
    "rn": "2",
}
LICENSE_TYPE_VALUE_SET = frozenset(LICENSE_TYPE_VALUES.values())


def license_type_value(raw_value: str) -> str:
    """Return the Texas dropdown value for a supported license type."""
    normalized = normalized_text(raw_value).casefold()
    if normalized in LICENSE_TYPE_VALUES:
        return LICENSE_TYPE_VALUES[normalized]

    stripped = (raw_value or "").strip()
    if stripped in LICENSE_TYPE_VALUE_SET:
        return stripped
    raise ValueError("unsupported Texas license type")


def validate_texas_record(record: VerificationRecord) -> ValidationResult:
    """Validate one record against the Texas search requirements.

    The existing search-mode rule is preserved: License Number wins when
    present; otherwise First Name + Last Name selects name search. License Type
    is required for both. Optional comparison fields are not search inputs.
    """
    first_name = normalized_text(record.first_name)
    last_name = normalized_text(record.last_name)
    full_name = normalized_text(record.full_name)
    license_number = normalized_text(record.license_number)
    license_type = normalized_text(record.license_type)

    issues: list[ValidationIssue] = []

    if not license_number and (
        (full_name and (not first_name or not last_name))
        or (not first_name and not last_name)
    ):
        if not first_name:
            issues.append(
                ValidationIssue(
                    field="first_name",
                    code="missing_first_name",
                    message="First Name is required for name-based search.",
                )
            )
        if not last_name:
            issues.append(
                ValidationIssue(
                    field="last_name",
                    code="missing_last_name",
                    message="Last Name is required for name-based search.",
                )
            )
        license_type_issue = _license_type_issue(license_type)
        if license_type_issue is not None:
            issues.append(license_type_issue)
        return ValidationResult(issues=tuple(issues))

    validation = validate_texas_search(
        first_name=first_name,
        last_name=last_name,
        license_number=license_number,
        license_type=license_type,
    )
    issues.extend(
        ValidationIssue(
            field=issue.field,
            code=issue.code.value,
            message=issue.message,
        )
        for issue in validation.issues
    )

    if license_type:
        license_type_issue = _license_type_issue(license_type)
        if license_type_issue is not None:
            issues.append(license_type_issue)

    return ValidationResult(issues=tuple(issues))


def texas_search_criteria(record: VerificationRecord) -> tuple[str, ...]:
    """Return the actual Texas search fields for a validated record."""
    validation = validate_texas_search(
        first_name=normalized_text(record.first_name),
        last_name=normalized_text(record.last_name),
        license_number=normalized_text(record.license_number),
        license_type=normalized_text(record.license_type),
    )
    if not validation.valid or validation.request is None:
        return ()
    if validation.request.search_method is SearchMethod.LICENSE_NUMBER_SEARCH:
        return ("license_number", "license_type")
    return ("first_name", "last_name", "license_type")


def _license_type_issue(license_type: str) -> ValidationIssue | None:
    if not license_type:
        return ValidationIssue(
            field="license_type",
            code="missing_license_type",
            message="License Type is required.",
        )
    try:
        license_type_value(license_type)
    except ValueError:
        return ValidationIssue(
            field="license_type",
            code="unsupported_license_type",
            message="Unsupported License Type for Texas Board.",
        )
    return None
