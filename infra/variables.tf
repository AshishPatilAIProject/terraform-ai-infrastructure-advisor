variable "aws_account_id" {
  description = "AWS account to deploy into; Terraform refuses to run against any other (guards against the wrong credentials)."
  type        = string
}

variable "region" {
  description = "AWS region for the Lightsail instance."
  type        = string
  default     = "ap-south-1"
}

variable "availability_zone" {
  description = "Lightsail availability zone."
  type        = string
  default     = "ap-south-1a"
}

variable "name" {
  description = "Name used for the Lightsail resources."
  type        = string
  default     = "tfadvisor"
}

variable "bundle_id" {
  description = "Lightsail plan. micro_3_1 = 1 GB RAM, 2 vCPU, 40 GB SSD, 1 TB transfer, public IPv4 (US$7/month in ap-south-1)."
  type        = string
  default     = "micro_3_1"
}

variable "blueprint_id" {
  description = "Lightsail OS image."
  type        = string
  default     = "ubuntu_24_04"
}

variable "route53_zone_name" {
  description = "Existing public Route 53 zone that gets the A record, e.g. example.com."
  type        = string
}

variable "subdomain" {
  description = "Host name inside the zone; the site is https://<subdomain>.<zone>."
  type        = string
  default     = "tfadvisor"
}

variable "ssh_public_key_path" {
  description = "Public half of the SSH key used to log in and deploy."
  type        = string
  default     = "~/.ssh/id_rsa.pub"
}

variable "ssh_allowed_cidrs" {
  description = "Addresses allowed to reach SSH (port 22), e.g. [\"203.0.113.7/32\"]. The Lightsail browser console stays allowed as well."
  type        = list(string)

  validation {
    condition     = length(var.ssh_allowed_cidrs) > 0 && alltrue([for c in var.ssh_allowed_cidrs : can(cidrhost(c, 0)) && c != "0.0.0.0/0"])
    error_message = "Give at least one valid CIDR, and not 0.0.0.0/0."
  }
}
