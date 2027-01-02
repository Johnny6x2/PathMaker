# PathMaker tools

These are the tools the assistant can use during a chat. Tools that save or delete something always ask the student first.

## Companies

**match_companies** finds the three companies that best fit the student's field of study and interests.

**get_company_info** shows the details of one company, such as what it does, its open roles, its stand and its Open Day.

**list_companies** shows all the companies at the fair and their roles.

## Schedule

**get_schedule** shows the student's saved schedule.

**build_schedule** makes a new schedule that fits the student's free time and replaces the old one.

**add_to_schedule** adds one company to the schedule, or moves it to another time.

**remove_from_schedule** removes one company from the schedule.

**adjust_schedule** moves or removes visits when the student's free time changes.

**reorder_schedule** changes the order of the visits, for example "HealthAI after DataCorp". The visits share the times they already have.

**swap_visits** swaps the times of two visits, for requests like "swap DataCorp and HealthAI".

**confirm_schedule** saves the schedule the assistant proposed, after the student says yes. The schedule tools above only propose changes.

## Confirmations

**confirm_availability** saves the student's new free time after they say yes. Saved visits that no longer fit are moved, or removed if there is no free time left.

**reject** drops a change that is waiting for an answer when the student says no. It works for the schedule, free time, questions, next steps, feedback, deleting feedback, the CV and deleting all the data.

## Questions and answers

Each company can have up to 20 questions. The tools that add, change or delete them only propose the change.

**generate_questions** writes five questions the student can ask at a company's stand.

**get_questions** shows the saved questions and answers, for one company or for all of them.

**add_questions** adds questions for a company, written by the assistant or by the student.

**update_question** changes the text of a question, writes down the company's answer, or marks the question as asked or not asked.

**delete_questions** deletes questions of one company by their number.

**confirm_questions** saves the proposed question changes after the student says yes.

## Next steps

The student has one list of next steps, with up to 20 items. The tools that add, change, delete or reorder them only propose the change.

**suggest_next_step** suggests one to three steps after a visit: send an email, send a LinkedIn message, go to the Open Day or apply.

**suggest_steps** suggests what the student can do now. New suggestions replace the old ones, but the student's own steps and the ones already done stay.

**get_next_steps** shows the saved next steps and whether each one is done.

**add_next_steps** adds steps to the list, at the end or at a chosen position.

**update_next_step** changes the text of a step, or marks it as done or not done.

**delete_next_steps** deletes steps by their number.

**reorder_next_steps** changes the order of the steps.

**confirm_next_steps** saves the proposed list after the student says yes.

## Feedback

**save_feedback** saves what the student thought of a company.

**get_feedback** shows the feedback the student saved.

**delete_feedback** deletes the feedback about one company.

## CV and files

**correct_cv** corrects something that was read wrong from the student's CV, and shows the details again.

**save_cv** saves the CV details after the student says they are right.

**search_files** reads the files uploaded in the chat again to answer a question.

## Personal data

**delete_my_data** deletes the student's profile, CV, schedule, feedback, next steps and questions. The app first lists what will be deleted and waits for "yes, delete all my data". Past chats and uploaded files stay.

## Reference
Common failure: most tools return {"error": "This is not available right now."} on an exception.

Wrong arguments or an unknown tool return an error that says what to correct. An unknown company returns an error that points to `list_companies`. The code checks that the student's message starts with a yes before a proposed change is saved. Deleting all the data needs the exact words "yes, delete all my data".

| Tool (parameters) | Returns | Specific failures |
|---|---|---|
| match_companies(field_of_study="", interests=[]) | matches (max 3) | no match; data unavailable |
| get_company_info(name) | company record | not found; data unavailable |
| list_companies() | companies | data unavailable |
| get_schedule() | schedule | common |
| build_schedule(companies) | proposal, did_not_fit | unknown company; nothing fits |
| add_to_schedule(company, start="", replace=False) | proposal | no availability; unknown company; bad or busy time |
| remove_from_schedule(company) | proposal | not in schedule |
| adjust_schedule() | proposal, affected, removed | common |
| reorder_schedule(companies) | proposal | company not scheduled |
| swap_visits(first, second) | proposal | company not scheduled |
| confirm_schedule() | saved_schedule | nothing waiting |
| confirm_availability() | saved_availability, saved_schedule | nothing waiting |
| reject(kind, company="") | dropped | nothing matching is waiting |
| generate_questions(company) | questions | unknown company |
| get_questions(company="") | questions | unknown company |
| add_questions(company, texts, position=0, more=False) | proposal | unknown company; already has questions; limit 20 |
| update_question(company, question_id, text="", answer="", status="") | proposal | bad number or status |
| delete_questions(company, question_ids) | proposal | bad numbers |
| confirm_questions(company="") | saved | nothing waiting |
| suggest_next_step(company, feedback) | steps | unknown company |
| suggest_steps(texts) | proposal | common |
| get_next_steps() | next_steps | common |
| add_next_steps(texts, position=0) | proposal | limit 20 |
| update_next_step(step_id, text="", status="") | proposal | bad id or status |
| delete_next_steps(step_ids) | proposal | bad ids |
| reorder_next_steps(step_ids) | proposal | ids incomplete |
| confirm_next_steps() | saved_next_steps | nothing waiting |
| save_feedback(company, feedback, warning="", confirmed=False) | waiting_for_yes or saved | unknown company |
| get_feedback() | feedback | common |
| delete_feedback(company, confirmed=False) | confirmation or deleted | no feedback |
| correct_cv(correction) | confirmation | no CV; correction failed |
| save_cv(confirmed=False) | confirmation or saved | nothing waiting |
| search_files(question) | answers | "This tool is not available right now." |
| delete_my_data(confirmed=False) | confirmation or deleted | common |

## Confirmation and repeating

**Asks first:** changes to the schedule, availability, questions, next steps, feedback, CV and deletion of saved data wait for a "yes".

**Safe to repeat:** reading and generating tools change nothing. Tools that only propose a change save nothing until it is confirmed.