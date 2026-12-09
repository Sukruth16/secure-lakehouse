variable "region" {
  description = "Project region (fixed by the AWS new experience; cannot be changed)"
  type        = string
  default     = "us-east-2"

  validation {
    condition     = var.region == "us-east-2"
    error_message = "This project's AWS account is pinned to us-east-2."
  }
}
