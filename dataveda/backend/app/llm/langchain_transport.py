"""LangChain model call with the same shape as the gateway's transport."""

from collections.abc import Callable

from app.core.config import Settings
from app.llm.gateway import TransportError


def langchain_transport(settings: Settings) -> Callable:
    """The gateway keeps budget, cache and retries; LangChain makes the call."""

    def send(model: str, messages: list[dict], max_tokens: int, json_mode: bool):
        import openai
        from databricks_langchain import ChatDatabricks
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = ChatDatabricks(
            endpoint=model, temperature=settings.llm_temperature, max_tokens=max_tokens,
            timeout=settings.llm_timeout_s, max_retries=0,
        )
        if json_mode:
            llm = llm.bind(response_format={"type": "json_object"})
        kinds = {"system": SystemMessage, "user": HumanMessage}
        try:
            reply = llm.invoke([kinds[m["role"]](content=m["content"]) for m in messages])
        except openai.APIStatusError as error:
            raise TransportError(error.status_code) from error
        except openai.APIConnectionError as error:  # includes timeouts
            raise TransportError(None) from error
        usage = reply.usage_metadata
        return reply.content, usage and (usage["input_tokens"], usage["output_tokens"])

    return send
