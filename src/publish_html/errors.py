"""Exceptions for every failure the CLI reports.

Every failure that should stop a publish is a :class:`PublishError` subclass. Messages carry AWS
error codes and HTTP statuses only, never AWS or botocore error messages, which could echo request
data such as the job identity token.
"""


class PublishError(Exception):
    """Any failure that must stop the publish."""


class ConfigError(PublishError):
    """The target config is unreadable or invalid."""


class InputError(PublishError):
    """The HTML file, token or command-line inputs are unusable."""


class CredentialError(PublishError):
    """AWS credentials could not be obtained."""


class IdentityMismatch(CredentialError):
    """Credentials were obtained but are not the identity this target requires."""


class UploadError(PublishError):
    """PutObject failed."""


class OverwriteRefused(UploadError):
    """The key already exists; create-only refused to replace it."""
