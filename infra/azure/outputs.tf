output "app_url" {
  description = "Public URL of the API and UI."
  value       = local.app_url
}

output "health_url" {
  description = "Answers 503 while the warehouse loads, then 200 with the model, retrieval and tracing in use."
  value       = "${local.app_url}/healthz"
}

output "openai_base_url" {
  description = "What the app uses as LLM_BASE_URL."
  value       = local.llm_base_url
}

output "chat_deployment" {
  description = "Deployment the app calls as LLM_MODEL."
  value       = azurerm_cognitive_deployment.chat.name
}

output "embedding_deployment" {
  description = "Deployment the app calls as EMBEDDING_MODEL."
  value       = azurerm_cognitive_deployment.embedding.name
}

output "resource_group" {
  description = "Everything this configuration creates lives in this resource group."
  value       = azurerm_resource_group.this.name
}

output "admin_token" {
  description = "Bearer token for /admin and /runs: terraform output -raw admin_token"
  value       = random_password.admin_token.result
  sensitive   = true
}
