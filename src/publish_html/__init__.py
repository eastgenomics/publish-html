"""Publish one HTML file to the hospital-network-only site.

The package serves two publishers through one code path: a DNAnexus job, which logs in with its
job identity token (``web_identity``), and a person working in Claude Code, who logs in with an
IAM Identity Center profile (``sso_profile``). The command-line entry point is
:func:`publish_html.cli.entry`; the library entry point is :func:`publish_html.publisher.publish`.
"""

__version__ = "0.1.0"
