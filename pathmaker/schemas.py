from pydantic import BaseModel, Field
from typing import Literal


### 1. Schema for the time windows, for the schedule
class TimeWindow(BaseModel):
    start: str = Field(description="Start time in 24-hour HH:MM format, for example 10:00.")
    end: str = Field(description="End time in 24-hour HH:MM format, for example 12:00.")



### 2. Schema for the student profile

class StudentProfile(BaseModel):
    name: str | None = None
    age: int | None = None
    field_of_study: str | None = Field(default=None, description="The student's degree or area of study.")
    interests: list[str] = Field(default=[], description="Topics, skills or technologies the student likes.")
    availability: list[TimeWindow] = Field(default=[], description="Time windows when the student is free at the fair. Leave empty if not stated.")
    intents: list[str] = Field(default=[],description="What the student wants from the fair, such as internship, job or networking. Leave empty if not stated.")
    companies_of_interest: list[str] = Field(default=[], description="Career fair companies the student wants to see or likes.")


### 3. Schema for the student cv, separate from the profile

class StudentCV(BaseModel):
    name: str | None = None
    age: int | None = None
    contacts: list[str] = Field(default_factory=list, description="Email, phone, LinkedIn, GitHub or other links.")
    location: str | None = None
    education: list[str] = Field(default_factory=list, description="Degrees, with school, dates and relevant courses.")
    experience: list[str] = Field(default_factory=list, description="Jobs, internships and volunteering.")
    technical_skills: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list, description="Each language with its level.")
    interests: list[str] = Field(default_factory=list)
    goals: str | None = Field(default=None, description="What the student is looking for, such as an internship or a job.")



### 4. Schema to idenfify if the file is a cv or not

class FileCheck(BaseModel):
    is_cv: bool
    cv: StudentCV | None = None



### 5. Questions to ask at a company stand

class Questions(BaseModel):
    questions: list[str] = Field(description="Five short questions to ask at the stand.")



### 6. What to do after talking with a company

class NextStep(BaseModel):
    action: Literal["email", "linkedin", "open_day", "apply"]
    reason: str = Field(description="One sentence explaining why.")
    message: str = Field(description="A short draft message for email or LinkedIn. Empty for other actions.")



### 7. Next steps schema

class NextSteps(BaseModel):
    steps: list[NextStep] = Field(description="One to three next steps, in the order to do them.")



### 8. Voice message

class Transcript(BaseModel):
    text: str = Field(default="", description="The exact words spoken. Empty if nobody speaks.")


### 9. A company at the fair, filled in by an admin in the company form

class Company(BaseModel):
    name: str = Field(min_length=1)
    field: str = Field(min_length=1)
    roles: list[str] = Field(min_length=1)
    keywords: list[str] = []
    description: str = ""
    location: str = ""
    work_mode: str = ""
    requirements: list[str] = []
    languages: list[str] = []
    paid: bool = False
    duration_months: int | None = None
    application_deadline: str | None = None
    how_to_apply: str = ""
    stand: str = ""
    open_day: str | None = None
    website: str = ""
    linkedin: str = ""