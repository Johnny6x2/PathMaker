from google import genai
from google.genai import types

from pathmaker import config

client = genai.Client(api_key=config.API_KEY)



### Function needed to return the files and text together

def files_and_text(text, files):
    return [types.Part.from_bytes(data=data, mime_type=mime) for data, mime in files] + [text]



### Single chat, used to get stuff from the llm without a full conversation

def ask(text, system=None, schema=None, file=None):
    """One-shot question. With a schema, returns a validated Pydantic object."""
    request_configuration = types.GenerateContentConfig(system_instruction=system)
    if schema:
        request_configuration.response_mime_type = "application/json"
        request_configuration.response_schema = schema
    response = client.models.generate_content(model=config.MODEL, contents=files_and_text(text, [file] if file else []), config=request_configuration)
    return response.parsed if schema else response.text



### Full chat, where the llm gets the previous messages and files always to know the previous context (memory)

def start_chat(system, tools, messages=None):
    """Multi-turn conversation. Old messages (if any) become the chat's memory."""
    history = [types.Content(role=message["role"], parts=[types.Part(text=message["text"])]) for message in messages or []]
    return client.chats.create(model=config.MODEL, config=types.GenerateContentConfig(system_instruction=system, tools=tools), history=history)