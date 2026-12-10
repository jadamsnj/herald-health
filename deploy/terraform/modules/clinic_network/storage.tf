# Lab drop bucket: Quest and Labcorp HL7 files arrive under <clinic_id>/<feed_id>/incoming/ (by AWS Transfer
# SFTP, see README). The API polls it every 15 minutes and moves each file to processed/ or failed/.

resource "aws_s3_bucket" "lab_drop" {
  bucket_prefix = "${substr("herald-${local.name}", 0, 28)}-labs-"
  tags          = local.tags
}

resource "aws_s3_bucket_public_access_block" "lab_drop" {
  bucket                  = aws_s3_bucket.lab_drop.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "lab_drop" {
  bucket = aws_s3_bucket.lab_drop.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_versioning" "lab_drop" {
  bucket = aws_s3_bucket.lab_drop.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lab_drop" {
  bucket = aws_s3_bucket.lab_drop.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.clinic.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lab_drop" {
  bucket = aws_s3_bucket.lab_drop.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
  }
}

resource "aws_s3_bucket_policy" "lab_drop" {
  bucket = aws_s3_bucket.lab_drop.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "TLSOnly"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.lab_drop.arn, "${aws_s3_bucket.lab_drop.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# Email sending domain, verified with DKIM records in the clinic's existing hosted zone.
resource "aws_ses_domain_identity" "this" {
  count  = var.ses_domain == "" ? 0 : 1
  domain = var.ses_domain
}

resource "aws_ses_domain_dkim" "this" {
  count  = var.ses_domain == "" ? 0 : 1
  domain = aws_ses_domain_identity.this[0].domain
}

resource "aws_route53_record" "dkim" {
  count   = var.ses_domain == "" ? 0 : 3
  zone_id = var.hosted_zone_id
  name    = "${aws_ses_domain_dkim.this[0].dkim_tokens[count.index]}._domainkey.${var.ses_domain}"
  type    = "CNAME"
  ttl     = 1800
  records = ["${aws_ses_domain_dkim.this[0].dkim_tokens[count.index]}.dkim.amazonses.com"]
}
