from google import genai
from google.genai import types
from pathmaker import config, tracing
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


def traced(name, sent, call):
    """Same as retry, but each try is one box in the trace, so a 503 that was tried again shows up in red."""
    def once():
        with tracing.model_call(name, config.MODEL, sent) as box:
            response = call()
            tracing.model_result(box, response)
            return response
    return retry(once)



### 3. Function that calls the model to search on the internet something (query)

def search(query):
    """Web search with Google. On a 503, waits and tries the same model again."""
    request_configuration = types.GenerateContentConfig(
        tools=[types.Tool(google_search=types.GoogleSearch())])

    response = traced("search_web", query, lambda: client.models.generate_content(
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
    response = traced("ask", text, lambda: client.models.generate_content(model=config.MODEL, contents=contents, config=request_configuration))
    return response.parsed if schema else response.text



### 5. Full chat, where the llm gets the previous messages and files always to know the previous context (memory)

def start_chat(system, tools, messages=None):
    """Multi-turn conversation. Old messages (if any) become the chat's memory."""
    history = [types.Content(role=message["role"], parts=[types.Part(text=message["text"])]) for message in messages or []]
    # disable=True: Gemini only asks for a tool, and our own loop in send() runs it, so each step can be traced
    manual = types.AutomaticFunctionCallingConfig(disable=True)
    chat = client.chats.create(model=config.MODEL, config=types.GenerateContentConfig(system_instruction=system, tools=tools, automatic_function_calling=manual), history=history)
    chat.functions = {tool.__name__: tool for tool in tools}  # send() finds the tools here by name
    return chat



### 6. The agent loop: send the message, run the tools Gemini asks for, repeat until it answers

MAX_ROUNDS = 10  # so it can never go around forever


def send(chat, content):
    """Sends one message and returns the final response. Only the call to Gemini is tried again after a 503, never a tool that already ran."""
    sent = content if isinstance(content, str) else [part for part in content if isinstance(part, str)]  # text only, never the files
    for _ in range(MAX_ROUNDS):
        response = traced("chat", sent, lambda: chat.send_message(content))
        calls = getattr(response, "function_calls", None)
        if not calls:
            break
        content = [_run_tool(chat.functions, call) for call in calls]
        sent = "tool results"
    return response


def _run_tool(functions, call):
    """Runs one tool. If it fails, Gemini gets an error message instead, so the chat keeps going."""
    arguments = call.args or {}
    with tracing.tool_call(call.name, arguments) as box:
        try:
            result = functions[call.name](**arguments)
        except Exception as error:
            print("tool failed:", call.name, type(error).__name__)
            result = {"error": "This tool is not available right now."}
        tracing.tool_result(box, result)
    return types.Part(function_response=types.FunctionResponse(id=call.id, name=call.name, response=result))