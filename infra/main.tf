# One small Lightsail instance runs the whole app: Caddy (HTTPS via Let's Encrypt)
# in front of uvicorn on 127.0.0.1:8000. A static IP and a Route 53 A record give
# it a stable address. The application code and the OpenAI key are not part of
# this stack: infra/deploy.sh copies them over SSH, so the key never lands in
# Terraform state or instance user data.

locals {
  hostname = "${var.subdomain}.${var.route53_zone_name}"
}

data "aws_route53_zone" "site" {
  name         = var.route53_zone_name
  private_zone = false
}

resource "aws_lightsail_key_pair" "deploy" {
  name       = "${var.name}-deploy"
  public_key = trimspace(file(pathexpand(var.ssh_public_key_path)))
}

resource "aws_lightsail_instance" "app" {
  name              = var.name
  availability_zone = var.availability_zone
  blueprint_id      = var.blueprint_id
  bundle_id         = var.bundle_id
  key_pair_name     = aws_lightsail_key_pair.deploy.name

  # First-boot setup: swap, Python, Caddy, service user, systemd unit.
  # Changing it replaces the instance.
  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    hostname = local.hostname
  })
}

resource "aws_lightsail_static_ip" "app" {
  name = "${var.name}-ip"
}

resource "aws_lightsail_static_ip_attachment" "app" {
  static_ip_name = aws_lightsail_static_ip.app.name
  instance_name  = aws_lightsail_instance.app.name

  # A replaced instance keeps its name but loses the attachment; redo it.
  lifecycle {
    replace_triggered_by = [aws_lightsail_instance.app.arn]
  }
}

# Replaces Lightsail's default firewall (22 and 80 open to all).
resource "aws_lightsail_instance_public_ports" "app" {
  instance_name = aws_lightsail_instance.app.name

  port_info {
    protocol  = "tcp"
    from_port = 80
    to_port   = 80
    cidrs     = ["0.0.0.0/0"]
  }

  port_info {
    protocol  = "tcp"
    from_port = 443
    to_port   = 443
    cidrs     = ["0.0.0.0/0"]
  }

  port_info {
    protocol          = "tcp"
    from_port         = 22
    to_port           = 22
    cidrs             = var.ssh_allowed_cidrs
    cidr_list_aliases = ["lightsail-connect"]
  }

  # A replaced instance starts with the default firewall; apply these rules again.
  lifecycle {
    replace_triggered_by = [aws_lightsail_instance.app.arn]
  }
}

resource "aws_route53_record" "app" {
  zone_id = data.aws_route53_zone.site.zone_id
  name    = local.hostname
  type    = "A"
  ttl     = 300
  records = [aws_lightsail_static_ip.app.ip_address]
}
