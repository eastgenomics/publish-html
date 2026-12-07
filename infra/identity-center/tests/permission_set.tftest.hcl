# The Claude Code publish permission set: create-only PutObject on the Claude Code prefix only, a
# one-hour session, and names that match ../../targets/claude-code.json. Offline, mocked provider.
mock_provider "aws" {
  mock_data "aws_ssoadmin_instances" {
    defaults = { arns = ["arn:aws:sso:::instance/ssoins-0000000000000000"] }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

# A distinctive document for the publish policy, so the attachment check can tell it from any other.
override_data {
  target = data.aws_iam_policy_document.publish
  values = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Sid\":\"MockClaudeCodePublish\",\"Effect\":\"Allow\",\"Action\":\"s3:PutObject\",\"Resource\":\"*\"}]}" }
}

override_resource {
  target          = aws_ssoadmin_permission_set.publish
  override_during = plan
  values          = { arn = "arn:aws:sso:::permissionSet/ssoins-0000000000000000/ps-0000000000000000" }
}

variables {
  assignments = [
    { principal_type = "USER", principal_id = "00000000-0000-0000-0000-000000000001" },
    { principal_type = "GROUP", principal_id = "00000000-0000-0000-0000-000000000002" },
  ]
}

run "create_only_on_the_claude_code_prefix" {
  command = plan

  assert {
    condition     = length(data.aws_iam_policy_document.publish.statement) == 1
    error_message = "the permission set must have exactly one statement"
  }
  assert {
    condition = alltrue([for s in data.aws_iam_policy_document.publish.statement :
      s.effect == "Allow" && toset(s.actions) == toset(["s3:PutObject"])
      && toset(s.resources) == toset(["arn:aws:s3:::binfx-claude-pages/claude/*"])
    ])
    error_message = "the permission set may only PutObject under binfx-claude-pages/claude/"
  }
  assert {
    condition = alltrue([for s in data.aws_iam_policy_document.publish.statement :
      anytrue([for c in s.condition : c.test == "StringEquals" && c.variable == "s3:if-none-match" && toset(c.values) == toset(["*"])])
    ])
    error_message = "uploads must be create-only (s3:if-none-match = *)"
  }
  assert {
    condition     = aws_ssoadmin_permission_set.publish.session_duration == "PT1H"
    error_message = "the permission set session must be one hour"
  }
}

run "policy_is_attached_to_the_permission_set" {
  command = plan

  assert {
    condition = (aws_ssoadmin_permission_set_inline_policy.publish.permission_set_arn == aws_ssoadmin_permission_set.publish.arn
      && strcontains(aws_ssoadmin_permission_set_inline_policy.publish.inline_policy, "MockClaudeCodePublish")
    && aws_ssoadmin_permission_set_inline_policy.publish.instance_arn == "arn:aws:sso:::instance/ssoins-0000000000000000")
    error_message = "the create-only policy must be the permission set's inline policy"
  }
}

run "assignments_are_in_the_site_account" {
  command = plan

  assert {
    condition = (toset([for a in aws_ssoadmin_account_assignment.publishers : "${a.principal_type}:${a.principal_id}"])
    == toset([for a in var.assignments : "${a.principal_type}:${a.principal_id}"]))
    error_message = "exactly the principals in var.assignments must be assigned"
  }
  assert {
    condition     = alltrue([for a in aws_ssoadmin_account_assignment.publishers : a.permission_set_arn == aws_ssoadmin_permission_set.publish.arn])
    error_message = "every assignment must be to the publish permission set"
  }

  assert {
    condition = (length(aws_ssoadmin_account_assignment.publishers) == 2 && alltrue([
      for a in aws_ssoadmin_account_assignment.publishers :
      a.target_id == "380277572095" && a.target_type == "AWS_ACCOUNT"
    ]))
    error_message = "every assignment must be to the site account"
  }
}

run "matches_the_shipped_claude_code_target" {
  command = plan

  variables {
    target = jsondecode(file("../../targets/claude-code.json"))
  }

  assert {
    condition = (var.permission_set_name == var.target.auth.permission_set
      && var.target_account_id == var.target.auth.account_id
    && var.bucket_name == var.target.bucket && var.prefix == var.target.prefix)
    error_message = "targets/claude-code.json must name this permission set, account, bucket and prefix"
  }
}

run "rejects_an_unknown_principal_type" {
  command = plan
  variables {
    assignments = [{ principal_type = "ROLE", principal_id = "x" }]
  }
  expect_failures = [var.assignments]
}

run "rejects_a_long_permission_set_name" {
  command = plan
  variables {
    permission_set_name = "a-permission-set-name-longer-than-32"
  }
  expect_failures = [var.permission_set_name]
}
