from google import genai
from google.genai import types
from pathmaker import config
from google.genai import errors, types
import time



client = genai.Client(api_key=config.API_KEY)



### 1. Function needed to return the files and text together

def files_and_text(text, files):
    return [types.Part.from_bytes(data=data, mime_type=mime) for data, mime in files] + [text]



### 2. Retry: Google's model is sometimes overloaded (503), so the same call is tried again

def retry(call):
    """Runs call(). On a 503 it waits and tries again, up to config.MODEL_ATTEMPTS times in total. Any other error is raised at once."""
    for attempt in range(config.MODEL_ATTEMPTS):
        try:
            return call()
        except errors.APIError as error:
            if error.code != 503 or attempt == config.MODEL_ATTEMPTS - 1:
                raise
            time.sleep(config.RETRY_PAUSE)



### 3. Function that calls the model to search on the internet something (query)

def search(query):
    """Web search with Google. On a 503, waits and tries the same model again."""
    request_configuration = types.GenerateContentConfig(
        tools=[types.Tool(google_search=types.GoogleSearch())])

    response = retry(lambda: client.models.generate_content(
        model=config.MODEL, contents=query, config=request_configuration))
    return response.text



### 4. Single chat, used to get stuff from the llm without a full conversation

def ask(text, system=None, schema=None, file=None):
    """One-shot question. With a schema, returns a validated Pydantic object."""
    request_configuration = types.GenerateContentConfig(system_instruction=system)
    if schema:
        request_configuration.response_mime_type = "application/json"
        request_configuration.response_schema = schema
    contents = files_and_text(text, [file] if file else [])
    response = retry(lambda: client.models.generate_content(model=config.MODEL, contents=contents, config=request_configuration))
    return response.parsed if schema else response.text



### 5. Full chat, where the llm gets the previous messages and files always to know the previous context (memory)

def start_chat(system, tools, messages=None):
    """Multi-turn conversation. Old messages (if any) become the chat's memory."""
    history = [types.Content(role=message["role"], parts=[types.Part(text=message["text"])]) for message in messages or []]
    return client.chats.create(model=config.MODEL, config=types.GenerateContentConfig(system_instruction=system, tools=tools), history=history)



### 6. Sends one message in a full chat.
# After a 503 the same message is sent again, so a tool may run twice. The tools that write (schedule, feedback)
# save the same value again, so this is safe. The worst case: a second delete finds nothing and the answer says so.

def send(chat, content):
    return retry(lambda: chat.send_message(content))
