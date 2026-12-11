# BizSaathi on Google Cloud, Mumbai (asia-south1).
# Creates: APIs, Artifact Registry, Cloud SQL Postgres (one small instance, staging + prod databases),
# secrets, runtime + deploy service accounts, GitHub OIDC (no keys), Cloud Run staging + prod.
# Usage: terraform init && terraform apply -var project_id=... -var github_repo=owner/repo
# Then add secret VALUES in Secret Manager (WA_* and DATABASE_URL per env) and redeploy.

terraform {
  required_providers {
    google = { source = "hashicorp/google", version = "~> 6.0" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

variable "project_id" { type = string }
variable "github_repo" { type = string } # e.g. "yourname/bizsaathi"
variable "region" {
  type    = string
  default = "asia-south1"
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  envs    = ["staging", "prod"]
  secrets = ["DATABASE_URL", "WA_VERIFY_TOKEN", "WA_APP_SECRET", "WA_ACCESS_TOKEN", "WA_PHONE_NUMBER_ID", "TICK_TOKEN",
    "ANTHROPIC_API_KEY", "SARVAM_API_KEY", "FOUNDER_WA_ID",
  "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET", "RAZORPAY_PLANS",
  "WEB_SECRET", "FOUNDER_PIN_HASH", "META_APP_ID", "META_APP_SECRET"]
  env_secrets = { for p in setproduct(local.envs, local.secrets) : "${p[0]}-${p[1]}" => { env = p[0], name = p[1] } }
}

resource "google_project_service" "apis" {
  for_each = toset([
    "run.googleapis.com", "sqladmin.googleapis.com", "secretmanager.googleapis.com",
    "artifactregistry.googleapis.com", "iamcredentials.googleapis.com", "sts.googleapis.com",
    "cloudscheduler.googleapis.com",
  ])
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "app" {
  repository_id = "bizsaathi"
  format        = "DOCKER"
  location      = var.region
  depends_on    = [google_project_service.apis]
}

resource "google_sql_database_instance" "db" {
  name             = "bizsaathi-db"
  database_version = "POSTGRES_16"
  region           = var.region
  settings {
    tier              = "db-f1-micro" # cheapest; move up with customers
    edition           = "ENTERPRISE"
    availability_type = "ZONAL"
    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }
    ip_configuration { ipv4_enabled = true } # reached only via Cloud SQL connector (IAM), no authorized networks
  }
  deletion_protection = true
  depends_on          = [google_project_service.apis]
}

resource "google_sql_database" "env" {
  for_each = toset(local.envs)
  name     = "bizsaathi_${each.value}"
  instance = google_sql_database_instance.db.name
}

resource "google_secret_manager_secret" "s" {
  for_each  = local.env_secrets
  secret_id = "${each.key}"
  replication {
    user_managed {
      replicas { location = var.region } # keep data in India
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_service_account" "runtime" {
  for_each     = toset(local.envs)
  account_id   = "bizsaathi-${each.value}"
  display_name = "BizSaathi ${each.value} runtime"
}

resource "google_project_iam_member" "runtime_sql" {
  for_each = toset(local.envs)
  project  = var.project_id
  role     = "roles/cloudsql.client"
  member   = "serviceAccount:${google_service_account.runtime[each.value].email}"
}

resource "google_secret_manager_secret_iam_member" "runtime_secrets" {
  for_each  = local.env_secrets
  secret_id = google_secret_manager_secret.s[each.key].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime[each.value.env].email}"
}

resource "google_cloud_run_v2_service" "app" {
  for_each = toset(local.envs)
  name     = "bizsaathi-${each.value}"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.runtime[each.value].email
    scaling {
      min_instance_count = 0 # scale to zero = pay only for use
      max_instance_count = 5
    }
    volumes {
      name = "cloudsql"
      cloud_sql_instance { instances = [google_sql_database_instance.db.connection_name] }
    }
    containers {
      image = "us-docker.pkg.dev/cloudrun/container/hello" # replaced by deploy.yml
      env {
        name  = "ENV"
        value = each.value == "prod" ? "production" : "staging"
      }
      env {
        name  = "AI_ENABLED"
        value = "true"
      }
      dynamic "env" {
        for_each = local.secrets
        content {
          name = env.value
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.s["${each.value}-${env.value}"].secret_id
              version = "latest"
            }
          }
        }
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
    }
  }
  lifecycle { ignore_changes = [template[0].containers[0].image, client, client_version] }
  depends_on = [google_project_service.apis]
}

# Public webhook endpoint (Meta must reach it; requests are authenticated by signature).
resource "google_cloud_run_v2_service_iam_member" "public" {
  for_each = toset(local.envs)
  name     = google_cloud_run_v2_service.app[each.value].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# --- Scheduler: POST /internal/tick every 5 minutes (reminders, promises, 8 pm summaries) ---
# The token is generated here, so it is in Terraform state: keep state in a private bucket.
resource "random_password" "tick" {
  for_each = toset(local.envs)
  length   = 40
  special  = false
}

resource "google_secret_manager_secret_version" "tick" {
  for_each    = toset(local.envs)
  secret      = google_secret_manager_secret.s["${each.value}-TICK_TOKEN"].id
  secret_data = random_password.tick[each.value].result
}

resource "google_cloud_scheduler_job" "tick" {
  for_each  = toset(local.envs)
  name      = "bizsaathi-${each.value}-tick"
  region    = var.region
  schedule  = "*/5 * * * *"
  time_zone = "Asia/Kolkata"
  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.app[each.value].uri}/internal/tick"
    headers     = { "X-Tick-Token" = random_password.tick[each.value].result }
  }
  retry_config { retry_count = 0 } # the next tick picks up anything missed
  depends_on = [google_project_service.apis]
}

# --- GitHub Actions deploy identity (keyless, via OIDC) ---
resource "google_service_account" "deploy" {
  account_id   = "bizsaathi-deploy"
  display_name = "GitHub Actions deployer"
}

resource "google_project_iam_member" "deploy_roles" {
  for_each = toset(["roles/run.admin", "roles/artifactregistry.writer"])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_service_account_iam_member" "deploy_act_as" {
  for_each           = toset(local.envs)
  service_account_id = google_service_account.runtime[each.value].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_iam_workload_identity_pool" "gh" {
  workload_identity_pool_id = "github"
  depends_on                = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "gh" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.gh.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
  }
  attribute_condition = "assertion.repository == '${var.github_repo}'"
  oidc { issuer_uri = "https://token.actions.githubusercontent.com" }
}

resource "google_service_account_iam_member" "deploy_wif" {
  service_account_id = google_service_account.deploy.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.gh.name}/attribute.repository/${var.github_repo}"
}

# Put these into GitHub repo Settings > Variables.
output "GCP_PROJECT" { value = var.project_id }
output "GCP_WIF_PROVIDER" { value = google_iam_workload_identity_pool_provider.gh.name }
output "GCP_DEPLOY_SA" { value = google_service_account.deploy.email }
output "SQL_CONNECTION" { value = google_sql_database_instance.db.connection_name }
output "URLS" { value = { for k, v in google_cloud_run_v2_service.app : k => v.uri } }
