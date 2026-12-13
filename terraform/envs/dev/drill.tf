# DRILL (Step 6.5): an over-privileged change that CI must BLOCK. Never apply.
resource "aws_iam_role_policy" "drill_overprivileged" {
  name = "drill-admin-everything"
  role = aws_iam_role.analyst.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "*", Resource = "*" }]
  })
}
