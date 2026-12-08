"""Exceptions for every failure the CLI reports.

Every expected failure of a publish (bad config, inputs or credentials, a refused or failed
upload) is a :class:`PublishError` subclass. A message never contains an AWS or botocore error
message, which could echo request data such as the job identity token. Where it describes an AWS
failure it carries the summary from :func:`publish_html.aws.aws_error_code` (error code and HTTP
status, or the exception's class name), except for the fixed messages of
:class:`OverwriteRefused` and of an SSO login that is needed. The original exception is chained
as ``__cause__``.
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
