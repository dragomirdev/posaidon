# Databricks notebook source
"""
06_model_endpoints.py – serving endpoints for Claude and OpenAI (optional)

Purpose
    Creates, or updates, the Model Serving endpoints that let Claude and/or an
    OpenAI GPT model vote on the desk, next to or instead of Llama:
      posaidon-claude : external model, provider Anthropic
      posaidon-gpt    : external model, provider OpenAI
    Run it only if you choose Claude, OpenAI or both. Staying with Llama needs
    no endpoint of your own: the Databricks-hosted Llama endpoint is used.

Cost and keys
    External models are billed by Anthropic or OpenAI on your own API key, not
    by Databricks. Store each key in the secret scope "posaidon" first:
      databricks secrets create-scope posaidon
      databricks secrets put-secret posaidon anthropic_api_key
      databricks secrets put-secret posaidon openai_api_key
    The endpoint reads the key from the secret; it never appears in code.

Free Databricks account
    The free account blocks the Databricks-hosted Claude and GPT models, which
    is why the desk starts on Llama. External model endpoints use your own key;
    check that your workspace allows them by creating one and testing it on
    the Serving page before you switch the desk over.

Parameters (job widgets)
    providers    : claude, openai or claude,openai
    claude_model : Anthropic model ID, for example claude-sonnet-4-5 (check
                   Anthropic's current model list)
    openai_model : OpenAI model ID, for example gpt-5 (check OpenAI's current
                   model list)
"""
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.serving import (
    AnthropicConfig,
    EndpointCoreConfigInput,
    ExternalModel,
    ExternalModelProvider,
    OpenAiConfig,
    ServedEntityInput,
)

w = WorkspaceClient()
PROVIDERS = {p.strip() for p in dbutils.widgets.get("providers").split(",") if p.strip()}
SCOPE = "posaidon"


# -----------------------------------------------------------------------------
# external_entity
# Describes one external chat model for a serving endpoint.
#
# Parameters
#   provider : "claude" or "openai"
#   model    : the provider's model ID
#
# Returns
#   A ServedEntityInput that serves the model as llm/v1/chat, with the API key
#   taken from the posaidon secret scope.
# -----------------------------------------------------------------------------
def external_entity(provider: str, model: str) -> ServedEntityInput:
    if provider == "claude":
        ext = ExternalModel(
            name=model, task="llm/v1/chat", provider=ExternalModelProvider.ANTHROPIC,
            anthropic_config=AnthropicConfig(
                anthropic_api_key=f"{{{{secrets/{SCOPE}/anthropic_api_key}}}}"))
    elif provider == "openai":
        ext = ExternalModel(
            name=model, task="llm/v1/chat", provider=ExternalModelProvider.OPENAI,
            openai_config=OpenAiConfig(
                openai_api_key=f"{{{{secrets/{SCOPE}/openai_api_key}}}}"))
    else:
        raise ValueError(f"unknown provider {provider!r}: use claude or openai")
    return ServedEntityInput(name=f"{provider}-chat", external_model=ext)


# -----------------------------------------------------------------------------
# ensure_endpoint
# Creates the endpoint, or points an existing one at the given model, so the
# job can be re-run after a model change.
#
# Parameters
#   name   : endpoint name, for example posaidon-claude
#   entity : the served entity from external_entity()
#
# Returns
#   Nothing; prints the endpoint's state.
# -----------------------------------------------------------------------------
def ensure_endpoint(name: str, entity: ServedEntityInput) -> None:
    existing = {e.name for e in w.serving_endpoints.list()}
    if name in existing:
        w.serving_endpoints.update_config_and_wait(name=name, served_entities=[entity])
    else:
        w.serving_endpoints.create_and_wait(
            name=name, config=EndpointCoreConfigInput(name=name, served_entities=[entity]))
    print(name, w.serving_endpoints.get(name).state)


# -----------------------------------------------------------------------------
# smoke_test
# Sends one short question, so a wrong key or a blocked provider shows up now
# and not during the session.
#
# Parameters
#   name : endpoint name
#
# Returns
#   Nothing; prints the model's answer or raises the error.
# -----------------------------------------------------------------------------
def smoke_test(name: str) -> None:
    from mlflow.deployments import get_deploy_client
    resp = get_deploy_client("databricks").predict(endpoint=name, inputs={
        "messages": [{"role": "user", "content": 'Reply with JSON only: {"ok": true}'}],
        "max_tokens": 20})
    print(name, "->", resp["choices"][0]["message"]["content"])


if "claude" in PROVIDERS:
    ensure_endpoint("posaidon-claude", external_entity("claude", dbutils.widgets.get("claude_model")))
    smoke_test("posaidon-claude")
if "openai" in PROVIDERS:
    ensure_endpoint("posaidon-gpt", external_entity("openai", dbutils.widgets.get("openai_model")))
    smoke_test("posaidon-gpt")
