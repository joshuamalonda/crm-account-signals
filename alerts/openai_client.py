"""The one place that calls OpenAI: asks for JSON, checks it against a schema and adds up the cost."""

import json

from alerts import config
from alerts.http_client import send_request

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"

# Running total for this run, so the cost can be printed at the end
tokens_used = {"input": 0, "output": 0}


def ask_for_json(instructions, user_text, schema, schema_name, openai_api_key):
    """Return the model's answer as a dictionary. Raises ValueError if it does not match the schema."""
    request_body = {
        "model": config.OPENAI_MODEL,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": user_text},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        },
    }
    response = send_request(
        "POST", OPENAI_CHAT_URL,
        headers={"Authorization": f"Bearer {openai_api_key}"},
        json_body=request_body,
    ).json()
    tokens_used["input"] += response["usage"]["prompt_tokens"]
    tokens_used["output"] += response["usage"]["completion_tokens"]

    answer = json.loads(response["choices"][0]["message"]["content"])
    if not matches_schema(answer, schema):
        raise ValueError(f"The {schema_name} answer does not match its schema")
    return answer


def matches_schema(value, schema):
    """Check the parts of JSON Schema we use: objects, lists, strings and fixed choices."""
    if schema["type"] == "object":
        return (isinstance(value, dict)
                and set(value) == set(schema["properties"])
                and all(matches_schema(value[name], rules) for name, rules in schema["properties"].items()))
    if schema["type"] == "array":
        return isinstance(value, list) and all(matches_schema(item, schema["items"]) for item in value)
    return isinstance(value, str) and ("enum" not in schema or value in schema["enum"])


def total_cost_in_dollars():
    return (tokens_used["input"] * config.OPENAI_INPUT_PRICE_PER_MILLION
            + tokens_used["output"] * config.OPENAI_OUTPUT_PRICE_PER_MILLION) / 1_000_000
