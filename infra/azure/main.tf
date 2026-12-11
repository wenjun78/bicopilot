# BI Copilot on Azure: an Azure OpenAI account with a chat and an embedding deployment, and the API as a
# container app that talks to them. The app needs no Azure-specific code: Azure OpenAI's v1 endpoint speaks the
# OpenAI API, so the same settings the app uses anywhere (LLM_BASE_URL, LLM_API_KEY, LLM_MODEL) point it there.

resource "random_string" "suffix" {
  length  = 5
  lower   = true
  upper   = false
  numeric = true
  special = false
}

resource "random_password" "admin_token" {
  length  = 40
  special = false
}

resource "random_password" "secret_salt" {
  length  = 40
  special = false
}

locals {
  # The account name is also its subdomain, which is global: the suffix keeps it unique.
  openai_name = "${var.name}-${random_string.suffix.result}"

  # https://<account>.openai.azure.com/openai/v1/ with the account key and the deployment name as the model.
  llm_base_url = "${trimsuffix(azurerm_cognitive_account.openai.endpoint, "/")}/openai/v1/"

  app_url = "https://${var.name}.${azurerm_container_app_environment.this.default_domain}"

  tracing = var.langfuse_public_key != "" && nonsensitive(var.langfuse_secret_key != "")

  private_image = var.registry_username != ""

  # The platform drops an empty value and the app would fall back to its default ("low"). A single space
  # survives; the app strips it and sends no reasoning_effort.
  reasoning_effort = var.llm_reasoning_effort == "" ? " " : var.llm_reasoning_effort

  base_settings = {
    LLM_PROVIDER              = "openai"
    LLM_BASE_URL              = local.llm_base_url
    LLM_MODEL                 = azurerm_cognitive_deployment.chat.name
    LLM_REASONING_EFFORT      = local.reasoning_effort
    LLM_PRICE_INPUT_PER_MTOK  = tostring(var.llm_price_input_per_mtok)
    LLM_PRICE_OUTPUT_PER_MTOK = tostring(var.llm_price_output_per_mtok)
    EMBEDDING_PROVIDER        = "openai"
    EMBEDDING_MODEL           = azurerm_cognitive_deployment.embedding.name
    RERANKER                  = var.reranker
    VECTOR_BACKEND            = "memory"
    CACHE_URL                 = "memory"
    CORS_ORIGINS              = var.cors_origins
    PUBLIC_URL                = local.app_url
    TRUSTED_PROXY_HOPS        = "1"
    VISITOR_PER_MINUTE        = tostring(var.visitor_per_minute)
    VISITOR_DAILY_LIMIT       = tostring(var.visitor_daily_limit)
    GLOBAL_DAILY_LIMIT        = tostring(var.global_daily_limit)
  }

  tracing_settings = {
    LANGFUSE_PUBLIC_KEY  = var.langfuse_public_key
    LANGFUSE_BASE_URL    = var.langfuse_base_url == "" ? "https://cloud.langfuse.com" : var.langfuse_base_url
    LANGFUSE_ENVIRONMENT = "azure"
  }

  app_settings = merge(local.base_settings, { for k, v in local.tracing_settings : k => v if local.tracing })

  # Environment variable -> name of the container app secret that holds its value.
  base_secrets = {
    LLM_API_KEY = "llm-api-key"
    ADMIN_TOKEN = "admin-token"
    SECRET_SALT = "secret-salt"
  }

  tracing_secrets = {
    LANGFUSE_SECRET_KEY = "langfuse-secret-key"
  }

  app_secrets = merge(local.base_secrets, { for k, v in local.tracing_secrets : k => v if local.tracing })
}

resource "azurerm_resource_group" "this" {
  name     = "${var.name}-rg"
  location = var.location
  tags     = var.tags
}

# ----- Azure OpenAI ----------------------------------------------------------------------------

resource "azurerm_cognitive_account" "openai" {
  name                  = local.openai_name
  location              = var.openai_location
  resource_group_name   = azurerm_resource_group.this.name
  kind                  = "OpenAI"
  sku_name              = "S0"
  custom_subdomain_name = local.openai_name
  tags                  = var.tags
}

# Each deployment is named after its model, so the model name the app logs and traces is the real one.
resource "azurerm_cognitive_deployment" "chat" {
  name                 = var.chat_model
  cognitive_account_id = azurerm_cognitive_account.openai.id

  model {
    format  = "OpenAI"
    name    = var.chat_model
    version = var.chat_model_version
  }

  sku {
    name     = var.chat_sku
    capacity = var.chat_capacity
  }
}

resource "azurerm_cognitive_deployment" "embedding" {
  name                 = var.embedding_model
  cognitive_account_id = azurerm_cognitive_account.openai.id

  model {
    format  = "OpenAI"
    name    = var.embedding_model
    version = var.embedding_model_version
  }

  sku {
    name     = var.embedding_sku
    capacity = var.embedding_capacity
  }

  # Azure changes the deployments of one account one at a time.
  depends_on = [azurerm_cognitive_deployment.chat]
}

# ----- container app ---------------------------------------------------------------------------

resource "azurerm_log_analytics_workspace" "this" {
  name                = "${var.name}-logs"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = var.tags
}

resource "azurerm_container_app_environment" "this" {
  name                       = "${var.name}-env"
  location                   = azurerm_resource_group.this.location
  resource_group_name        = azurerm_resource_group.this.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.this.id
  tags                       = var.tags
}

resource "azurerm_container_app" "api" {
  name                         = var.name
  container_app_environment_id = azurerm_container_app_environment.this.id
  resource_group_name          = azurerm_resource_group.this.name
  revision_mode                = "Single"
  tags                         = var.tags

  secret {
    name  = "llm-api-key"
    value = azurerm_cognitive_account.openai.primary_access_key
  }

  secret {
    name  = "admin-token"
    value = random_password.admin_token.result
  }

  secret {
    name  = "secret-salt"
    value = random_password.secret_salt.result
  }

  dynamic "secret" {
    for_each = local.tracing ? ["langfuse-secret-key"] : []

    content {
      name  = secret.value
      value = var.langfuse_secret_key
    }
  }

  dynamic "secret" {
    for_each = local.private_image ? ["registry-password"] : []

    content {
      name  = secret.value
      value = var.registry_password
    }
  }

  dynamic "registry" {
    for_each = local.private_image ? [var.registry_server] : []

    content {
      server               = registry.value
      username             = var.registry_username
      password_secret_name = "registry-password"
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8080

    traffic_weight {
      percentage      = 100
      latest_revision = true
    }
  }

  template {
    min_replicas = var.min_replicas
    max_replicas = var.max_replicas

    container {
      name   = "api"
      image  = var.image
      cpu    = 1.0
      memory = "2Gi"

      dynamic "env" {
        for_each = local.app_settings

        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.app_secrets

        content {
          name        = env.key
          secret_name = env.value
        }
      }
    }
  }
}
