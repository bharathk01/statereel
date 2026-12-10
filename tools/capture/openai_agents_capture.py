"""Capture real OpenAI Agents SDK output (a scripted Model subclass, no API key, tracing off).

Run: python tools/capture/openai_agents_capture.py  ->  tests/fixtures/real/openai_agents/
"""
import json

from agents import Agent, Runner, function_tool, set_tracing_disabled
from agents.items import ModelResponse
from agents.models.interface import Model
from agents.usage import Usage
from openai.types.completion_usage import PromptTokensDetails
from openai.types.responses import (Response, ResponseCompletedEvent, ResponseCreatedEvent,
                                    ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText,
                                    ResponseTextDeltaEvent)

from _common import CALLS, FINAL, PROMPT, REAL, SYSTEM, capture, weather, write_manifest

OUT = REAL / "openai_agents"
MODEL = "scripted-fake-model"
# (input, cached input, output) tokens per model call; the SDK reports cached tokens inside input
TOKENS = [(880, 512, 64), (1040, 768, 41)]

set_tracing_disabled(True)   # the default exporter would try to upload spans with an API key


def _turn(items):
    """First call asks for both cities; once both tool results are back, answer."""
    done = isinstance(items, list) and any(isinstance(i, dict) and i.get("type") == "function_call_output" for i in items)
    if not done:
        out = [ResponseFunctionToolCall(type="function_call", id=f"fc_{cid}", call_id=cid, name="get_weather",
                                        arguments=json.dumps({"city": city}), status="completed") for cid, city in CALLS]
        return 0, out
    msg = ResponseOutputMessage(type="message", id="msg_final", role="assistant", status="completed",
                                content=[ResponseOutputText(type="output_text", text=FINAL, annotations=[])])
    return 1, [msg]


class ScriptedModel(Model):
    async def get_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs,
                           tracing, **kwargs):
        n, out = _turn(input)
        inp, cached, outp = TOKENS[n]
        # PromptTokensDetails is normalised by the SDK itself, so this keeps working as its own
        # InputTokensDetails grows required fields
        usage = Usage(requests=1, input_tokens=inp, output_tokens=outp, total_tokens=inp + outp,
                      input_tokens_details=PromptTokensDetails(cached_tokens=cached))
        return ModelResponse(output=out, usage=usage, response_id=f"resp_{n + 1}")

    async def stream_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs,
                              tracing, **kwargs):
        # what a real Responses stream looks like from the outside: created, text deltas, completed
        n, out = _turn(input)
        inp, cached, outp = TOKENS[n]
        rid = f"resp_{n + 1}"
        base = dict(id=rid, created_at=0, model=MODEL, object="response", parallel_tool_calls=True,
                    tool_choice="auto", tools=[])
        yield ResponseCreatedEvent.model_construct(type="response.created", sequence_number=0,
                                                   response=Response.model_construct(output=[], **base))
        if n == 1:
            for i, piece in enumerate((FINAL[:20], FINAL[20:])):
                yield ResponseTextDeltaEvent.model_construct(type="response.output_text.delta", item_id="msg_final",
                                                             output_index=0, content_index=0, delta=piece,
                                                             logprobs=[], sequence_number=1 + i)
        usage = {"input_tokens": inp, "input_tokens_details": {"cached_tokens": cached},
                 "output_tokens": outp, "output_tokens_details": {"reasoning_tokens": 0},
                 "total_tokens": inp + outp}
        yield ResponseCompletedEvent.model_construct(type="response.completed", sequence_number=9,
                                                     response=Response.model_construct(output=out, usage=usage, **base))


@function_tool
def get_weather(city: str) -> str:
    """Return the current weather for a city."""
    return weather(city)


def agent():
    return Agent(name="Weather agent", instructions=SYSTEM, model=ScriptedModel(), tools=[get_weather])


async def stream_all():
    run = Runner.run_streamed(agent(), PROMPT)
    async for event in run.stream_events():
        print(event)


async def stream_items():
    # the docs' usual filter: skip raw token events, print what the agent did
    run = Runner.run_streamed(agent(), PROMPT)
    async for event in run.stream_events():
        if event.type == "run_item_stream_event":
            print(event)


if __name__ == "__main__":
    result = Runner.run_sync(agent(), PROMPT)
    tokens = {"input_tokens": sum(t[0] for t in TOKENS), "output_tokens": sum(t[2] for t in TOKENS)}
    full = {"tool_calls": 2, "paired": 2, "tool_errors": 1, "model_calls": 2}
    print("openai_agents:")
    capture(OUT, "input_list_repr", lambda: print(result.to_input_list()))
    capture(OUT, "input_list_json", lambda: print(json.dumps(result.to_input_list(), indent=2)))
    capture(OUT, "new_items", lambda: [print(i) for i in result.new_items])
    capture(OUT, "raw_responses", lambda: [print(r) for r in result.raw_responses])
    capture(OUT, "stream_events", stream_all)
    capture(OUT, "stream_items", stream_items)
    write_manifest(OUT, "openai_agents", "OpenAI Agents SDK", ["openai-agents", "openai"], {
        "input_list_repr.log": {"adapter": "python-literal", **full, "user_prompt": True},
        "input_list_json.log": {"adapter": "json", **full, "user_prompt": True},
        "new_items.log": {"adapter": "repr-stream", **full},
        # raw_responses holds only what the model sent back: calls and usage, no tool results
        "raw_responses.log": {"adapter": "repr-stream", "tool_calls": 2, "paired": 0, "tool_errors": 0,
                              "model_calls": 2, **tokens},
        "stream_events.log": {"adapter": "repr-stream", **full, **tokens},
        "stream_items.log": {"adapter": "repr-stream", **full},
    }, "tools/capture/openai_agents_capture.py (scripted Model subclass, no API key)",
        note="new_items and the stream carry no user prompt; to_input_list carries no token usage")
