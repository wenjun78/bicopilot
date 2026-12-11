variable "subscription_id" {
  description = "Azure subscription to deploy into. Leave null to use ARM_SUBSCRIPTION_ID from the environment."
  type        = string
  default     = null
}

variable "name" {
  description = "Base name of the resources: 3 to 21 lowercase letters, digits or hyphens, starting with a letter."
  type        = string
  default     = "bicopilot"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,20}$", var.name))
    error_message = "Use 3 to 21 lowercase letters, digits or hyphens, starting with a letter."
  }
}

variable "location" {
  description = "Region of the resource group and the container app."
  type        = string
  default     = "southeastasia"
}

variable "openai_location" {
  description = "Region of the Azure OpenAI account. Pick one where your subscription has quota for the chat model."
  type        = string
  default     = "eastus2"
}

variable "tags" {
  description = "Tags put on every resource."
  type        = map(string)
  default     = { project = "bicopilot" }
}

# ----- models ----------------------------------------------------------------------------------

variable "chat_model" {
  description = "Chat model to deploy, as `az cognitiveservices model list -l <openai_location>` names it."
  type        = string
}

variable "chat_model_version" {
  description = "Version of the chat model, from the same listing."
  type        = string
}

variable "chat_sku" {
  description = "Deployment type of the chat model."
  type        = string
  default     = "GlobalStandard"
}

variable "chat_capacity" {
  description = "Rate limit of the chat deployment, in thousands of tokens per minute."
  type        = number
  default     = 50
}

variable "embedding_model" {
  description = "Embedding model to deploy. The app's vectors are sized for text-embedding-3-small."
  type        = string
  default     = "text-embedding-3-small"
}

variable "embedding_model_version" {
  description = "Version of the embedding model."
  type        = string
  default     = "1"
}

variable "embedding_sku" {
  description = "Deployment type of the embedding model."
  type        = string
  default     = "GlobalStandard"
}

variable "embedding_capacity" {
  description = "Rate limit of the embedding deployment, in thousands of tokens per minute."
  type        = number
  default     = 50
}

variable "llm_reasoning_effort" {
  description = "reasoning_effort sent with every chat call. Set it to an empty string for a model that does not accept the parameter."
  type        = string
  default     = "low"
}

variable "reranker" {
  description = "Reranker over the retrieved chunks: llm (one more model call on the full path), lexical or none."
  type        = string
  default     = "llm"
}

variable "llm_price_input_per_mtok" {
  description = "USD per million input tokens on the chat model, for the cost per question. 0 leaves the cost empty."
  type        = number
  default     = 0
}

variable "llm_price_output_per_mtok" {
  description = "USD per million output tokens on the chat model. 0 leaves the cost empty."
  type        = number
  default     = 0
}

# ----- container app ---------------------------------------------------------------------------

variable "image" {
  description = "Container image of the API. The Publish image workflow pushes this one."
  type        = string
  default     = "ghcr.io/wenjun78/bicopilot:latest"
}

variable "registry_server" {
  description = "Registry of a private image. Ignored while registry_username is empty."
  type        = string
  default     = "ghcr.io"
}

variable "registry_username" {
  description = "User for a private image. Leave empty when the image is public."
  type        = string
  default     = ""
}

variable "registry_password" {
  description = "Password or token for a private image (for ghcr.io: a token with read:packages)."
  type        = string
  default     = ""
  sensitive   = true
}

variable "min_replicas" {
  description = "0 lets the app scale to zero when idle; the first question after that waits for a cold start."
  type        = number
  default     = 0
}

variable "max_replicas" {
  description = "Keep 1 unless the cache and the run log move out of the container (Redis, Postgres)."
  type        = number
  default     = 1
}

variable "cors_origins" {
  description = "Origins allowed to call the API from a browser, comma separated."
  type        = string
  default     = "https://wenjun78.github.io"
}

variable "visitor_per_minute" {
  description = "Questions per minute per visitor."
  type        = number
  default     = 6
}

variable "visitor_daily_limit" {
  description = "Questions per day per visitor."
  type        = number
  default     = 25
}

variable "global_daily_limit" {
  description = "Model-backed answers per day, site-wide. This caps what the deployment can spend on the model."
  type        = number
  default     = 300
}

# ----- tracing (optional) ----------------------------------------------------------------------

variable "langfuse_public_key" {
  description = "Langfuse public key. Tracing is on when this and the secret key are both set."
  type        = string
  default     = ""
}

variable "langfuse_secret_key" {
  description = "Langfuse secret key."
  type        = string
  default     = ""
  sensitive   = true
}

variable "langfuse_base_url" {
  description = "Langfuse server. Empty uses Langfuse Cloud (EU)."
  type        = string
  default     = ""
}
