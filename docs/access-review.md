# Access review — 2026-12-13

Every identity in the AWS account, who can assume it, what it can do, when it was last used, and the decision.
Re-run quarterly.

~~~bash
aws iam list-users --query 'Users[].UserName' --output text           # expect: nothing
aws iam list-roles --query 'Roles[?!starts_with(RoleName, `lakehouse-`)].[RoleName, Path]' --output table
aws iam get-role --role-name <ROLE> --query 'Role.{trust: AssumeRolePolicyDocument.Statement[].Principal, lastUsed: RoleLastUsed}'
~~~

## Summary
- **IAM users: 0.** No long-lived passwords or access keys exist in the account.
- **Terraform-managed roles: 12** (`lakehouse-*`): pipeline, data-analyst, data-engineer, business-analyst,
  data-scientist, customer-support, fraud-investigator, platform-admin, security-admin, detokenize-fn,
  ci-plan, ci-apply. Each is defined, scoped and tested in code.
- **Roles not created by Terraform: 10** — reviewed below.

## Roles not created by Terraform
| Role | Trusted principal | Power | Last used | Decision |
|---|---|---|---|---|
| AccountFullAccessRole | `account-access.amazonaws.com` (the `aws login` sign-in service) | AdministratorAccess | In use (owner) | **Accept** — break-glass admin; used only for bootstrap and RB-4 |
| AWSManagedAccountManagementAccessRole | The organization's **management account** (verified with `aws organizations describe-organization`; ID not published) | AWSManagedAccountManagementAccess | Never | **Accept** — AWS-managed account administration for the new AWS experience; protected from modification by an organization policy |
| AWSManagedAdvancedFeaturesActivationRole | Same management account | AWSManagedAdvancedFeaturesActivationAccess | Never | **Accept** — used only if "advanced features" are activated (never done) |
| AWSServiceRoleForAwsUserNotifications | notifications service | service-linked | — | Accept (service-linked) |
| AWSServiceRoleForNotificationsContactAssociations | notifications service | service-linked | — | Accept (service-linked) |
| AWSServiceRoleForBudgetsSpendLimitMember | budgets service | service-linked | — | Accept (free-plan spend limit) |
| AWSServiceRoleForIAMRoleManager | IAM role manager | service-linked | — | Accept (enabled in Step 0) |
| AWSServiceRoleForOrganizations | organizations service | service-linked | — | Accept (service-linked) |
| AWSServiceRoleForSupport | support service | service-linked | — | Accept (service-linked) |
| AWSServiceRoleForTrustedAdvisor | trusted advisor | service-linked | — | Accept (service-linked) |

Service-linked roles can be assumed only by their own service and their permissions are defined by AWS.

## Lesson
A role is never accepted because of its name or because "AWS created it". The review records the trusted
principal, the permissions, evidence (documentation or the `describe-organization` check) and last use.
Two roles trusted an account that is not this one; the check confirmed it is the organization's own
management account.
