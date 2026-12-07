# src/publish_html/errors.py
"""Every failure the CLI reports is a PublishError. Messages never contain AWS error messages."""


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
