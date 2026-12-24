output "url" {
  description = "Public address of the showcase."
  value       = "https://${local.hostname}/ui/"
}

output "static_ip" {
  description = "Static IPv4 address of the instance."
  value       = aws_lightsail_static_ip.app.ip_address
}

output "ssh" {
  description = "Log in to the instance."
  value       = "ssh ubuntu@${aws_lightsail_static_ip.app.ip_address}"
}

output "hostname" {
  description = "Host name served by Caddy."
  value       = local.hostname
}
