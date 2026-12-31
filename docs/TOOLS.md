# PathMaker tools

These are the tools the assistant can use during a chat. Tools that save or delete something always ask the student first.

## Companies

**match_companies** finds the three companies that best fit the student's field of study and interests.

**get_company_info** shows the details of one company, such as what it does, its open roles, its stand and its Open Day.

**list_companies** shows all the companies at the fair and their roles.

**search_web** searches Google for things that aren't in our company data.

## Schedule

**get_schedule** shows the student's saved schedule.

**build_schedule** makes a new schedule that fits the student's free time and replaces the old one.

**add_to_schedule** adds one company to the schedule, or moves it to another time.

**remove_from_schedule** removes one company from the schedule.

**adjust_schedule** moves or removes visits when the student's free time changes.

**reorder_schedule** changes the order of the visits, for example "HealthAI after DataCorp". The visits swap the times they already have.

**confirm_schedule** saves the schedule the assistant proposed, after the student says yes. The schedule tools above only propose changes.

## Confirmations

**confirm_availability** saves the student's new free time after they say yes. Saved visits that no longer fit are moved, or removed if there is no free time left.

**reject** drops a change that is waiting for an answer when the student says no. It works for the schedule, free time, feedback, deleting feedback, the CV and deleting all the data.

## Visits and feedback

**generate_questions** writes five questions the student can ask at a company's stand.

**suggest_next_step** suggests what to do after a visit: send an email, send a LinkedIn message, go to the Open Day or apply.

**save_feedback** saves what the student thought of a company.

**get_feedback** shows the feedback the student saved.

**delete_feedback** deletes the feedback about one company.

## CV and files

**correct_cv** corrects something that was read wrong from the student's CV, and shows the details again.

**save_cv** saves the CV details after the student says they are right.

**search_files** reads the files uploaded in the chat again to answer a question.

## Personal data

**delete_my_data** deletes the student's profile, CV, schedule and feedback. The app first lists what will be deleted and waits for a yes. Past chats and uploaded files stay.
