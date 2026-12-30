# Reads the student's CV (PDF or image) and writes what was found, so the student can check it. Saving is done in agent.py
from pathmaker import llm, prompts, schemas

### 1. Read the CV

def read_cv(file):
    """Sends the file to Gemini. Returns a StudentCV, or None if it is not a CV or nothing could be read from it."""
    # file = (data, mime_type)
    check = llm.ask("Is this file a CV? If it is, extract it.", system=prompts.CV_EXTRACTION_PROMPT, schema=schemas.FileCheck, file=file)
    if not (check and check.is_cv and check.cv) or check.cv == schemas.StudentCV():
        return None
    return check.cv



### 2. Correct the CV

def correct_cv(cv, correction):
    """Changes only what the student asked. Returns the complete corrected StudentCV, or None if the model failed."""
    message = f"Current CV: {cv.model_dump_json()}\nCorrection: {correction}"
    return llm.ask(message, system=prompts.CV_CORRECTION_PROMPT, schema=schemas.StudentCV)



### 3. Show the CV

def describe_cv(cv):
    """The CV as text for the chat. Written by code and not by the model, so the student sees exactly what will be saved."""
    found, missing = [], []
    for name, value in cv.model_dump().items():
        label = name.replace("_", " ").capitalize()
        if not value:
            missing.append(label.lower())
        elif isinstance(value, list):
            found.append(f"- **{label}:**" + "".join(f"\n  - {item}" for item in value))
        else:
            found.append(f"- **{label}:** {value}")
    text = "\n".join(found)
    if missing:
        text += f"\n\nNot found: {', '.join(missing)}."
    return text
