# BI Copilot on Azure

Terraform for one deployment: an Azure OpenAI account with a chat and an embedding model, and the API as a
container app that calls them. Nothing here has been applied by the author of this configuration; `terraform
validate` runs in CI, and the first `terraform apply` is yours.

The app needs no Azure-specific code. Azure OpenAI's v1 endpoint (`https://<account>.openai.azure.com/openai/v1/`)
speaks the OpenAI API, so the settings the app uses everywhere point it there: `LLM_BASE_URL`, `LLM_API_KEY` and
`LLM_MODEL` (the deployment name).

## What it creates

| Resource | Purpose |
|---|---|
| Resource group `<name>-rg` | Holds everything below; deleting it removes the deployment |
| Azure OpenAI account | Chat and embedding endpoint; its key becomes a container app secret |
| Two model deployments | The chat model you choose, and `text-embedding-3-small` |
| Log Analytics workspace | Container logs, 30 days |
| Container Apps environment + app | The API and UI on HTTPS, 1 vCPU / 2 GiB, scale to zero by default |

Plus three generated values (a name suffix, the admin token, the hashing salt): ten Terraform resources in all.
The warehouse is the SQLite file built into the image and the vectors are in memory, as on the free Render
deployment, so the question log does not survive a restart.

## Cost

You pay for what the app uses: model tokens, container time while a replica is up (none while scaled to zero) and
log ingestion. `global_daily_limit` caps model-backed answers per day and therefore the model spend. Check the
current prices for your region before you apply; none are quoted here because they change.

## Deploy

```bash
az login
az account set --subscription <subscription id>
export ARM_SUBSCRIPTION_ID=$(az account show --query id -o tsv)

# 1. The image. Run the "Publish image" workflow (Actions tab), then make the package public
#    (github.com > your profile > Packages > bicopilot > Package settings), or pass registry_username and
#    registry_password below.

# 2. The models your subscription can deploy:
az cognitiveservices model list -l eastus2 \
  --query "[?model.format=='OpenAI'].{name:model.name, version:model.version}" -o table

# 3. Apply.
cd infra/azure
cp terraform.tfvars.example terraform.tfvars      # set chat_model and chat_model_version
terraform init
terraform apply

# 4. Check it.
curl "$(terraform output -raw health_url)"        # 503 "starting" for the first minute, then 200
python ../../scripts/smoke_live.py "$(terraform output -raw app_url)"
```

`terraform output -raw admin_token` prints the token for `/admin` and `/runs`.

## Figures worth recording after the first apply

- resources under Terraform: `terraform state list | wc -l`
- regions: `location` and `openai_location`
- time to deploy: the duration `terraform apply` prints
- latency and cost per question on this deployment: `/admin/api/performance` with the admin token, or
  `eval/llm_eval.py` pointed at this endpoint (set `llm_price_input_per_mtok` and `llm_price_output_per_mtok`).
  Both come with the usage and latency reporting, which is a separate change; without it the app ignores the
  two price settings

## Notes

- **State holds secrets.** The state file contains the Azure OpenAI key and the admin token. It is ignored by git
  here; for anything shared, use a remote backend with access control.
- **Reasoning effort.** The app sends `reasoning_effort=low` by default. For a chat model that rejects the
  parameter set `llm_reasoning_effort = ""`.
- **Scale.** `max_replicas` stays 1 because the answer cache and the run log live in the container. Move them to
  Redis (`CACHE_URL`) and Postgres (`DATABASE_URL`) first if you need more.
- **Lock file.** Commit the `.terraform.lock.hcl` that `terraform init` writes, so later runs use the same
  provider versions.
- **Remove it.** `terraform destroy`.
