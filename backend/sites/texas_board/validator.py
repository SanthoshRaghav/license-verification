"""Texas-specific offline search-input validation.

This module validates search-input completeness only. It does not know about
Excel, browser automation, website DOM values, CAPTCHA, or license outcomes.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class SearchMethod(str, Enum):
    LICENSE_NUMBER_SEARCH = "LICENSE_NUMBER_SEARCH"
    NAME_SEARCH = "NAME_SEARCH"


class TexasValidationCode(str, Enum):
    MISSING_LICENSE_TYPE = "missing_license_type"
    MISSING_FIRST_NAME = "missing_first_name"
    MISSING_LAST_NAME = "missing_last_name"
    MISSING_IDENTIFIERS = "missing_identifiers"


@dataclass(frozen=True)
class TexasSearchRequest:
    """A validated search-input request for the Texas website."""

    search_method: SearchMethod
    first_name: str
    last_name: str
    license_number: str
    license_type: str


@dataclass(frozen=True)
class TexasValidationIssue:
    field: str
    code: TexasValidationCode
    message: str


@dataclass(frozen=True)
class TexasValidationResult:
    request: TexasSearchRequest | None
    issues: tuple[TexasValidationIssue, ...]

    @property
    def valid(self) -> bool:
        return self.request is not None and not self.issues


def _issue(
    field: str,
    code: TexasValidationCode,
    message: str,
) -> TexasValidationIssue:
    return TexasValidationIssue(field=field, code=code, message=message)


def validate_texas_search(
    *,
    first_name: str,
    last_name: str,
    license_number: str,
    license_type: str,
) -> TexasValidationResult:
    """Validate Texas search-input completeness and choose a search method.

    License Number Search is preferred whenever a license number is present.
    It requires License Type; a missing type is rejected rather than falling
    back to a name search. Name Search requires First Name, Last Name and
    License Type. License Type values are not policy-validated here.
    """
    first_name = first_name.strip()
    last_name = last_name.strip()
    license_number = license_number.strip()
    license_type = license_type.strip()

    issues: list[TexasValidationIssue] = []
    if not license_type:
        issues.append(
            _issue(
                field="license_type",
                code=TexasValidationCode.MISSING_LICENSE_TYPE,
                message="License Type is required.",
            )
        )

    if license_number:
        if issues:
            return TexasValidationResult(request=None, issues=tuple(issues))
        return TexasValidationResult(
            request=TexasSearchRequest(
                search_method=SearchMethod.LICENSE_NUMBER_SEARCH,
                first_name=first_name,
                last_name=last_name,
                license_number=license_number,
                license_type=license_type,
            ),
            issues=(),
        )

    if first_name and last_name:
        if issues:
            return TexasValidationResult(request=None, issues=tuple(issues))
        return TexasValidationResult(
            request=TexasSearchRequest(
                search_method=SearchMethod.NAME_SEARCH,
                first_name=first_name,
                last_name=last_name,
                license_number="",
                license_type=license_type,
            ),
            issues=(),
        )

    if not first_name and not last_name:
        issues.append(
            _issue(
                field="search_identifiers",
                code=TexasValidationCode.MISSING_IDENTIFIERS,
                message=(
                    "Provide a License Number or both First Name and Last Name."
                ),
            )
        )
    else:
        if not first_name:
            issues.append(
                _issue(
                    field="first_name",
                    code=TexasValidationCode.MISSING_FIRST_NAME,
                    message="First Name is required for a name search.",
                )
            )
        if not last_name:
            issues.append(
                _issue(
                    field="last_name",
                    code=TexasValidationCode.MISSING_LAST_NAME,
                    message="Last Name is required for a name search.",
                )
            )

    return TexasValidationResult(request=None, issues=tuple(issues))
