# Changelog

All notable changes to Applire are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.50.7] – 2027-01-01

- **No more "Enclosure: CV" under the letter.** The CV comes with it anyway. Only if you enclose certificates does the letter still list what comes with it.
- **A new version is shown once its file is there.** The apps for Mac and Windows are added a few minutes after a release. Until then, the notice led to a page without them. Now the app tells you only when its file is there. Docker and Python are not affected.
- **No third page if two are enough.** With ten or more stations, the CV could run on to a third page although it fitted on two. No line is lost by this, but type and spacing can be a little tighter.
- **One click back to the job ad.** The link is now next to the company instead of in the menu. It comes up again after a download, until you mark the application as sent. If the ad came as text or as a file, you can add the link yourself.
- **The stamp "Invited" is a stamp again.** It was drawn far too large, with one letter below the other.
- **Deputy or head? Applire asks.** If your files call the same job "Stellvertretende Stationsleitung" and "Head Nurse", Applire asks which is right instead of keeping both. Once you have answered, later files do not change it.

## [0.50.6] – 2027-01-01

- **Applire takes more care with a skill you limited.** If you said "no line management, only professional guidance", it could still add "people management" to your skills because the ad asked for it. It no longer does so when you meet that point only in part or not at all and what you said is about it. If such a skill is in the CV anyway, the last check is reminded of what you said.
- **A figure the team or the plant reached stays theirs.** If you say in an answer that "the team cut lead time from 9 to 4 days", the profile keeps "the team". Until now it could get lost, and the result looked like yours alone.
- **A deputy stays a deputy.** "Stellvertretende Stationsleitung" no longer turns into "Stationsleitung" or "Head Nurse" on the CV. If you name a higher title in an answer, or join an entry with one that has a higher title, Applire asks which one is right.

## [0.50.5] – 2026-12-30

- **"Different opening"** is offered for the letter: one click, and it starts with something else you did.
- **"Rewrite documents"** is what the button is called now, because it always writes both, CV and letter.
- **Names inside compounds are checked too.** "SCRUM-Einführung" or "auth0" needs evidence like any other name; a known word beside it is not enough.
- "2 Mio. €" is no longer torn apart at the end of a line.
- **New versions show up sooner.** Opening the settings looks for one right away. The start page now names it even if no application is open, and if GitHub does not answer, Applire asks again after an hour instead of a day.

## [0.50.4] – 2026-12-29

- **The letter opens with what the job is about.** It first settles what somebody in this job will be judged by, and proves that in its first paragraph. What else impresses comes after it.
- **Questions use words you know.** Norms and methods from the ad are no longer asked for by name alone, but by what one does there.
- **A title can stand in the profile in two languages**, such as "IT Specialist" and "Fachinformatikerin". Applire uses the one that fits the CV, and may ask for it instead of guessing the name of a qualification.
- **Nobody gets better at a language on the way into the CV.** The level is at most the one in the profile, and the levels from LinkedIn are put into plain words.
- **No search terms in brackets** at the end of a line.

## [0.50.3] – 2026-12-29

- **Words with a hyphen stay on one line in the CV.** At the end of a line, software read "Key-User" as "KeyUser" and could miss it. Only words too wide for their column are still broken.
- **The letter says why this job, and not just anyone's words.** It now settles first which thing you did meets which thing in the ad, and builds on that. If your answer about your motivation is general, it is no longer handed back or translated.
- **The question about your motivation starts from your own work**, so that the answer is one only you can give.
- **The address above the letter can be changed in the chat**, too. Until now only a click on it worked, and the chat did not say so.
- **How long you have led people** gets into the summary when the ad asks for it, and a task the ad names only in passing is asked about as well.
- **What you remove from your profile can be taken back** right after, with one click.
- **Dates are understood the way people write them**, such as "May 2019" or "01.05.2019". One that cannot be read is no longer dropped without a word: the old one stays, and Applire says so.
- **A file that could not be read is still named after the import**, not only while it runs.
- **If you change the person a letter goes to, Applire asks whether the greeting still fits.** The change can be undone.
- **Smaller things:** a long answer survives reloading the page. A link to something deleted leads back to the overview. The example can be opened even after a first file that did not work. A dead link stays in the field, so that a typo can be put right. Escape closes the sheets beside the document. Word files carry the date they were made.
- **The apps are called the same in every release**, without the version in the name, so that a link to the latest one stays right. And the pre-release you tried is the very file that becomes the release.
- **The readme is corrected**, after an agent followed it word by word: a password for Docker, backup and restore, and how to update.

## [0.50.2] – 2026-12-29

- **Word of pre-releases**, if you want it: a second switch in the settings, under the one for new versions. It is off unless you turn it on.
- **After the first application you sent, Applire asks once** for a star on GitHub or a recommendation. It is a note beside the page, not a window, and it does not come back.
- **Applire looks for a new version as soon as you allow it**, not only the next day.
- **Linux has its own way in the readme:** Docker or the finished Python package, without the source and without Node.js.

## [0.50.1] – 2026-12-29

The first full release of the new Applire. Everything under 0.50.0 belongs to it, including the upgrade notes.

- **CV and letter download one by one** for portals that ask for separate files. "Download" now lets you choose: CV, letter, or everything in one PDF.
- **A station in the CV stays on one page.** Applire first sets the page a little tighter or looser, then moves the whole station overleaf. Only one that would leave a big hole or cost a page is split, with at least two lines on either side.
- **An application marked as sent gets a stamp** on its first page in the preview, with the date. The files stay clean.
- **The Mac app is for Apple chips only** (M1 or newer). On a Mac with an Intel chip, Applire runs with Docker or Python.
- **Feedback is a plain mail.** The report that could go with it is gone from the menu for now.

## [0.50.0] – 2026-12-29 (pre-release)

Applire starts over. Same purpose, new program: nothing of 0.48 is left in the code except the experience with it. The version before stays available on the branch [`0.x`](https://github.com/Applire/Applire/tree/0.x).

### Upgrade notes
- **This is not an update of an existing installation.** An installation of 0.48 or older keeps running as it is, but `docker compose pull` brings it nothing new: the images `applire-backend`, `applire-frontend` and `applire-nginx` end with 0.48, the new one is `ghcr.io/applire/applire`.
- **Data is not carried over.** Set up 0.50 in a new folder and give it your CVs again. Your old installation and its database are not touched.
- **Not carried over:** user accounts and administration, and all settings in `.env`. The MCP server is a new one: agents need a new key and find other tools ([docs/MCP.md](docs/MCP.md)).

### New
- **Every line has its evidence.** CVs, letters and skills cite what they rest on, down to the sentence in your own file. What has no evidence does not reach the paper.
- **Several old CVs become one profile.** What agrees is joined with every detail kept. If two entries look like the same thing but differ, you are asked once. Columns in a PDF are read one after the other, and an answer that contradicts your old CVs corrects them.
- **One question at a time** instead of scores, gap lists and warnings. Answers are kept for every later application.
- **One program instead of several services.** `applire` starts everything, on a laptop or a server.
- **An app for Mac and Windows.** Download, double click, done: no terminal, no Python. It is not signed yet, the [README](README.md#as-an-app-for-mac-and-windows) says how to open it.
- **Documents in the company's colours**, four templates for CV and letter, PDF, Word and plain text, checked by reading the finished PDF back.
- **Say what should be different.** A wish changes the page, or you hear why it did not. What you mention about yourself is kept for the next application.
- **Feedback in the menu** opens a mail to us. If you want, it also makes a report of what happened, without your name and contact details, for you to look into and attach. The mail then says that you consent to our reading it. Applire sends nothing itself. In a terminal, `applire report` does the same for all profiles.
- **Agents (MCP)** can add jobs, ask the questions, have documents written and changed. What they note about you counts once you have confirmed it. Claude Desktop connects through a `command` that Applire shows.
- **Mistakes in the profile are quick to fix.** Skills, languages and certificates can be edited and added, and two entries joined. An agent can prepare corrections: you see before and after, with words that are not yours underlined, and accept or decline.
- **A job page that lets no program in** is no dead end: the application says what went wrong and takes the text of the ad or another link.
- **Several people** can have a profile on one instance.
- **Your choice of model**, including one on your own computer. Whole applications have been written over OpenRouter, Anthropic, OpenAI, Mistral and Requesty. Ollama and an address of your own carry a small "Beta": they should work, but have not been tried enough. With Ollama, Applire asks for the room a long text needs, whatever Ollama is set to.
- **Word of new versions**, if you allow it. Applire then asks GitHub once a day and links the right download.

## [0.48.0-beta] – 2026-12-26 (Sorbet, interim release)

### The document page: edit where you read (Sorbet; ADR-050, ADR-081 and ADR-107 amended 2026-12-25; #892)
- **Each section of the preview has an edit button.** It opens the editor on that section and works with mouse, keyboard and touch. The buttons are not part of the document: PDF, Word file and ATS text are unchanged. API: `GET /api/cv/{id}/html` and `GET /api/cover-letter/{id}/html` take `edit_targets=true`, which marks the editable sections; the default is unchanged.
- **CV and cover letter are two tabs of one view.** The panel stays as you left it when you switch. If there is no letter yet, the tab says so and offers to create one.
- **Open points come one after the other**, "Point 1 of 2", each with its place marked in the document. The box above the download says how many are open; the notice you see when you download still names every one.
- **An unsaved change is asked about** before you open another section, tab or document, and before a PDF or Word download: save and download, download without the change, or go back.
- **With the keyboard, opening a section puts you in its first field.** Closing it puts you back on its edit button. The question about an unsaved change takes the focus too; Escape means "back".
- On the phone you now see the same page. The bar at the bottom and its pop-ups are gone.
- Profile match, storage date and the signature switch are now under *Actions*.

### A first start with one step at a time (Sorbet; ADR-109; #887)
- **A new account sees one thing to do per screen:** upload your CV, add the job posting, watch your files being read. The menu comes after that. "Continue later" leads to the dashboard, which names the next step, and you come back to the screen you left, on any device.
- If you have no job posting yet, or no CV at hand, the screen offers you another way to go on.
- The posting you typed or pasted is still there after a reload or "Continue later", until you send it. Files you chose and did not upload cannot be kept; Applire asks before you leave.
- **If no file can be read, you can still go on.** If no profile came out of your files, the application card says so and leads to the page where you upload another CV or answer a few questions instead. The questions open for the job posting you have already added. If you begin the questions and upload a CV after all, the comparison starts once the file is read, and your open question stays. API: comparison state `no_profile`, `waiting_postings` in the import status, and 409 `profile_required` instead of a comparison that can only fail.
- If you already have a profile, you see none of this. Step 1 of an application is now called "Files" („Unterlagen“).

### The import goes on without you, and so does the comparison (Sorbet; ADR-109; #888)
- **Applire compares your profile with the job as soon as every file is read, also when the page is closed.** Before, the browser started the comparison, so closing the page left it undone. A job you add while files are being read is compared with the complete profile.
- **The import card names every file with its state** on the dashboard, on the profile page and in the first start, and updates by itself. When everything is read, it shows the finished comparison and contradictions between your files.
- **A file that could not be read is named with the reason.** You choose another file or go on without it.
- **Applire asks about a file that is not a CV or has another person's name in it.** You add it anyway or leave it out; the other files go on meanwhile, and the comparison waits for your answer.
- If Applire is restarted during an import, the unread files are shown as not read and a comparison that was under way starts again.
- A slow comparison no longer replaces the result of a newer one.
- API: `GET /api/profile/import-status`, `POST /api/profile/import-jobs/{id}/settle` and `/answer`, `POST /api/job/analyze` with `start_workflow`, `comparison` on applications. MCP: `get_import_status`, `settle_import_file`.

### The match with the job on every application card (Sorbet; ADR-035 amended 2026-12-26; #891)
- **Each card on the dashboard shows how far your profile matches the job**, the same number as the gaps page, from the same stored comparison. If your profile has changed since then, the card says so.
- **Without a comparison there is no number.** The card says so and "Start comparison" starts it. You stay on the dashboard, and the card shows the result when it is there. If a consent, a key or a limit stops it, the card names that.
- The progress bar on the card is gone: it stood at fixed values and would have read as a second match value.
- "Open" also works on applications your agent added without starting a workflow.
- API and MCP: `match_score`, `match_inputs_changed` and `comparison_error` on applications (`GET /api/applications`, `list_applications`, `get_application`).

### The follow-up questions start with the first question (Sorbet; #890)
- **The page before the first question is gone.** One line above the question says how long it usually takes and that you can stop at any time. "More about this" says what is asked, where your answers are stored and what happens to a no. You can open it at every question.
- The question, your answer and the buttons now stand in one card, and the header counts the topics: "Topic 1 of 4".
- **Two buttons beside "Send answer".** "Does not apply" records a no for the requirements the question names. The next screen lists them, and you can take each one back on its own, also after a reload or when the interview is over. If your profile already shows one of them, Applire asks first. If you write a no in your own words, it can rule out more than the question asked for. The next screen names each no with the requirements it closes, and the following questions leave them out. The summary at the end counts only what your profile still holds. "Skip" records nothing: the requirement stays open and a later interview may ask again. Typing the word "skip" ends the interview, as before.
- "Does not apply" is missing where Applire cannot tell what the no would cover, for example when a question about several requirements names none of them, and on questions about a figure.
- The column with the match value and the list of topics is gone from this page. Both are on the gaps page, one click away in the top bar. "I'm done" is in the top bar now.
- API: `closed_answer` (`does_not_apply`, `skip`) and `question` on `POST /api/session/{id}/message`; `closed_answers`, `closed_answer_concepts` and `closed_answer_recorded` in the results; `POST /api/session/{id}/take-back-no`. MCP: `send_message(closed_answer=…)`.

### Connecting an agent (Sorbet; ADR-106 amended 2026-12-25; #893)
- **Settings → Tokens → Connect an agent shows only what works on your instance.** If remote access for agents is on, you get one command to paste into your terminal for Claude Code, or the address and header for another program. If it is off, Applire says so. A link shows how to connect an agent when Applire runs on your own computer. Before, the dialog always showed the Docker entry.
- **"Check connection" tells you whether your agent has used the new token.** Once it has, the token disappears from the screen. Until then only the button closes the dialog: a click beside it or Escape no longer loses a token that is shown only once.
- The address in the command comes from `APPLIRE_BASE_URL`. API: `GET /api/me/agent-door`.

### A new profile entry counts when it shows the experience (ADR-048 and ADR-062 amended 2026-12-25; #859)
- **A requirement no longer counts as met because its word appears in your profile.** This could still happen when you generated a CV or a cover letter or started the follow-up questions. Applire now has the model read what you added or changed since the comparison and decide whether it shows the experience.
- The model is asked only when there is something new to read, and once per text. That is one extra call of a few seconds. If it fails, your document is still written, and no requirement counts as met because of it.
- The match score is updated together with the requirements when the follow-up questions start. Before, it could lag behind.
- For a comparison made with an earlier version, additions made since then count after you check the gaps again. The gap view tells you when your profile has changed.
- **An interview answer is judged by its meaning** (ADR-089 and ADR-100 amended 2026-12-26). An answer such as "I only took the figures from SAP" no longer meets the requirement "SAP". An answer can now also meet a requirement of another topic, or lift one that was partly met. The score is stored after each answer, also when you leave the interview.
- If your answer only names a point, the interview may ask once what you did with it. If you already said how far your part went, that counts as an answer. The number of questions has the same limits as before.
- **Ratings from earlier versions that rested on a word alone are checked once** when you check the gaps again. If neither the new comparison nor a second look at the entry finds the experience, the requirement is rated lower and the score can drop. The gap view names these requirements and says why. A rating is lowered only when both agree. API and MCP: `regraded_requirements` on the gap analysis.

### One name, two languages (Sorbet; ADR-110; #889)
- **"The same thing in two languages" is a new answer** when two CVs name a degree, a job title, an employer or a certificate differently. Applire keeps both wordings, uses the German one in German documents and the English one in English documents, and does not ask again when you upload one of the CVs a second time. It is never offered for dates or figures.
- **When your second CV is in the other language, Applire keeps its names by itself.** It does so only when the entry is clearly the same one, by its dates and its employer, school or issuer, and the name is a plain translation. After the import it tells you which names it took from which CV, and you can swap or remove each one there or on the entry. What you remove is not added again. In every other case it asks, or lists the name as not added. A name you recorded yourself is never replaced, and undoing the import takes these names back too.
- **A higher title from the second CV is no longer taken over silently.** "Head Nurse" for "Stellvertretende Stationsleitung" used to be stored as another name of the position and could appear in the English CV. Now Applire asks which one is right, once: your answer also holds when you upload the same CV again. This covers imported CVs. A title you mention in an answer to a follow-up question can still be stored as another name without a question.
- **The title of your thesis is a name too.** Applire keeps the German and the English title and quotes the one that fits the document. With only one title recorded, the CV prints it as it is where the line clearly gives the title. A line that may say something else about your thesis stays as written, so there a title can still be translated.
- A title you rejected is not treated as part of your profile, also when Applire checks a document.
- A question about a name goes away for good when a later import answers it.
- You can swap the two wordings or undo the answer right after giving it.
- If you held a second role in the same job, it now reaches the CV and the letter even when the job's main title is recorded in two languages.
- If you change a name while a question about it is still open, no answer writes over your change. Applire asks again with the current name.
- If you answer "the same" for a third wording, it does not replace the other language's name. Applire saves it as a further name where the entry can hold one, and tells you what it saved.
- **Two degrees at the same school are now one question with four answers.** "Two different degrees" adds the second one with its dates. Before, that question could be answered without the second degree being added.
- You can enter the English name of a certificate in your profile. When you change a name, the wording recorded for the old name goes with it, so no document prints it any more. The certificate editor tells you before you save and lets you keep it with one click. API and MCP: `keep_names` on the entry.
- **A certificate or degree you change in a CV and also save to your profile is saved whole.** If you type another certificate over one, with its issuer and date, the profile holds the new one. Before, an entry with two names kept its old name beside the new issuer and date. Details of the old entry that are not in your text go too, such as its grade, thesis, bullet points or credential ID, and the editor names them. If you change only the name, the name in the CV's language is corrected and the other one stays. Typing the old text again brings everything back, as long as the entry was not changed elsewhere in the meantime. If it was, only what you type is saved, and the editor names the fields that stay as they are in your profile.
- The editor tells you when something was saved in the CV only, for example because the entry is no longer in your profile. API: `profile_save`, `profile_removed` and `profile_kept` in the reply to `PATCH /api/cv/{id}/sections/{section_id}`.
- API and MCP: the `choices` of such a question list the same answers as its `outcomes`, in the same order. Before, only two of up to four answers were listed. A client that picked an answer by its position in `choices` must send `outcome` now.
- API and MCP: `same_two_languages` as an answer to a dispute, `send_message(outcome=…)`, the new tool `swap_name_languages`, `POST /api/profile/names/swap` and `/names/remove`, `second_names` in the reply to an import, and `names_by_language` on profile entries.

### Your CV shows the certificates that count for the job (Sorbet; ADR-112; #894)
- **Applire chooses which of your certificates go into a CV.** What the job posting asks for stays, also under another name ("Staplerschein" for "forklift licence"), and so does what you pinned. With three certificates or fewer, all of them stay. If the choice can't be made, none is left out.
- **The review tab lists what is in, why, and what was left out.** "Add" puts a certificate into this CV and pins it for this application, so later versions keep it. You can take that back.
- **Applire never translates a certificate's name.** An English CV uses the English name from your profile. If it is missing, the list says so and you can enter it there.
- **The list says when a certificate has expired by the date in your profile.** It stays in: whether it still counts is your decision. The list also says when one is no longer in your profile, and gives no reason for a name you typed yourself in the editor.
- Shortening a CV no longer removes a certificate the job posting asks for or you pinned.
- A pinned certificate stays pinned when you rename it.
- CVs you already have stay as they are.
- API: `GET /api/cv/{id}/certificates`, `POST /api/cv/{id}/certificates/{certificate_id}`, `PUT /api/cv/{id}/certificates/{certificate_id}/name`. MCP: `certificates` in `get_cv_status`, `change_cv_certificate`. Migration 0100.

### Bullets for your education (Sorbet; ADR-111; #895)
- **Education entries can have bullets**, for example a thesis, a focus or a semester abroad. You add them in the profile; imports, interview answers and agents add them too. The CV uses up to three per degree when they help for the job, and checks them against your profile like the bullets of a position.
- **A thesis in a foreign language leads to a question about your level.** Applire records only the level you choose.
- When a CV is too long, bullets under a degree are cut before a degree is.
- **Applire says when it could not store part of an import or answer.** Up to 0.47.4, a value that did not fit its field, or met a field that already said something else, could disappear while the import read as complete. It now stands in the list of what was not added. A single line sent for a list, such as achievements, courses or these bullets, is added to the list. In MCP and API, `not_applied` gains the reason `field_populated`, and `submit_testimony` gains `not_written`.

### An answer to "Is it the same one?" is no longer lost (Sorbet; ADR-063 amended 2026-12-25)
- **Up to 0.47.4, a degree, certificate or publication could be lost at this question.** When an import, an interview answer or an agent brought an entry that looked like one you already had, Applire asked whether it was the same. For degrees, certificates and publications both answers, "Same" and "Different, keep both", closed the question without storing anything, and nothing told you. Positions, projects and volunteering were stored in the follow-up questions, but not when the answer came through the API route `POST /api/profile/confirmations/resolve`; skill questions had the same gap on that route.
- **Now every answer is stored, or the question stays open and says so.** "Different" adds the entry. "Same" completes the stored entry, and where the two disagree, Applire asks which is right.
- The same holds when you merge two entries in your profile: the preview names each field where they differ, for example the thesis or the grade, and Applire asks about it after the merge. Before, the second value disappeared.
- If the question lists several entries, there is one "Same" button per entry. Before, a single "Same" put a position into the first one listed.
- **Your answer is read from the button you choose.** On questions stored without fixed answer keys, Applire used to search your own words: "not the same" contains "same" and merged the two entries, and a reply it did not recognise added a new one. Now it asks again.
- **What was lost earlier does not come back by itself.** Upload the document again: Applire asks again and stores your answer.
- API and MCP: `option_keys` can hold `merge:<entry id>`; `409 answer_not_saved` when nothing was written.

### No empty bullet in a CV (Sorbet)
- The model sometimes returned a bullet without text, and the CV showed a gap. Applire drops it now, also in CVs you already have.

### The budget under a job is labelled (Sorbet)
- The line under a position in the CV reads "Budget ca. 6 Mio. €". Before, it showed only the figure. CVs you already have show it the next time they are rendered.

### Upgrade notes
- No new, removed or changed variable. Three database migrations (`0097`, `0099`, `0100`) add columns and run by themselves when the backend starts. Back up your database first, as before every update.
- **A match score can drop once.** Ratings from earlier versions that rested on a word alone are checked the next time you check the gaps of an application. The gaps page names the requirements.
- API and MCP: `choices` of an open question list the same answers as `outcomes`, in the same order. A client that picked an answer by its position in `choices` must send `outcome` now.
- MCP: four new tools (`get_import_status`, `settle_import_file`, `swap_name_languages`, `change_cv_certificate`). Agents that cache the guide should read it again.

## [0.47.4-beta] – 2026-12-24 (Sorbet, interim release)

### A change you save during an import is no longer lost (Sorbet; ADR-063 amended 2026-12-23)
- **While your CVs are being added to your profile, other changes to it wait.** Up to 0.47.3, anything saved in those minutes (a phone number, a notice period, a photo) could be overwritten when the import finished, and nothing told you. Applire now refuses the change, says why, and the profile page shows that an import is running.
- A cover letter you create during an import is written as usual. If its notice period was meant to go to your profile too, Applire tells you that it was not saved there. API and MCP: `availability_not_saved`.
- Two imports for one person run one after the other. A change that was already on its way when the import began is kept: the import reads the profile again. A profile you delete during an import stays deleted, also when the import has only just started reading your file.
- API: a refused change answers `409` with `error_code: import_in_progress`; agents get `invalid_input` with the reason.
- An agent connected over stdio runs as its own process and does not see the running import. Its change is saved, and the import takes it in: it reads the profile again before it stores the result.

### More than one fact in an answer, and clearer questions (Sorbet; ADR-099 amended 2026-12-23)
- **More facts in one answer are offered to you.** If you answer a contradiction in your profile in your own words and mention something else (another job, an exam date), Applire shows those statements word for word and asks whether to add them. Nothing is saved before you say yes. API: `interpreted.other_facts`, `POST /api/session/{id}/other-facts`; MCP: `answer_other_facts`.
- **Every question about one position names that position.** Role, company and period stand above the question, and the receipt says where your answer was saved. Before, the number from a team-size question could be saved to the wrong position. API and MCP: `position`, `current_position`, `saved_to`.

### The match score no longer counts a shared word as experience (Sorbet; ADR-062 amended 2026-12-23; #859)
- **A matching word is no longer passed on as proof of experience.** The pre-check used to do that, for example with a tool's name for its whole discipline, or with a system you only exported data from. It now passes on durations only, and the model judges. Scores of profiles that list skills without describing their use can drop a little.
- Known limit: when a document is generated or the follow-up questions start, a requirement can still be lifted by a word found in the profile.

### The CV's summary keeps results with the right company (Sorbet; ADR-101 amended 2026-12-23)
- **A figure in the summary names the employer it was reached at.** With two companies in one profile, the summary could open with one and go on with the other's installations or partnerships, so they read as results of the first. The bullets under each position were not affected.
- **Review notes stay out of the bullets.** When the final review noted that a percentage does not say what it measures, that note could end up in the CV.
- Known limit: if your own agent writes the CV, Applire's check does not yet report these two cases. The agent guide now asks agents to avoid them.

### Clearer names and fewer clicks
- **"Interview" is now "follow-up questions"** („Rückfragen“) in the application flow, and "My profile" is "Applicant profile" („Bewerberprofil“). Your login and settings are under "My account".
- **You set the notice period with one click** on the dashboard, in the profile and in the cover letter form. The dashboard card saves it directly.
- You can add several CVs at once on the start page, and the page says so.
- The invitation page links your operator's privacy notice, when one is set.
- The review tab, the panel header and the box above the download show the same number of open points. The panel header is no longer cut off, sections carry the heading the document prints, and more notes appear in the language of the interface.

### Fixed
- The start page asks for the AI log consent like every other page.
- The browser tab shows Applire's icon.
- The greeting and the initials skip academic titles ("Dr.", "Prof.").

### Security
- `pypdf` 7.2.0: a crafted PDF could make the backend use a large amount of memory while reading it.

### Upgrade notes
- None: no new, removed or changed variable, no migration.
- MCP: one new tool (`answer_other_facts`) and additive response fields. Agents that cache the guide should read it again.

## [0.47.3-beta] – 2026-12-20 (Sorbet, interim release)

### No page loads anything from another server (Sorbet; ADR-108; Bug #877)
- **Fonts and icons come from your instance.** Up to 0.47.2 every page, the sign-in page included, loaded Inter, Manrope and the Material Symbols icons from Google. Each visitor's browser sent its address to Google before sign-in and without consent, which a German court has ruled a GDPR breach (LG München I, 3 O 17493/20). The three fonts now ship in the frontend image from pinned npm packages (`@fontsource-variable/inter`, `@fontsource-variable/manrope`, `material-symbols`). Their licences are served at `/licenses/fonts.txt`.
- **The bundled nginx tells the browser to refuse fonts and stylesheets from other hosts.** Its `Content-Security-Policy` now reads `frame-ancestors 'self'; font-src 'self'; style-src 'self' 'unsafe-inline'`. Behind your own reverse proxy, let the header pass or set the same one there.
- The icon font is about 4 MB, loaded once from your instance and then cached.

### Fixed
- A backend unit test about the tenure ceiling compared against the calendar year and failed every December with no code change. It now compares against the derived ceiling.

### Upgrade notes
- None: no new, removed or re-meant variable, no migration. Pull the new images; `applire-nginx` carries the new header. If you mount your own nginx config, add the `font-src 'self'; style-src 'self' 'unsafe-inline'` directives to its `Content-Security-Policy` line.
- If others can reach your instance and your privacy notice named Google Fonts, you can drop that recipient after this update.

## [0.47.2-beta] – 2026-12-11 (Sorbet, interim release)

### Links to your imprint and privacy notice on every page (Sorbet; ADR-097 amended 2026-12-11)
- **Two new optional settings, `LEGAL_IMPRINT_URL` and `LEGAL_PRIVACY_URL`.** Set them to the pages where you publish your imprint and privacy notice, and a footer links them („Impressum · Datenschutz" / "Imprint · Privacy notice") below the sign-in card, on every other signed-out page and at the bottom of the app. Both open in a new tab. Applire hosts no legal text itself.
- **Only an absolute `https://` address is shown.** Any other value (a relative path, `http://`, `javascript:` …) counts as unset: no link appears, and the backend names the setting, not its value, once in the startup log.
- **The photo consent links your privacy notice.** Its link used to point at `/privacy`, a page Applire never had. It now opens `LEGAL_PRIVACY_URL`, and it is not shown when that is unset.
- `GET /api/auth/state` gains `legal_imprint_url` and `legal_privacy_url` (`null` when unset). Additive.

### Open points at every door (Sorbet; ADR-107 amended 2026-12-09; #874)
- **The dossier's „PDF öffnen" and the application page's letter button go through the same note as the document page.** While points are open, every click names them first and offers „Punkte ansehen" or „Trotzdem herunterladen".
- **Creating an agent token warns first.** An agent can pass on a CV or letter that still has open points; Applire tells the agent to show them but cannot check that it does. „Erstellen" stays disabled until „Verstanden" is ticked. API tokens get no warning.

### One source of document rules (Sorbet; ADR-104; #873)
- **Every call that writes, reviews, corrects or checks a cover letter or CV now reads its rules from one registry**, worded for its own role. Each generation uses one rule set; the wording of every rule is pinned by tests. No change in what the rules say.
- **The cover letter's length is two settings.** `LETTER_BODY_MIN_WORDS` and `LETTER_BODY_MAX_WORDS` (50–1000 words; empty = the region norm, 200–300 for DACH). An admin can change them in the settings panel.

### Upgrade notes
- New, optional: `LEGAL_IMPRINT_URL`, `LEGAL_PRIVACY_URL` (empty in code = no footer; absolute `https://` only). Anyone who runs an instance that others can reach should set both.
- New, optional: `LETTER_BODY_MIN_WORDS`, `LETTER_BODY_MAX_WORDS` (empty in code = the region norm). Their registry label said 0.47.0 on `main`; it is corrected to 0.47.2, the release that ships them, so the version-jump notice names them after this update.
- No migration. No removed or re-meant variable.

## [0.47.1-beta] – 2026-12-07 (Sorbet, interim release)

### A download is never refused; you are told what is open (Sorbet; ADR-107; founder rulings DL-1, DL-3; #871)
- **Every download works, always.** A CV or cover letter with open points (statements your profile does not back, or a version whose re-check is still running) is no longer held. PDF, Word and the preview answer at every door: the web, the agent tools, signed links, `GET …/html`, the documents list. Before, they answered 409 until you decided the points.
- **The web tells you before the file leaves.** Above the download buttons (desktop and phone), a note names each open point: „5 Punkte sind noch offen – Du kannst trotzdem herunterladen" with a link to the review card („Punkte ansehen ↑"). While points are open or a re-check runs, the note before the download appears at **every** click, also after „Nicht mehr anzeigen". It lists the points and offers „Punkte ansehen" or „Trotzdem herunterladen". With nothing open the note behaves as before.
- **The review headline counts what is yours to decide:** „N Punkte zum Entscheiden" · „M weitere Punkte zum Ansehen", followed by „Herunterladen kannst Du jederzeit."
- **Other places that open a file say so.** The application page and the application's documents show the number of open points next to the file and link to the document page.
- **The agent tells you.** Every agent answer that carries a document's links also carries `open_points` with the points' texts, `audit_pending`, and `tell_person_before_sending`. That field is true while points are undecided or a re-check runs. The guide tells the agent to put the points to you before it sends the file anywhere. Applire cannot enforce that; your agent has to relay it.
- **Fixed (#871): a letter whose final check found points the review had passed could not be released on the web.** The review card with „Passt so – so lassen" now shows for it. A minor finding without a tag is advice, not a point to decide.

### Upgrade notes
- **Behaviour change for self-hosters and agent integrations:** `GET /api/cv/{id}/pdf|docx` and `GET /api/cover-letter/{id}/pdf|docx` no longer answer `409` for open points; they answer `200`. A script that relied on the 409 as a stop now gets the file. Read `open_points` on the status answer (`GET /api/cv/{id}/status`, `GET /api/cover-letter/{id}/status`, `GET /api/documents`), or the agent envelope, instead.
- `PATCH /api/cv/{id}/sections/{section}` always returns `html` again; `html_withheld` stays in the schema and is null.
- Settings and `.env`: none. No new, removed or re-meant variable; no migration.

## [0.47.0-beta] – 2026-12-03 (Sorbet, interim release)

### Remote agent door at /mcp (Sorbet; ADR-106; #864)
- **A second door to the agent tools: Streamable HTTP at `/mcp`.** The same tools and the same wrapper as stdio, so a tool behaves the same at both doors. It is meant for MCP clients that connect over the network: a Claude Desktop or claude.ai custom connector, or `claude mcp add --transport http`.
- **Your agent token is the key.** The client sends it as `Authorization: Bearer apl_…`. No header, a token in the address, a cookie alone, a malformed, revoked, *api* or monitoring token, or a disabled owner is answered with 401 and `WWW-Authenticate: Bearer`. The REST API still refuses agent tokens.
- **Off by default, and a wrong setting costs the door, not the instance.** `MCP_HTTP_ENABLED=true` switches it on; it is then served only when `APPLIRE_BASE_URL` is set, is not the default and is `https` (`http` for `localhost` only). Otherwise Applire starts without the door and logs one ERROR naming the reason. `MCP_HTTP_MAX_INFLIGHT` (default 3) bounds concurrent calls per person.
- **Guarded before the protocol library sees a request.** Host must be your `APPLIRE_BASE_URL` host or loopback, a foreign browser origin gets 403, every request stands alone (no session to strand on restart), and `/mcp/` and below answer 404. The shipped nginx sends only the exact path `/mcp` to the backend, at most five requests per second per client address.
- **Administration → Operator shows the door** as on, off or refused, with the reason in words (`GET /api/ops/health` gains an additive `mcp_http` key).
- **The guide says what leaves your instance.** An AI client you connect sends what its agent reads to that client's vendor, and a connector stores your token there. Settings → Tokens advises one token per client and revoking it when you stop using the client. SELF-HOSTING §16 has the setup, including the public path a tailnet-only instance needs for connectors.

### The truthfulness check reads each statement against your whole profile (Sorbet; ADR-103; #863; founder rulings GB-24, GB-27, GB-31)
- **One small model call per statement decides.** After the fixed checks, every statement of a CV or cover letter is read against your whole profile, including what you said when you stated a limit. The comparisons that decided by matching words (skills and posting terms, the place of a figure, language levels, credentials, and which role a fact belongs to) no longer hold or remove anything on their own; what they found is given to that call as a fact.
- **Asked five times before it holds.** When the first answer is not "backed", the statement is asked four more times. It is held only when at least three of the five answers say your profile does not back it. When the check gets no usable answer, the document is held as "not re-checked", never delivered as checked.
- **What still holds whatever the call says:** a figure no entry of your profile states, a figure on work you said has no figure, a posting term you said you do not have (except in a sentence where you state that limit yourself), and dates, titles, employers and identifiers that differ from your profile.
- **The card says why.** A held statement shows „Dein Profil belegt diese Aussage so nicht." / "Your profile does not back this statement as written." followed by the check's reason as plain text. A statement the check cannot judge shows „Aus Deinem Profil lässt sich das nicht sicher beurteilen." / "Your profile is not enough to judge this reliably." and does not hold the download.
- **The reason on the card is in the document's language.** When the check's reason comes back in another language than the CV or letter, one small call rewrites it; the verdict is never changed by it, and when the rewrite fails the original reason is shown.
- **A side check that got no answer no longer blocks a sentence the check itself decided.** When a supporting comparison (where a sentence belongs; a cross-language match) returns nothing for a sentence and the check then decides that sentence, the document is not held as "not re-checked" for it. A check that fails altogether still holds.
- **"I have no figure for this" does not hold a figure your own answer gave.** When the note was recorded from an answer that also states the figure for another line of the same work, that figure is no longer treated as written on work without a figure.
- **A summary sentence you wrote yourself is not sent to the check.** A sentence in the CV summary that repeats a sentence of your own profile summary exactly (only capital letters, spacing, the style of quotation marks and dashes, and a final full stop may differ; every figure and sign must match) is accepted without a model call and can no longer be held. It still goes to the check when it names something you said you do not have, or when another check flagged it. In a 20-application test run, two correct CVs were held on exactly such a sentence ("8 years of experience", „zehn Jahren Erfahrung"), because the model redid the arithmetic from the job dates and got it wrong.
- **A count your profile records is not "a figure on work with no figure".** A CV bullet that repeats how many projects, machines or people your profile records for work you said has no result figure is no longer held for it. One line of the CV check's instructions was narrowed and measured: the two affected statements went from 3 and 2 of 10 "not backed" answers to 1 and 0, and every known false statement of the test set was still caught as often as before, within one answer of ten.
- **A sentence in which you state your own limit is not held.** A cover letter that says "I have not yet created reference designs for integration platforms, but …" was held twice in a re-test: as naming something you said you do not have, and as a limit you never stated. The word "yet" had cut "not" off from the term, and the two parts of what you denied were not read as one thing when "for" joined them. Both are fixed; a denied term written as your own experience is still held, also across languages. Over 124 stored test documents this changes exactly that one letter.
- **After you edit and save, the review waits for the new check.** The review panel says the change is still being checked and keeps the download buttons off until the new check has landed, then shows its result without a reload, for the CV and the cover letter. Before, it re-read the review once after 2.5 seconds; the check now takes longer than that, so the panel could say the document was ready while the download was already held. If you save again while the previous change is still being checked, the panel keeps waiting for the newest check.
- **A sentence about the employer is not checked against your profile** (founder ruling of 2026-12-01). The job analysis now records a few short facts the posting states about the employer (what it does, the unit, the setting, the place, the size). In a cover letter, your part of a sentence is checked against your profile and the employer's part against those facts. An employer statement the posting does not support is marked „Nicht prüfbar" for you to look at and never holds the download.
- **A skills entry the check does not back holds the CV, also when the keyword report lists the term as one you can claim.** The keyword report does not read the limits you stated; the check does.
- **A skills entry you confirmed is accepted as it is.** A CV skills entry that equals a skill you confirmed in your profile is backed without a model call, unless you limited that skill yourself.
- **Skills entries are no longer silently removed** when no word of your profile matches them. They are read like every other statement, and an entry the check does not back is shown to you to decide.
- **Every language level printed on a CV is read.** A level written differently from your profile's goes to the check like any other statement.

### A missing posting term is a hint, never a reason to reject (Sorbet; ADR-048 amended; founder ruling GB-26)
- The writer gets the posting terms your profile backs once, before the first draft. Review rounds no longer demand a missing term, and a final-review point that only says a term is missing never holds the download.
- What is still missing appears as one optional note on the review card, also when nothing else is open: „Optional: Diese Begriffe aus der Stellenanzeige belegt Dein Profil, der Lebenslauf verwendet sie aber nicht wörtlich: …"
- The CV's page-budget finding again lists which bullets to merge or drop; on real profiles that ranking had failed silently.
- The CV review no longer asks to change the capitalisation of a skill to the profile's spelling.

### What you say stays whose it is (Sorbet; #860)
- **A result you give to your team, department or company stays theirs — far more often, not yet always.** When you say "the team cut …" or "the plant reached …", your profile keeps it that way instead of turning it into your own achievement. Measured: before the change the subject was lost in 24 of 100 answers; after it, in 0 of 20 answers of the regular test set and in 4 to 5 of 60 of a harder one. #860 stays open; check a stored result before you rely on it.
- **Your answer to "which employer was that?" reaches your profile.** It is used to file what you said and is kept for later answers. Known limit: when a later answer repeats something you already placed, the placement you named is not yet applied automatically.
- A skill is no longer recorded just because the topic of Applire's question named it.
- **A limit on your own part stays with the fact.** When you say that someone else is responsible or signs off, that you were the deputy, that you worked under someone's lead, or that your share was part of a larger result, Applire keeps that limit in the same line of your profile. In a re-test, „Seit 2023 erstelle ich die konsolidierten Quartalszahlen mit. Verantwortlich zeichnet unsere Leiterin Rechnungswesen" had been stored as "Erstellung der konsolidierten Quartalszahlen", and the CV then claimed the work as yours alone. Replayed on the stored calls: the limit was lost in 14 of 30 runs before and in 0 of 20 after; eight other wordings in German and English keep it in at least 9 of 10 runs each.
- **What you say in German is stored in German.** An answer could be saved in the other language, and in a re-test the final review then misread the translated line. A stored line now follows the language of your answer, or of the document on an import; a term you use as it is, such as "Lean", stays as you said it. Replayed on the stored call where it happened: 0 of 20 runs.

### A "no" to something your profile holds is asked once (Sorbet; founder ruling GB-22)
- When an answer says you never worked with something your profile lists, Applire asks before anything is written: „Bist Du sicher? Dein Profil nennt X: „…“. Hast Du mit X gearbeitet?" with the buttons „Stimmt, nie mit X gearbeitet" and „Doch, ich habe mit X gearbeitet". Only the first changes your profile: the skill is marked as never used and can be restored, X leaves the technology lists that name it, and job requirements stop counting it. The second changes nothing.
- A stored "no" that your profile already contradicts gets the same question on the card of your stored "no" answers; there „Doch" withdraws the no.

### Imports (Sorbet)
- **A second document's different summary is asked.** When a CV, LinkedIn or XING import has a profile summary that differs from the one you hold, the profile review asks: keep the current one or take the new one. An empty language is filled (#861).
- **An import no longer fails as an unreadable file because the model wrote its answer twice.** A reply that holds the same answer twice is read once, at every step (this also stopped an interview answer from being reported as not saved). When an import gets a reply Applire cannot read at all, it asks once more before telling you the file could not be read.
- **A second document that says something else about a filled field asks you.** When a CV, LinkedIn or XING import gives a different language level, certificate issuer or date, degree field, dates or grade, or publication details than your profile holds, your profile keeps its value and the profile review asks which one is right. The same fact in another form (a more precise date, "Muttersprache" for "Native", "1.7" for "1,7") is not asked. The question names the entry it is about.
- **A failed import says it was tried twice.** An import whose merge timed out is retried once automatically. If the second try fails too, the message says so and nothing is changed.
- When the model's reply holds a second, corrected answer, the profile merge keeps the corrected one instead of failing or keeping the first.
- An unreadable model reply during an interview turn answers "your answer was not saved" instead of an unnamed conflict error.

### Open points: the headline says what holds (Sorbet)
- **A final-review point that only asks to show a result your profile records no longer holds the download;** it is shown as a suggestion. A point that asks to show something your profile does not record still holds.
- **A final-review point about words that are not in the document is checked before the review loop stops,** also when the rewrite returned the draft unchanged. Such a point is sent back to the review once and, when its words are still not found, shown without holding.
- **After a cover letter is shortened to fit its page, its last review is treated like every final review.** A statement your profile does not back holds the download, a style point is shown as a suggestion, and a rejection without a reason is one point for you to decide. Nothing is rewritten after that review.
- The review card's headline now separates what holds the download from what is only to look at: „Download wartet auf 2 Punkte" · „1 weiterer Punkt zum Ansehen", or „Download bereit" · „1 Punkt zum Ansehen". The number of points is the same as before.

### Security (Sorbet)
- The browser that reads a job posting reaches the network only through Applire's safe fetcher; a posting page gets at most 60 seconds, and at most two such browsers run at once.
- Every outbound fetch reads at most 10 MB (counted after unpacking) and ends after 60 seconds.
- An upload is bounded in what it may expand to: a Word CV at 50 MB unpacked, each LinkedIn file that is read at 5 MB and 5,000 rows, a scanned PDF at 20 pages for text recognition. A larger file gets the existing "could not read this document" answer.
- The bundled nginx adds `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN` and `Content-Security-Policy: frame-ancestors 'self'` to every answer and no longer names its version.
- A password typed again to change the password or to delete the account is slowed down after five wrong tries, like a sign-in.
- Disabling an account also ends its open invitation and reset links.
- **A password reset ends the account's API and agent tokens** (by link or by the operator's command); create a new token afterwards. Changing your own password keeps them.
- Every text field of the job analysis that comes from the posting is marked as posting content at the agent door; three fields were not (the occupation label, and the company and role of a detected duplicate posting).
- Development dependencies: typescript-eslint 8.74.0 (with minimatch 11.0.9) and zod 4.6.7 in the frontend lock.

### Administration and self-hosting (Sorbet)
- **The truthfulness check makes more model calls.** In our test set it made about 20 small calls per document (at most 120 per check, 8 at a time, 20 seconds each). Check what that costs on your model; the price of a call differs widely between models.
- **Upgrade note:** two database migrations run on start (0095, 0096). Applications analysed before this version have no employer facts; their cover letters are checked with the rule alone.
- The admin overview shows a set-aside usage record that was stored after you marked the earlier ones as read.

### Agent integration (Sorbet)
- Every tool that returns `open_points` lists the points with their text (`findings[{key, text, plain, point}]`, `advice[]`).
- New tool `take_out_point(cv_id | cover_letter_id, text)`: takes a statement out of a held CV or cover letter the way the review card's "Remove" does, on the person's yes.
- A statement the check holds arrives with `detail_key: statementNotBacked` and the check's reason, marked as generated-document content; treat it as data.
- An import says which disputes it left open and how to answer them: `import_cv` returns `merge_conflicts_waiting` (one `{kind: "summary" | "other", section}` per dispute, no values) and `merge_conflicts_next_step` (a fixed sentence naming the profile review, `run_interview` without a job; `null` when nothing waits). The count `merge_conflicts` stays. Before, a second document's differing profile summary waited with no hand-off to the agent (#861).
- `get_cv_ats_report` and `get_cover_letter_ats_report` carry `audit_pending` (always present): `true` while the re-check of a saved edit is still running. The report then still describes the text before the edit and the downloads answer 409 `audit_pending`; read it again until the field is `false` before telling the person the document is ready.
- The "no" question arrives as a typed choice with the `option_keys` `confirm_no` / `worked_with`. Put it to the person and relay their choice.
- `import_cv` says when an import was tried twice.
- The job analysis carries `job_context` (the employer facts), marked as posting content.

### What you said is what is stored, and a figure stays with the work it belongs to (Sorbet; #853 to #856)
- **The interview records "no experience" only when you said so** (#853; founder rulings I-4, I-5). An answer that talks about something else than the question no longer stores a "no" for the asked topic, also when it says "nicht" or "never" about something else ("nicht nur lokal, sondern auch in der Cloud"). A plain "Nein." or "Damit habe ich nie gearbeitet." is still your no. If you said no in other words, for example in another language than the topic is stored in, the interview comes back to that question once, later in the same conversation; a plain "Nein." then saves it. Naming a topic is not denying it: "Not the whole platform, the Django monolith remains" no longer stores "no Django" (a test run had stored it, taken Django out of the CV and written "Django is new to me" into the letter). A "no" is kept only when the lack is stated in the same part of the sentence as the topic; "not only Kafka but also …" or „Django haben wir nicht nur im Backend eingesetzt" is no "no". Taking a skill back in a sentence ("scratch that, I have never worked with Kubernetes") still marks it right away.
- **"I can't give an example" is not "I never worked with it"** (#853; founder rulings I-1, I-6). Applire asks once, naming the topic: „Zu Make-or-buy-Entscheidungen: Hast du damit gearbeitet, auch ohne konkretes Beispiel?" / "About …: have you worked with it, even without a specific example?" A yes without an example ("Ja, aber ohne Beispiel.") is saved as that skill; a no is saved as your no. The question is also asked when the same answer raised another question first (it follows right after), and on a topic's last turn; it does not count against the number of questions per topic.
- **A "no" your own profile contradicts is not acted on** (ADR-100, ADR-046 amended; founder ruling T-7). When your profile records that you lack something it also lists as your skill or as a technology of one of your positions, CV, cover letter and gap analysis no longer treat it as missing. A letter sentence that still says you lack it holds the download: „Das Anschreiben sagt, Dir fehle „Django" – Dein Profil führt „Django" aber als Deine Erfahrung. Ändere den Satz oder berichtige Dein Profil." A line of work alone does not overrule your "no": a bullet can describe a colleague's work.
- **A correction is not offered back in your spoken words** (#854). "Kleine Korrektur: es sind zwei Werkstudierende …" is rewritten once as a profile bullet and checked against your sentence. When that fails, no conflict is shown and the bullet you had stays. A detail you add is no longer asked as a conflict.
- **A true figure is not removed for its notation** (#855). The truthfulness check reads "1,8 s" like "1.8s", ignores thin and no-break spaces, and reads "40'000" and "40 000 Kunden" as one number (a plain space joins digit groups before a word, a unit or the end of the sentence, so a phone number stays apart). A time range that states its unit once, "von 45 auf 8 Min", reads as 45 and 8 minutes. A German CV keeps the figure the letter states. The letter's figure check now also checks a thousands figure such as "Budget 40.000 Euro"; it had been taken for a version label like "Industrie 4.0".
- **A figure stays with the work that produced it** (#856; ADR-101; founder rulings M-1, M-6, M-8, M-13). In 17 of 44 delivered test documents a result figure stood next to work it did not come from, and every one of them passed the check, because the figure itself was in the profile. The check now asks which work your profile records the figure with. If a CV or letter writes it with other work, the document is held and the card asks „Hat genau diese Tätigkeit das Ergebnis gebracht?" with three answers: „Ja, passt so", „Nein, Zahl herausnehmen" and „Entfernen" (removes the line). „Nein, Zahl herausnehmen" first shows you the line as it would read („So würde die Zeile lauten:") and changes nothing until you choose „Übernehmen". The proposed line is checked by code (only words were taken out) and read by a second model call before you see it; if the figure cannot be taken out cleanly, the card says so and offers „Entfernen".
- **A figure keeps what it measures** (#856; founder rulings M-12, M-12b). A result that keeps its figure but changes what it measures or its direction ("cut the error rate by 30 %" when your 30 % is turnaround time; "lengthened" for "reduced") was graded as backed. For a percent or a from–to pair the check now also reads what the figure measures, and such a line is held with the question „Misst die Zahl genau dieses Ergebnis?". When two statements of your profile hold the same value, a line can no longer give one statement's work the other statement's result. A number inside a name ("Industrie 4.0", "ISO 45001") is not treated as a measurement. A period or a count beside a change ("from 61 % to 73 % within 18 months") counts with that change when your profile states them together, and a budget written beside another scope fact of the same role ("two production areas and a €6 million budget") counts as that role's scope. No extra model call.
- **A true result is not deleted to fix its placement, or to meet the bullet limit.** When a result stands right after other work in one CV bullet, the correction now moves it into a bullet of its own (it used to be asked for "its own sentence", which it already was, and the result was deleted in 4 of 5 replays on GPT-5.6 Luna). When a role has more bullets than the page allows, a bullet that states a result your profile holds is no longer offered first for cutting while a bullet without one remains.
- **"I have no figure for this"** (founder rulings M-5a to M-5e, M-11). Under every question about a gap there is a switch „Dazu habe ich keine Kennzahl" / "I have no figure for this". If you write it in your own words, Applire asks once whether to note it, and notes it only on your yes. The switch never marks a line of your profile by itself: when your answer wrote no new line, Applire asks which of your lines you mean. That also works when you answer in another language than the job posting is written in: Applire offers the lines your answer restates. A line that states a figure is never noted as "no figure" („Nicht notiert: Deine Antwort nennt selbst eine Zahl."). Your profile lists these notes under „Wofür du keine Kennzahl hast", each with „Zurücknehmen"; after that Applire may ask again. Applire writes such work without a result figure and does not ask for one again.
- **Work and what it brought stay one statement** (#856). A CV line "work; result" is read as one statement on upload, and an interview answer that gives a size, a volume or a result in the same sentence as the work ("… the order-event pipeline: about 1.2M events a day over 6 topics …") is saved as one statement. Across two sentences nothing is joined.
- **A CV is checked for where each statement belongs** (ADR-101). Employer, role title, languages and their levels, position dates and school or university are compared with your profile at the position each entry names, and each bullet is checked against the employer it is printed under. An employer, title, language, institution or date your profile does not record there, or a level above the stored one, is a truthfulness point: the CV is held until you decide. The card names the recorded value. Dates are compared as the document prints them: a past position without its end date would print "– heute / Present" and is held; the usual date forms are read ("02/2021", "Feb 2021", "Q1 2019"), and a date that cannot be read is held. "Muttersprache", "native speaker" and "bilingual" are one level; "verhandlungssicher" or "near-native" is not native. A professional designation your profile records as a qualification ("Registered Nurse", "Industriemeister Metall") is not read as a job title you claim. This includes CVs an agent writes through `render_document`.
- **A translated line is compared with what you said in your own language** (ADR-068 amended; founder ruling T-5). In an English CV from a German profile (or the other way round), a line with no word-for-word match is now put to the existing equivalence check together with the entries of its own position. On 14 such test documents the lines shown as "not verifiable" fell from 62 to 18, and no document had more than three. Numbers, qualifications and employers are still checked by code first. If the model cannot be reached for this check, the document is shown as not re-checked and held; before, its translated lines stayed "not verifiable" without a notice.
- **Fewer correct sentences are marked as unverified.** An abbreviation before a name ("St. Aldate's", "Dr.", "Mt.") no longer splits a sentence in two, which had left every later sentence of one test letter without its employer. A spelled-out number ("sixty", "fünfundzwanzig") is read as its number. A sentence that lists your certificates ("I hold …, … and …") is confirmed when every listed item matches a certification or education entry of your profile word for word; one item your profile does not record leaves the sentence unverified. A step you named for yourself in the interview ("a permanent span of 120 would be the next step for me") is recognised in a translated letter, and a sentence with two of your own figures is compared with both.

### Open points: what holds, and what a refused decision returns (Sorbet)
- A document whose final review rejected it without a reason is held as one open point, and the review is asked once for its reason first.
- A letter sentence that says you lack something you never told us holds the download until you decide, also when the review approved the letter. The check reads limits you stated inside another answer, and no longer reacts to a short word inside a longer word.
- Whether a review point holds no longer depends on how the finding is worded: what a check produced is told apart from what the reviewer wrote, and two spellings of one finding count once.
- When the final review asks to show something your profile does not record, the point holds.
- When "Passt so" / "Keep as is" is refused because the open points changed meanwhile, the card reads the current points again and shows them with a short note. You no longer have to reload the page.
- A stored check result that cannot be read holds the document as "not re-checked"; „Jetzt prüfen" or „Passt so" clears it. Every open-points card binds its „Passt so" to what the card showed.
- On a document your own agent wrote, a row that only says "Neu erstellen" is shown but no longer counted, so the card, the list and the download hint show the same number of open points.
- **A cover letter is no longer held just because its last revision was not read again** (founder ruling G-2). When the last correction came after the final review, one more review reads the letter as it will be sent; its verdict decides, and nothing is rewritten after it. The CV already worked this way. Measured with false statements written into the last revision: of 21 per model in letters, the review and the truthfulness check together let 1 through unnamed on GPT-5.6 Luna and 0 on Claude Sonnet 5.5.
- **A final-review point has to be about your document** (founder rulings GB-16, T-6). When the final review still has points that hold the download, Applire asks it which words of the document each point is about and looks them up. A point about words that are nowhere in the document is sent back once; if it comes back the same, it is shown as a note with the line „Bezieht sich auf Text, der so nicht in Deinem Dokument steht. Hält den Download nicht auf." and no longer holds the download. A point about text that is there keeps holding, also when the check cannot tell. A review note that only repeats an advisory check ("the summary names X, no bullet shows it") stays advice. Checks for "is this term in the document" now read German word endings and no longer miss a term the document states in other grammatical form.

### Documents (Sorbet)
- **A cover letter never prints "None" as its date line.** A letter corrected after its final review is composed like every other draft, and PDF and Word export fill a missing date line with the date the letter was made, place and date in the letter's language.
- **„Öffnen" in My Documents opens that document with its review card,** also a CV or letter an agent made (it used to land on the gap page, or had no button at all). For an application without a guided flow, opening the document starts that flow; nothing is generated by it.

### Administration and self-hosting (Sorbet)
- **A model call that reports an implausible token count is not counted** (founder rulings GB-1, H-3). It counts zero against the allowance, and administrators see a warning with the call for 30 days. „Gelesen" / "Mark as read" hides the warning for the admin who clicked; a later such call shows it again.
- **The backend container runs under an init process** (tini), so finished browser processes of the PDF renderer are cleaned up; after 30 renders the old image had left more than 150 of them behind. A PDF render and the renderer's stop now have time limits, and the clean-up of stale jobs no longer waits on a locked row. If you run the backend image with your own entrypoint, keep tini in front of it.
- **Upgrade note:** check results written by this version are not readable by 0.46.0-beta, which also has no download hold. Do not downgrade an instance that holds documents. A cover letter made before this version is checked for a stated lack your profile contradicts at its next re-check or edit, not on download.

### Agent integration (Sorbet)
- `send_message` takes an optional `no_figure` (true on a gap question only; otherwise `invalid_input`). Replies carry `no_figure_allowed` and, after the switch, `no_figure_recorded`. A typed "no figure" comes back as a `pending_confirmations` entry of family `no_figure` (`yes` / `no`, or `work:<i>` per work plus `all` and `none`). `get_profile` returns `metadata.unquantified_works`.
- `submit_testimony` and each `submit_claims` result carry `follow_up_questions` (`[{item, question}]`) when the person only said they had no example; `summary` counts them.
- `render_document` (CV): the result is held (`open_points`, no `html_url`, pdf/docx 409 `open_points_undecided`) when employer, title, language, level, dates or institution are not the recorded ones. The held row in `truthfulness_report` carries `detail_key` (`employerNotRecorded`, `employerNotNamed`, `titleNotHeldAtPosition`, `languageNotRecorded`, `levelNotRecorded`, `datesNotRecorded`, `institutionNotRecorded`) and `detail_params.recorded`. A title translated into another language than the profile is not compared; it comes back as an advice line (`oracle.titleNotCompared`, `blocks: false`) naming the recorded title.
- A held figure comes back as an open point with the key `oracle.figure_placement` (the work) or `oracle.figure_result` (what the figure measures); its `plain` text is the question above. Two new tools take the figure out in two steps: `propose_figure_out` returns `{offered, before, line, basis, next}` and writes nothing; `apply_figure_out` with that `basis` writes the line. A stale or foreign basis is refused with `invalid_input` and no state.
- A final-review point that is shown without holding arrives in `open_points.advice` with `blocks: false` and a `why` sentence; it is not counted.
- New truth key `letter.limit_held` on a held letter (a stated lack of an item the profile holds); its `plain` text is the card sentence in English.
- A held field line names the recorded value in its `plain` text ("“2016-01 – 2019-02” — the profile records “2016-01 – 2020-03” here."). The follow-up question in `follow_up_questions` and in `send_message` names its item. A refused denial's topic is asked once more by `send_message`; no response field changed for it.
- Documents rows carry `application_id`; the letter status carries `job_id` and `template` (additive).
- **Field removed:** the `decide_open_points` refusal for changed points no longer quotes the current `basis`. It names the status call to repeat (`get_cv_status` / `get_cover_letter_status`). The REST 409 `open_points_changed` loses `basis` and gains `reread`. An agent that took the basis from the refusal must read the status again.

### What the hiring manager sees on page one
- **A skill listed twice is listed once** (#835). When the translation step makes two entries identical ("Arbeitsvorbereitung" and "Work preparation" both become "Work preparation"), the CV keeps only the first. A product and its modules are written as one entry ("SAP (PP, MM)") instead of "SAP", "SAP PP" and "SAP MM". When near-duplicates remain, the review now names both entries. On the benchmark, "SAP" next to its modules fell from 4 of 4 to 1 of 4 runs.
- **An English CV gets English job titles** (#835, R-2). When your profile is German and the CV is English, the title you held may be translated ("Production Leader" for "Produktionsleiter"). Before, the CV check rejected the translation and the review changed every title back to German. Employer, school and degree names stay as you recorded them.
- **The scope you stated reaches your CV** (#835, ADR-070). If your profile states a scale the posting asks about (for example "led the whole site of about 90 people as deputy"), and the CV leaves that figure out of the role it belongs to, the review now flags it as a must-fix. Before, the cover letter said it and the CV did not (4 of 6 benchmark CVs). Replayed on the recorded case, the correction added it in 4 of 4 tries, each time as a deputy period.
- **A qualification appears once** (#835). A certificate whose name carries its issuer ("Industriemeister Metall (IHK)") is no longer printed a second time next to the same degree under Education.
- **No "2013 – 2013" and no stray boxes** (#835). A period that starts and ends in the same year shows one date. Invisible characters and placeholder boxes that a model can emit (such as U+FFFC) are removed before the CV or letter is rendered.

### The profile and the documents keep your own words for positions and starts
- **A stronger title than you gave is asked about, never written silently** (#831; founder ruling T-1). If saving an answer would make you a deputy or a head of a unit that your answer and that role never mention (you wrote "I am the operative number two for the consolidation"; it was saved as "operative deputy to the Head of Accounting"), that bullet is held back and you get one question: was it formally your position, or a role for this task only? "Yes" saves the title. Any other answer saves the bullet without it. A role within a task ("project lead for the migration", "responsible for the consolidation") is saved as before. Replayed on the recorded case: 7 of 10 → 0 of 10 on Claude Sonnet 5.5 with the new reconcile sentence, 0 of 10 → 0 of 5 on gpt-6-luna; over 560 recorded answers the question would have been asked once, on that case.
- **A start you stated beats a computed span** (SF-WRITE.113). If you wrote "seit 2021" for a skill, CV and cover letter now offer "seit 2021" for it, never "über 9 Jahre" counted from an older role. When your sentence names the skill and a start but does not tie them together closely, no duration is offered for that skill. On 349 recorded synthetic profiles, 42 of 1,769 tool durations change this way.
- **Your stated start also governs the stored skill span** (#832, #839). If you wrote "seit 2023" for LucaNet in a role that began in 2019, your profile now stores 3 years for LucaNet (counted from 2023, whole years), not 8 counted from the role. A start your sentence names but does not tie closely to the skill stores no years at all. Your own "zehn Jahre" still wins over both. The Health hub, the cover letter's duration offer and the truthfulness check now count the same way: a CV or letter claiming more years than have passed since your own start is marked as not backed ("Write 'since 2023', as you said it"), and where the start may belong to something else in the sentence, the claim is left open instead of being backed by the role's dates.
- **The team-size line says what kind of leadership it was, and only you can say which** (#832; founder rulings Q-2, Q1-1). The line under a role no longer reads "Führungsverantwortung für N Personen" for everyone. The interview asks you once per role, with fixed choices: "Disziplinarisch (Personalverantwortung)", "Fachliche Anleitung" or "Beides". Your CV then reads "Disziplinarische Führung von N Mitarbeitenden" or "Fachliche Anleitung von N Personen" (English: "Line management of N employees" / "Functional guidance of N people"). Until you answer, or if you answer in your own words, it reads "N Personen im Verantwortungsbereich". The kind is stored only from your answer. Nothing else can set it: not a CV import, not an edit, and not the model.
- **A job title from the posting is not written as yours** (#835). When the posting asks for a "Bereichsleiter" and your profile never names that title, the CV review no longer demands it as a keyword to cover. Such a title is listed under "do not claim". A title your profile holds, such as "Schichtleiter" from an earlier role, can still be used.
- **Your career summary stays in the summary** (#835). The last review round no longer pastes a sentence of your profile summary ("Produktions- und Betriebsleiter mit 14 Jahren Erfahrung …") into your current role as a bullet. Replayed on the recorded case with gpt-6-luna: 3 of 5 before, 0 of 5 after.
- **More titles are asked about before they are saved** (#831, 832:217). Shift lead, group lead, senior physician, chief physician, managing director and Prokurist, "Team Leiter", "Abt.-Leiter", "Head of Dept." and acting forms ("kommissarischer Leiter", "interim head", "i.V. der Leiterin") now get the same one question as deputy and unit-head titles. A title named after "mit", "an", "unter" or "reported to" is someone else's and is not asked about.
- **A team size the posting states reaches the gap analysis again** (Hazelnut build 8, B8-12; founder ruling T-2). When the posting analysis wrote a stated figure such as "ca. 120 Mitarbeitende" as the text "120" instead of a number, the figure was thrown away, and the gap analysis never compared it with your own team size. A plain number written as text ("120", "6.000.000") is now read as that number; anything vaguer ("~120", "über 100") is still left out.

### The interview asks about the figure the posting names, and the letter keeps your own words
- **A stated team size or budget in the posting is put to you once, by name** (#836; founder rulings B8-12, Q2-1). When the posting asks for "ca. 120 Mitarbeitende" and your profile says 38, the interview asks one fixed question that names both figures and your role, with no suggested answers. Before, the figure was folded into a general question and never named.
- **The letter names a scope gap only in your own words** (#833; founder ruling Q2-2). If you said that the larger span "would be my next step", the letter may say so, next to your real figures. If you did not say it, the letter states only your real figures. A statement about something else is never read as that step, and the truthfulness check accepts the posting's figure only in a sentence that repeats what you said.
- **At most two gaps are named, your stated limits first** (#833).
- **Answer ideas never say "no" for you** (WP-Q6; founder ruling Q6-1). The "honest" answer idea used to insert a whole sentence such as "Mit OEE habe ich bisher nicht gearbeitet, aber …", and in a replay of 136 interview questions 62 of 91 such sentences were untrue for the person. That idea now keeps its question, and a click inserts only "Zu OEE:" / "On OEE:". You write yes or no in your own words.
- **Your answer to the team-size or budget question counts even when nothing else was recorded from it** (WP-Q6, ADR-075). Your answer to the fixed scope question is now kept against that requirement. If you said the posting's size "would be my next step", the letter can name that step in your own sentence, and the truthfulness check accepts it. Before, this depended on the model also recording your answer as a "no", which it missed in one of three real runs. An answer that says the size is already met, or does not talk about it, is never used as a step.

### The first application works, and no answer idea says more than you did
- **An answer idea that joins your role to the asked topic is now a question with a sentence start, never a finished claim** (Sorbet quality-1, founder question Q4-1; ADR-064 amended). Before, one click on such an idea could send a sentence the record did not back. On 136 replayed interview questions this happened in 31 % of ideas; it is now under 1 %. The idea now inserts a start such as "Mengenprognosen in der Personaleinsatzplanung als Schichtleiter:" for you to finish. Applire writes that start itself from the asked topic and a line of your profile, so the start can never claim anything (on the same 136 questions, no start did). Sent unchanged or with only "ja", it is not saved: it comes back into the answer box with a note. The start is never read as your words; only what you write after it is.
- **After the interview, a new CV version is made only when you ask for it** (B8-13). The CV page no longer starts a generation on arrival. It says that your interview answers are in your profile but not yet in this CV, and [Neu erstellen] makes the new version.
- **"Profilstärke" is now "Profil-Vollständigkeit" / "Profile completeness"** (B8-17). The number is the share of profile sections that are filled in, and the label now says so.
- **An application left at the profile step continues with the profile you have** (#838). If you closed the page while your CV was being read, the import page now offers "Mit meinem Profil weiter" instead of asking for a second upload. An upload from an earlier application does not count.
- **A model reply that opens with a sentence before its JSON is read in one call** (B8-15; ADR-009 amended). Luna with thinking off and Claude Sonnet 5.5 sometimes write a sentence before the JSON. That reply is now read, with no second call; a reply with two JSON values still fails. Only the reply's last value is read, and only when it has the shape the step asked for, so an example or quoted object in the text, or an empty `{}`, is never taken as the answer. 51 of 59 captured failures now read.
- **The profile check names an uncertain merge in your language** (#838). The last English sentence on the profile-health card ("Low-confidence merge from …") is now German in a German interface.

### A correct CV is not blocked by the truth check (Sorbet WP-Q5; founder rulings Q5-1, Q5-2)
- **An English bullet under a German role is checked against that role, not against a word another role shares** (SF-ORACLE.34, ADR-068). When your profile is German and the CV is English, a correctly placed bullet ("Worked as a skilled maintenance technician …" under Industriemechaniker) no longer reads "belongs to another position" because one English sentence of a different role shared the word "maintenance". When the bullet and one of its role's own entries are in different languages, the truth check asks the equivalence judge whether the bullet restates that entry, and the judge must quote one whole entry, or one whole sentence of it, word for word. Only that clears the bullet. A "no", a missing or partial quote, or no answer at all keeps `misattributed`; the check never turns a blocking verdict into an open one without that quote. A bullet that really comes from another role still reads `misattributed`.
- **A project you named without an employer is asked about once** (SF-ORACLE.35, ruling Q5-1). When an interview answer creates a project and does not say where you did it, Applire asks once: "Zu welcher Position gehört das Projekt …?", offering the positions whose dates fit plus "Eigenständiges Projekt (keiner Position zugeordnet)". Your answer is stored. A standalone project is printed as a standalone project: the CV check asks for it in the projects list, and the CV no longer moves it under a role the profile does not name.
- **A denial counts for what it says** (ADR-064, ruling Q5-2). "Ich habe keine weiteren eigenen Projektcontrolling-Projekte geleitet" no longer removes the skill "Projektcontrolling" from your CV and no longer closes the truth check's other evidence for it. A chip is removed before delivery only when your denial names that skill (also by a shorter name, one vendor or edition word less: a denied "Microsoft Power BI" covers "Power BI", unless "Power BI" is a skill of your own; "Mit US-GAAP habe ich keine Erfahrung" covers "US-GAAP"). A denied product never covers a generic part of its name ("Azure DevOps" does not cover "DevOps", "Microsoft Power BI" does not cover "BI"), or the analysis bound it to the denial. A denied role, level or product line is not a denial of the method or vendor ("Scrum Master" does not cover "Scrum", "SAP S/4HANA" does not cover "SAP"). The removal line and "Doch, stimmt – wo?" stay.
- **A project is not asked about twice under another spelling** ("POC-Bewertung" beside a stored "POC Bewertung").

### The posting's words are not yours, and the interview keeps your own (Sorbet quality 2b; founder rulings Q7-1, Q8-1 to Q8-6)
- **The CV headline is a title you hold or held** (#835). It is never the title of the job you apply for. If a summary carries the posting's title and your profile does not hold it, the truth check flags it; you can answer that it is true.
- **A requirement you meet only in part is described in your own words** (#835, #839). The posting's label for it ("assertive leadership", "Führung und Entwicklung der Mitarbeitenden") is no longer written as yours, and the CV review no longer demands it. If such a word appears anyway, the truth check leaves it open instead of showing it as backed.
- **The leadership question confirms the team size** (#836, #832). "Im Profil stehen 14 Personen – stimmt das?" with answer ideas that carry the number; a role that describes leadership without a number is asked how many people it was. Kind and size are saved only from one of the offered answers plus a number.
- **A corrected team size and an older bullet** (#836). If you correct the number and a bullet of that role still names the old one, you are asked right away whether to change it. Until you decide, the CV prints no leadership line for that role, so two different numbers never appear together.
- **Merging two entries keeps your leadership answer** (#832). If the two entries hold different answers, you are asked once.
- **A skill saved from your answer carries your words** (#832). The interview no longer saves a skill under the question's or the posting's term ("Security auditing" for "I ran our quarterly dependency-audit rotation"). It saves your own short phrase, and nothing when you said you have not done it or would like to learn it.
- **An answer that only adds detail can replace the older bullet** (#832). The profile shows "Ersetzt: …" with undo and dismiss. It replaces only when every word of the old bullet is kept in the same order, so today it rarely fires; a reworded bullet stays beside the new one as before.

### Who pays for model work (ADR-096; off by default)
- **Each person can bring their own AI provider key** (`LLM_KEY_MODE=user`, set on the admin panel). In this mode, a person stores a key for Mistral, OpenRouter, Requesty, Anthropic or OpenAI under Settings › "Your AI provider key", with an optional small test call before saving (at most 5 tests per 10 minutes). The key is encrypted under `PROVIDER_KEY_SECRET` (environment only, at least 32 bytes), is never shown again, and is deleted with the account. It is sent only to that provider's public endpoint and never mixed with the server's own provider settings. With the default `LLM_KEY_MODE=instance`, nothing changes and nothing new appears.
- **No silent fallback to the instance key.** In `user` mode, a person with neither their own key nor the administration's approval is asked for a key, through a dashboard notice and a dialog when an action is refused (`provider_key_required`). The instance's key never pays for them silently. A process that cannot read the panel settings refuses model work (`settings_unavailable`) instead of guessing.
- **The administration can approve the instance key per person** (Admin › Users, audited). The users list shows who pays for each person's model work.
- **One admission per action.** Every door that starts model work decides once who pays: REST, each MCP tool, and the gap-analysis and CV-import jobs, now before the job is accepted. A started generation finishes on the key it began with.
- **Groundwork for allowances.** The allowance ledger and daily token counter tables exist (migration 0090). Nothing enforces an allowance yet. `ALLOWANCE_POLICY` is reserved, and setting it logs a warning.
- **Keys stay out of logs.** Provider error text in the model debug log is now scrubbed of keys.

### Posting terms: you decide which of the posting's words are yours (Sorbet quality-1; founder rulings Q7-2, Q10-1 to Q10-9)
- **Before your CV is written, Applire asks once which of the job posting's terms you would name as your own skill.** Terms you tick become skills in your profile; terms you leave unticked never appear as your skill. The card shows each term with your own words beside it.
- **A term you tick replaces the skill it was shown with on that job's CV**, so the skills list no longer names the same thing twice. Your profile keeps both, and other jobs' CVs are unchanged. The card tells you before you tick.
- **Profile: a skill you confirmed from a posting shows when, and from which posting.**
- **Agents: `generate_cv` asks for the posting terms first.** The new `confirm_posting_terms` tool records what you told your agent (confirmed or declined), or leaves the question open; the CV is then written without the open terms.

### Changed: one log switch, and a consent before a test system keeps your text
- **`LOG_LEVEL=DEBUG` is the one switch for content logs** (Sorbet Q-11; ADR-087 amended). At `DEBUG`, Applire writes what a person typed and what the model replied to their own files under `/app/logs` (`content/` and `llm/`, one file per day, each line with the user id), never into the container log. At `INFO` and above neither file exists and the container log carries ids, counts and check names only. `LLM_DEBUG_LOG` is retired: set, it only prints a startup warning.
- **Content logs are kept for a set number of days** (`CONTENT_LOG_RETENTION_DAYS`, default 0 = no limit). The daily retention run removes every line older than that and keeps every younger one, deletes any other file in the two log folders once it is a day old, and reduces the lines of a person who withdrew their consent, or whose account is gone, to technical figures without their id. A value that is not a whole number of days stops the start with a message naming the setting. Backups never include `/app/logs`.
- **At `DEBUG`, each person agrees before their work runs** (ADR-091/096 amended). The invitation page shows the consent text with a checkbox; a person already signed in sees it once after sign-in; Settings → Account shows the date of the consent and offers to withdraw it. Without a current consent, model work is refused (`409 log_consent_required`; MCP error `-32004`), including "Jetzt prüfen" on a document; viewing, downloading, editing the profile and the documents, and deleting keep working, with the AI step an edit adds (a skill estimate, the truth and critic re-check) left out until the consent is given again. A withdrawal also stops work that is still running at its next AI call; nothing more is written to either log for that person. Such a request answers `409 log_consent_required` (over MCP the error text starts with the code) and the consent dialog opens; a CV import, a CV or cover letter generation or a gap analysis that ends this way shows the dialog too, and its status names the code and the consent sentence instead of a retry. The text names the operator, a contact address, the hosting and the two model providers from `LOG_CONSENT_*` settings; the admin dashboard names any that are unset. Changing one of them asks everyone again.
- **The access log shows a query value only when it is an id, a number, a date or a code** of a parameter the API reads, on every address including ones that do not exist; every other value, and any parameter name the API does not read, is written as `[redacted]`. A test keeps that list equal to the API's route table. The path is written as the matched route (`/api/cv/{cv_id}/sections/{section_id}`), with a path value shown only when it is an id or a number, and `[no route]` for an address no route matches; the reverse proxy writes the API area or page only (`/api/cv/[...]`, `/flow/[...]`, `[other]`).
- **A request the server cannot read is answered, and leaves only its kind in the log.** A malformed body (a broken character, invalid JSON, the wrong content type) gets `422` naming the field and the rule; every `500` answer carries an error id, and the console shows the error's type, the route and that id. Over MCP, every unreadable line is answered as JSON-RPC prescribes: a line that is not JSON gets a parse error (`-32700`, id `null`), a line that is not a request object an invalid-request error (`-32600`, id `null`), a request whose content cannot be read `-32602` with its id; a notification gets no answer.
- **The reverse proxy logs critical errors only, at every `LOG_LEVEL`** (founder ruling 2026-11-18). `LOG_LEVEL` is no longer passed to nginx; the image's log-level script is removed. SELF-HOSTING §11 now diagnoses a 502/504 from `docker compose ps`, the backend and frontend logs and the access log's status line.
- **Process logs write an HTTP client's request lines at `WARNING` and above only.**
- **Upgrade:** `LOG_LEVEL=DEBUG` no longer makes nginx print full upstream error lines; use the diagnosis in SELF-HOSTING §11.
- **Upgrade:** an instance that ran with `LLM_DEBUG_LOG=true` writes no LLM call log after the upgrade unless `LOG_LEVEL=DEBUG` is set — and then asks every person for the consent first. Migration `0092` adds three nullable columns to `users`; migration `0091` adds the posting-terms answer to applications.

### Open points are decided before you download (Sorbet; founder rulings C-1, L-1, C-3, C-4)
- **CVs no longer ship from a review loop that ended on an unreviewed rewrite.** The last rewrite is always read by the reviewer. A change made after that verdict (language recheck, condense) gets one more review before the CV is delivered. On 12 test CVs (Luna), the number of CVs delivered "not re-reviewed" went from 8–9 to 0.
- **Open points go to you, for the CV and for the letter.** When the final review still names points on the finished CV, or the letter's final check still flags statements your profile does not back, the review page lists each point on one card ("Bevor Du ihn verschickst …") with *Passt so*, *Selbst bearbeiten* or *Neue Fassung erstellen*. PDF, Word, the HTML version for shared links and API tokens, and the agent's download wait until each point is fixed or kept with *Passt so* (undo possible); a different set of points asks again. Your own preview in the app stays readable. This amends "a nudge, never a gate" for this one state.
- The CV summary follows the same rule as the skills list for job-posting terms you have not ticked as yours.
- The reviewer's skills-list *shape* remark (activity vs competence) is now a note, not a reason to rewrite the CV again. The per-role bullet budget no longer forces a rewrite when the CV already fits its page target.
- **A CV or letter is held whenever nothing vouches for the text that ships.** That covers a review that never read the delivered version, a re-check Applire could not run (no consent, no allowance, a failed audit or render), and a change that is still being checked. The card says so ("Applire could not check this version"); *Passt so* releases it. Right after an edit, the download waits a moment for the re-check ("Applire is still checking your change …").
- **The CV is held on its truth report, like the letter.** A statement the profile does not back holds the download until you decide.
- **A document your agent wrote is checked, and held, like one Applire wrote.** When the check finds a statement your profile does not back, the download waits for your decision on the same card (*Passt so*, *Selbst bearbeiten*, *Neue Fassung erstellen*), or for your agent to relay it. A clean document comes back as before.
- **A document your agent renders counts as that job's application** (ADR-096), like a generated CV or letter. A second document for the same job is free. `render_document` checks the content before it counts the application.
- **Passt so decides exactly the points you saw.** The card lists each point once, and keeps listing the open points across saves whose re-check could not run; *Passt so* releases exactly the points shown. If they changed in the meantime, Applire asks you to look again.
- When the final review did not finish, the card says so: "The final review did not finish on the delivered version." / "Die Schlussprüfung wurde für die ausgelieferte Fassung nicht abgeschlossen."
- **Agent channel:** `get_cv_status` and `get_cover_letter_status` return `open_points {count, decided, basis}`. The new tool `decide_open_points(cv_id | cover_letter_id, keep, basis)` relays the person's answer; it is refused with `open_points_changed` when the points changed since `basis`. While the points are undecided, the download links answer 409 `open_points_undecided`, `html_url` is left out, and a download right after an edit may answer 409 `audit_pending`. A section save (`PATCH /api/cv/{id}/sections/{section}`) over an API token returns `html: null` and `html_withheld` (`audit_pending` or `open_points_undecided`) while the document waits for its re-check or its decision; the in-app editor's preview is unchanged. This is an additive change to the response. `render_document` carries `open_points {count, decided, basis, findings}` instead of the file when its check flags a statement: no `html_url`, `docx_url` or `docx_base64`, and `pdf_url` answers 409 `open_points_undecided` until `decide_open_points`. It can also answer `admission_refused` (`plan_required`, `allowance_exhausted`) on an instance with plans or allowances. Migration `0094` stores which content a document's last check read.

### Upgrade: existing CVs and cover letters may wait for one decision
**This release holds a CV or letter whose last review did not vouch for the version that ships.** That covers a review that was cut off (shown as "incomplete"), one that did not read the final version ("not re-reviewed"), and one whose re-check could not run. Documents created before the upgrade are not grandfathered. In older databases this was most saved documents (8 of 12 in our test data).

What your users will see, per held document:
- **Download PDF** and **Word** are greyed out. Under them: "You can download once you have decided on the open point." / "Herunterladen geht, sobald Du den offenen Punkt entschieden hast."
- The **Review** / **Prüfung** tab shows one card:
  - **A review that was cut off, or a statement the profile does not back:** "Before you send it: 1 point Applire could not resolve" / "Bevor Du ihn verschickst: 1 Punkt, den Applire nicht lösen konnte". Buttons: **Keep as is** / **Passt so – so lassen**.
  - **A version no review read after the last rewrite:** "Please re-read these N passages yourself" / "Lies diese N Stellen bitte selbst gegen". Older documents do not store which passages changed, so they show "Revised after the last check" / "Nach der letzten Prüfung noch überarbeitet". Button: **Looks right** / **Passt so**.
- One click releases the document for good. If they prefer, they can choose **Edit it myself** / **Selbst bearbeiten** or **Create a new version** / **Neue Fassung erstellen** instead.

Nothing is deleted or rewritten, and no model work runs. Shared links and API tokens get 409 `open_points_undecided` for a held document until its owner decides. Documents whose last review was clean are not affected.

- **Only points about truth hold a download.** After the final review, Applire sorts each open point: a statement your profile does not back holds the download until you decide; a posting term that is missing, or a remark on wording or form, is listed on the same card under "Optional – kannst Du so lassen:" / "Optional – fine to leave as is:" and holds nothing. A point Applire could not sort counts as a point about truth. A document with optional remarks only can be downloaded at once.
- **One count.** The card, the download hint, *My Documents* and the agent's `open_points.count` show the same number: the points you have to decide. The page headline and the tab badge add the other cards that need you (for example a translation or a signature). A point is never hidden behind "… und N weitere".
- **A fixed check about truth always holds.** An identifier that is not in your profile, a skill without backing or a figure no source states holds the download whatever else is listed; an optional remark never releases a document. Where Applire already kept your profile's value (a language level, a name), the card says so and nothing is held.
- **After *Passt so*,** the statements you kept are not asked again as open questions and leave the count; *Rückgängig* brings them back.
- **Job titles:** a CV in your profile's own language always prints the job title your profile records. Only a CV in another language carries a translated title (as before, checked by the final review). *My Documents* shows "Entwurf · N offene Punkte" for a held document instead of "Bereit".
- **Agent channel:** `open_points.findings` lists only the points to decide, each with a `plain` sentence; remarks that do not block ride `open_points.advice[]` with `blocks: false`. A document with advice only reports `count: 0, decided: true`, and `decide_open_points` on it is refused.
- **Allowance:** when this month's applications are used up, the web says so before it asks the posting-terms list; the agent's refusal names the renewal date; an import the allowance refuses during onboarding shows the plan notice instead of "could not read this file".
- **After a stopped generation,** reloading the CV page shows the failed attempt with *Erneut versuchen* instead of an empty template picker. If an earlier version exists, it is shown with the failure notice above it.
- **Profile review:** when Applire asks you to pick an option or reply with just the number of a team size, the text field stays so you can type the number.

### The interview places what you say under the right employer (Sorbet)
- The interview places what you say under the right employer more reliably: the profile the assistant reads shows each position's employer and title first. Skills from an answer that names another employer than the one they were filed under now wait for your answer, together with the bullets.
- When an answer describes a profile bullet more precisely in other words, the interview asks once whether the new wording should replace the old one ("Ersetzen" / "Beide behalten"; unanswered, both stay). The question is asked only when the new wording keeps everything the old bullet says. A reply that is neither of the two answers replaces nothing, and the question comes back once with a line saying so ("Your answer doesn't match either option, so nothing was replaced – both points stay. Please pick one of them."); a new fact in the same reply is still saved. A replaced bullet can be undone in the profile, which gives back both bullets you had before.
- A suggested answer opening never names a bare number as the place it refers to.
- Figures, places and a project's parent role that an answer gives for one employer are no longer filed under another without asking; a skill link the profile already has is never asked about.
- Merging two entries keeps the team size you answered, not an imported one. A team size you state that differs from the stored one, also for a role whose size you already answered, is shown to you as a conflict to decide instead of being dropped.
- When you answer a closed interview question (replace a bullet, the kind of leadership, a team size) and that changes your profile, the reply reports the change on both doors, in the app and for a connected agent (`changes_applied`, `profile_updated_at`).
- A reply ending in a question mark ("Ersetzen?") is not taken as the chip answer; the question comes back once.
- A team size you answer in the interview closes an open size conflict about the same position; an older conflict card can no longer write the old number back over your answer. If the stored size changed meanwhile, the conflict is shown again with the current values.
- The three closed interview questions accept the same spellings of their answers (quotes, "!", trailing dots). A team-size or replace reply that matches no option, and a kind-of-leadership reply phrased as a question, change nothing; the question comes back once.
- A typed answer to a team-size conflict is read by fixed rules: one of the two options, or just the number. A number equal to one side picks that side; another number is taken as your correction. Any other reply (a sentence, "not 45", two numbers) changes nothing, and the question comes back once with the line "Pick one of the options below, or reply with just the number." / "Wähle eine der Optionen unten oder antworte nur mit der Zahl."
- A team size is always a whole number from 1 to 10,000,000, written with digits only, in a conflict and when you type one. Anything else ("ca. 45", 0, "1.000", "45,0") is refused with a plain message or asked again, and nothing is stored.
- In other conflicts, a typed reply is decided without the model only when it is one of the options or one side's value word for word. Any other reply ("Behalten", "not that one") is read once by the model; when no model reading is available, the question comes back once and nothing changes.
- A connected agent gets `profile_updated_at` after every interview turn that changed the stored profile, also when only a "no" or a conflict was recorded.
- In a sentence naming two employers ("At A I lead 38 people, at B it was 14"), each figure is filed under the employer of its own clause; anything else waits for your answer.
- Setting `BULLET_REPLACE_REVIEW_MAX_RETRIES` (Advanced tuning, default 2).

### Test plans for the hosted test system (off on every self-hosted install)
- **A monthly allowance you can switch on** (ADR-096, amended 2026-11-23). With `ALLOWANCE_POLICY=allowance`, an instance counts each person's applications and CV imports per calendar month (Europe/Berlin): `ALLOWANCE_APPLICATIONS_PER_MONTH` (default 10), `ALLOWANCE_IMPORTS_PER_MONTH` (default 3). An application counts once, when its first document is generated, whether Applire writes it or your agent renders it with `render_document`; revising and regenerating it is free, also next month. A CV import counts when it starts (upload or agent), also if it then fails. Unused applications do not roll over. At zero, the next application is refused with the date it renews, and work you have already started can still be finished and downloaded. Instance-paid work also stops for everyone at the day's `ALLOWANCE_TOKENS_PER_DAY` (default 10,000,000), and it is refused while usage cannot be counted. The start refuses `allowance` together with an embedding provider other than `noop`, and together with `LLM_USAGE_TRACKING=off`; the log names the setting to change; every start refusal does the same. The default stays `none`: nothing is counted, nothing changes.
- **Usage counting recovers by itself, and renders run in turn.** Usage records are queued and written by one writer, and the daily limit counts queued usage. If usage cannot be written, instance-paid work pauses (`allowance_unavailable`), and it resumes only after a probe write has succeeded, checked again after a cool-down of 30 seconds that doubles up to 5 minutes. A person's CV generations run one after another (letters likewise), and the instance runs at most four at once; a waiting generation shows its normal progress, and one that gets no slot within 8 minutes ends as failed with the usual retry. A render that took its slot always ends its record, as ready or as failed with the retry offered. A request's database connection returns to the pool when the endpoint has answered, before background work starts, so many generations started at once do not hold each other up.
- **A plan interface for hosting layers.** `GET /api/me/allowance` reports what is left and one field, `purchasing_available`, which is false on every Community install. `PUT /api/me/plan` and `POST /api/me/purchases` answer `402 purchasing_unavailable` unless a hosting layer registers a plan provider; they need a signed-in session (an API token cannot change a plan or buy), and no MCP tool does either.
- **Tester dialogs** (shown only when `purchasing_available` is true): choosing a plan before the first application, the remaining count at the start of an application, the "used up" dialog, buying packs (test purchases: the price is shown, nothing is charged) and the "Dein Abo" card in Settings. German and English.
- On a self-hosted instance (`purchasing_available` false), the daily-limit and "cannot count usage" dialogs say "Diese Instanz …" / "This instance …"; the hosted test system keeps "Das Testsystem …". A refused CV import says that this month's imports are used up, not applications.
- One usage record the database cannot store no longer stops usage counting: it is set aside with an error in the log, its tokens still count for the day, and the records around it are written. A backend stop shortly after a database outage still writes the queued usage records, as long as the database is back by then.
- A CV or cover letter whose generation stopped early is shown as failed with the retry, also when the database was still starting up. One that waited for its turn is no longer shown as failed while it is still being written: a generation still running is shown as running, and one that stopped is shown as failed as soon as the backend knows it stopped, and otherwise after 39 minutes.
- Stopping or updating the stack gives the backend up to 90 seconds (`stop_grace_period` in `docker-compose.yml`). A stop does not finish a long generation: after 10 seconds it ends every running or waiting CV or letter as failed, with the retry, and writes the queued usage records before it exits. The backend image starts with `--timeout-graceful-shutdown 10`.
- A stop also ends a CV or letter that was saving its work at that moment as failed, inside the same grace. A cover letter whose generation fails after part of it was saved ends as failed, and the person's next letter starts.
- Migration `0093`: a debit records the grant it was taken from.

### Changed: the versioning page and the MCP Registry entry
- **The versioning page says plainly that Applire has not reached 1.0.0 (#793).** `docs/versioning.md` now states what every 1.x release *will* promise once 1.0.0 is out. 1.0.0 has no date: it is a quality gate, declared once the documents Applire writes reliably pass acceptance testing and hold up in outside testers' feedback. The CI check behind the four promises already runs on every change. A changed default value of a setting counts as a changed meaning and is announced the same way. `SECURITY.md`'s table no longer contradicts itself for the current 0.x beta.
- **The stability promise covers the fields of structured MCP parameters (#793).** The fields of a claim in `submit_claims`, of a fact pin in `update_application`, of the CV and letter content `render_document` takes, and of each profile section `update_profile` takes are part of the checked 1.x contract, at every depth. `docs/versioning.md` says so, and names what stays unchecked: parameter defaults and tool descriptions.
- **From 1.0.0 on, a breaking change is measured against the last release (#793).** Each regular release records the surface it ships (`tests/contract/released/<version>.json`), and CI compares every later change of that major with it. Before 1.0.0 nothing changes for users.
- **The MCP Registry entry warns about one launch trap (#791).** The registry entry starts the server with `docker run --env-file <your .env>`. That container reads your `.env`'s `DATABASE_URL` line as written, while docker compose builds the instance's own URL from `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB`. If you set a database password, also write it into `DATABASE_URL`; the entry now says so.

### Fixed
- **A sign-in attempt that queues exactly at the 30-second bound is no longer refused at random.** The throttle computed the wait as a point in time minus the current time; depending on how long the server had been running, that came out a fraction above 30 seconds and refused the attempt. The wait is now computed as a length.
- **No 0.x release and no promoted beta is published to the MCP Registry (#791).** Unticking a beta's "pre-release" box moves `:latest`, as before, but does not publish that beta as the listed registry version. The registry publish starts with the 1.0.0 release, as this CHANGELOG already said.
- **No `:0` image tag (#791).** A 0.x release without a suffix gets no major tag; the major tag starts at `:1`.
- **Cover letters written over the agent channel now see the candidate's positions with their own facts.** Before, the writer got an empty experience list and could place one employer's work in another employer's paragraph.
- **The truthfulness check flags a first-person sentence that puts one employer's work in another employer's paragraph.** For a sentence that names no employer, a judgement decides which position a reader of the paragraph places it in (tense, "current" or "previous" role, negations, wishes and plans, paragraphs without an employer); the sentence is flagged only when the evidence for that work belongs to another position, including when no single entry backs it but another employer's entries do together. When the judgement is unsure, the verdict stays as it was. When the judgement could not be made (no answer, an unusable answer, or the model call was refused), nothing is flagged and the document is held as not re-checked until a re-check succeeds or you decide to keep it.
- **A letter whose final check still finds problems gets one more correction round before it is ready;** what remains is shown to you instead of passing silently.
- **English letters from a German profile (and the reverse) translate a single job title and other-language terms** instead of leaving them in the source language; names of employers, schools, degrees and qualifications stay as recorded.
- **"Jetzt prüfen" no longer removes a document's truth and critic reports when the check cannot run.** The stored reports stay until new ones exist.
- **The share target redirects relative to the address the browser used.** A posting shared from Android to the installed app now lands on the dashboard of the same host and port; before, the redirect named the frontend server's own origin.

### Upgrade notes
Upgrading from 0.46.0-beta. The version-jump notice in Administration names the settings below that your `.env` does not set.
- **Download the new `docker-compose.yml`.** The backend gets `stop_grace_period: 90s` (a stop gives running work time to end cleanly), and `LOG_LEVEL` is no longer passed to nginx.
- **Seven database migrations run on start (0090 to 0096), no manual step.** Back up first (`backup.sh`). **Do not downgrade** to 0.46.0-beta once the instance holds documents: check results written by this version are not readable by 0.46.0-beta.
- **Existing CVs and cover letters may wait for one decision** before their next download (see "Upgrade: existing CVs and cover letters may wait for one decision" above). Nothing is deleted or rewritten.
- **Changed meaning: `LOG_LEVEL`.** `DEBUG` is now the one switch for content logs: it writes what people enter and the model's replies to files on the `applire_logs` volume, and asks every person for consent first. `INFO` and above (the default) write ids, counts and check names only.
- **Retired: `LLM_DEBUG_LOG`.** It no longer switches anything; `LLM_DEBUG_LOG=true` beside a level above `DEBUG` is named in one startup WARNING and logs nothing. Delete the line.
- **New settings, all optional, all off or unlimited by default:**
  - `LLM_KEY_MODE` (`instance`) and `PROVIDER_KEY_SECRET`: let each person bring their own AI provider key (`user`); the secret encrypts those keys; in that mode the backend does not start without it.
  - `ALLOWANCE_POLICY` (`none`), `ALLOWANCE_APPLICATIONS_PER_MONTH` (10), `ALLOWANCE_IMPORTS_PER_MONTH` (3), `ALLOWANCE_TOKENS_PER_DAY` (10,000,000): a monthly allowance per person and a daily cost alarm, only with `ALLOWANCE_POLICY=allowance`.
  - `CONTENT_LOG_DIR` (`logs/content`), `CONTENT_LOG_RETENTION_DAYS` (0 = no limit), and `LOG_CONSENT_OPERATOR_NAME`, `LOG_CONSENT_CONTACT_EMAIL`, `LOG_CONSENT_MODEL_PROVIDER`, `LOG_CONSENT_LOG_HOST`, `LOG_CONSENT_ASSISTANT_PROVIDER`: used only at `LOG_LEVEL=DEBUG`; unset consent fields give a startup WARNING there.
  - `MCP_HTTP_ENABLED` (`false`) and `MCP_HTTP_MAX_INFLIGHT` (3): the remote agent door at `/mcp`. Served only when `APPLIRE_BASE_URL` is set and `https` (`http` for `localhost` only). A bind-mounted nginx config of your own needs the `location = /mcp` block from `nginx/self-hosted.conf` to use the door.
  - `BULLET_REPLACE_REVIEW_MAX_RETRIES` (2): advanced tuning for the interview's bullet replacement.

## [0.46.0-beta] – 2026-11-10 (Hazelnut build 8)

### The CV says what the profile holds
- **A skill on the CV now has its bullet** (#786, 786:289). When the skills list or the summary names something your profile records in a role (for example "Mentoring"), and no bullet of that role shows it, the last review round asks for it in that role's bullets. A role that already says it in other words is left alone.
- **The CV states durations the way you did** (#786, 786:190, founder ruling W-2). The CV no longer reads a computed skill span as a figure: it states your own figures as you wrote them, a careful "over 5 years" only for a tool you never put a number on, and no duration at all for a tool whose computed span is as long as or longer than your own career figure ("9 years of PostgreSQL" beside "8 years of experience"). If your German and your English summary state different career figures, the smaller one counts. CV and cover letter use the same rule.

### Checks and verdicts
- **The truthfulness check knows audit attestations.** A CV or letter naming SOC 2, ISAE 3402, BSI C5 (or SOC 1/3, ISAE 3000, SSAE 16/18) that your profile never mentions is now marked as not backed, with "a standard your profile never mentions". Before, the sentence's other words could mark it as backed. SOC 2 in your profile does not back SOC 1.
- **"Duplicate bullets" no longer pairs two different achievements** (#786). Bullets are compared only within one employer. The same task at two companies is two achievements; one company written with and without its legal form ("Nordwerk GmbH" / "Nordwerk") is one employer. Two bullets with different years, or different percentages, are two facts. The review loop no longer asks to merge or drop one of them. On 93 checked pairs from captured test CVs the share of false pairs fell from 37 % to 17 %; every real duplicate is still found.
- **A bullet's first word counts as evidence** (#786). "Mentor two engineers" at the start of a bullet now backs "Mentoring". Before, the narrative check could say the skill was only listed.
- **"Literally in your profile" means your profile's content** (#790, #783). A skill you removed, an unaccepted value in an open conflict, and Applire's own bookkeeping no longer count as your profile stating a term, so the consistency checks and the pre-download diff ask about it.

### The letter states only checked facts
- **A figure no source states can no longer slip into the letter after its review** (#784; ADR-076 amended 2026-11-10). When shortening the letter or making the last correction added a number that is not in your profile or the posting (a "92 %" latency gain, an accident rate written as a percentage), the check now catches it every round. If the last correction is the one that adds it, the reviewed version ships. A number still left in the letter is named on the letter's review card ("Die Zahl „…“ steht in keiner Deiner Angaben"). The letter is never rewritten by code. On 521 recorded shortening and correction steps it fired 5 times, each time on a real invented figure, and never on a figure from your profile.
- **A standard is not a figure** (#784). "IFRS 16", "ISO 9001", "SOC 2" or "Industrie 4.0" no longer trigger "this number belongs to another job". On 448 recorded letters the false alarms fell from 14 to 1, and no real one was lost.
- **The last correction keeps a duration on what it counted** (#784). Merging two sentences no longer moves your career-wide "ten years of audit practice" onto a job that started later. Replayed on the recorded case: 3 of 5 → 1 of 5 on gpt-6-luna, 0 on Claude Sonnet 5.5; the ten years were never dropped.
- **Final review: a job you left is not current knowledge of the employer** (#784). "I know your way of working from my own practice" about an employer you left in 2018 is now flagged in the last review. gpt-6-luna flagged it 1 of 6 → 3 of 5 times, Claude Sonnet 5.5 3 of 3, with no false flag on the same letter without that sentence.
- **Your own career figure caps a computed tool duration** (founder ruling W-2). If the computed span for a tool is as long as or longer than the career figure in your own summary, the letter states no duration for that tool. It no longer offers "over 9 years of PostgreSQL" next to your own "8 years of experience". Shorter computed spans keep their wording, and a figure you gave yourself for a tool is never capped.
- **A duration in the letter must be one you stated** (#784). "Ten years in laboratory diagnostics", "15 Jahre Mitarbeiterführung" or "over 10 years of Python" now block the review round when the duration matches none you gave and is not a tool duration the letter may state. The correction is told your own figures. A duration the posting states ("seit über 30 Jahren am Markt", "at least 2 years of experience"), one you entered for this application, or the length of one dated position or training in your profile ("my three-year apprenticeship") is not flagged; a total added up across positions still is. On 448 recorded letters it fired 10 times, each against a duration the person had stated differently.

### The interview and the profile record only what was said
- **An interview question no longer turns a listed tag into claimed work** (#787). The question writer reads your profile's tags as listed names and only your own answers as evidence, and the question groups say what the role expects without an invented reason. Replayed on recorded interviews: 8 of 15 → 2–3 of 15 on Claude Sonnet 5.5, 6 of 15 → 0 of 15 on gpt-6-luna; invented reason clauses 86 → 0.
- **What you denied stays denied when the posting words it differently** (#787). You said you have not worked in a regulated environment; the posting asks for "regulated financial data". That requirement is no longer handed to the writers as backed (2 of 10 → 0 of 10 on gpt-6-luna, 1 of 5 → 0 of 5 on Claude Sonnet 5.5), while "financial data" on its own still counts in every run.
- **An answer adds only the skills you work with yourself** (#787). A tool your team or a supplier used no longer becomes your skill when the answer is saved: 12 of 14 → 0 of 16 on gpt-6-luna, 6 of 9 → 0 of 9 on Claude Sonnet 5.5. A skill named after the question's own gap label fell from 10 of 10 to 4 of 17 and is not gone.
- **The posting analysis drops non-skills in its correction step too** (#787). Phrases such as benefits or company descriptions that the first reading already excludes no longer come back as requirements after the correction (kept 8 of 8 before; removed 4 of 5 on gpt-6-luna, 3 of 3 on Claude Sonnet 5.5).
- **The posting review no longer accepts a translated requirement as the original** (#787).
- **The interview's end screen counts the questions you answered.**
- **"Which employer does this belong to?" reads your answer, not Applire's question** (ADR-063 amended 2026-11-10). When an interview question named an earlier employer and you answered about your current one, Applire held everything from that answer behind a card saying "the answer named" the earlier employer and offered to move it there. The check that compares the whole answer with the role it was saved under now reads your answer only. Found in the build 8 delivery run; on five replayed shapes the false card went from 4 to 0, and the card still appears when your answer itself names the other employer.

### The page
- **Long CVs no longer leave pages part-empty** (founder re-UAT RU-3; ruling P-4). With long bullets, a role's heading, its first bullets and its projects were kept together as one block, and every page break pushed the whole block down. The "Kreativ" template left about 0.8 of a page blank over 5 pages. All seven templates now keep a heading only with the first lines of its first bullet. A bullet of six or more lines may continue on the next page, with at least three lines on each; a shorter one never splits. A role's projects still never open a page alone. On a long synthetic CV: executive 6 → 4 pages, tech 5 → 4, compact 6 → 5; academic, classic and modern stay at 5, 5 and 4.
- **"Kreativ" has a colour band instead of a sidebar** (founder re-UAT RU-3; ruling P-5). The sidebar repeated its coloured column on every page and narrowed the text on all of them. Now page 1 opens with a coloured header band (name, round photo, contact line), skills sit as chips and languages beside them under the profile, and every page uses the full width with 16 mm margins. The matching cover letter takes the same band. On a long synthetic CV: 6 → 4 pages. A stored application that uses "Kreativ" keeps it; the picker describes the new look.
- **The automatic page cut keeps your newest certifications** (786:256; ruling P-1). To reach one page over your target, Applire used to drop certifications one at a time until none were left (3 of 6 test CVs lost all five). Now it never drops a certification the posting names, it always keeps your two newest, and it puts back anything it cut that did not save a page. Cutting further is still your choice on the page card, which names every item.
- **The team size under a role says what it counts** (founder re-UAT RU-5; ruling P-2): „Führungsverantwortung für 2 Personen“ / "Responsible for a team of 2" instead of a bare "2 Personen", which read as a contradiction next to a larger team in the bullets.
- **The page card names the one-page tolerance** (founder re-UAT RU-4): „Von sich aus kürzt Applire nur bis auf eine Seite über Deinem Ziel, hier 4 Seiten.“ It says so when even that was not reached.
- **The template-picker sample uses invented companies and German throughout** (786:180).

### Install and upgrade
- **The upgrade notice names the right release for two settings.** `APPLIRE_HTTP_PORT` and the changed meaning of `LOG_LEVEL` shipped with 0.45.0-beta but were labelled 1.0.0. The notice would have listed them again after every update until a 1.0.0 existed. `.env.example` now reads `since: 0.45.0` and `meaning changed in: 0.45.0`.
- **README: the configuration example shows the shipped model defaults** (`mistral-small-latest`, `mistralai/mistral-medium-3-5`); it had drifted from `.env.example`. The install section says what to set when port 80 is taken (`APPLIRE_HTTP_PORT`), and the German README states the download size of the first pull. Found by the pre-release install test.

### Upgrade notes
- **None.** No setting was added, removed or given a new meaning, and no migration runs. `docker-compose.yml` is unchanged; `.env.example` changes two comment lines (the release labels above), no variable. The MCP tools keep their names, parameters and types.

## [0.45.0-beta] – 2026-11-09 (Hazelnut builds 2–7, interim release)

### Hazelnut build 7 — documents say only what you said; every promise has a way
- **The cover letter names only gaps you recorded yourself, in your own words** (founder rulings L-1, L-2; #820, #821). A gap enters the letter only when you said "no" to it in the interview or the profile, quoted with the scope you gave ("certification", not the whole field). It never names a requirement you were never asked about, one you skipped, or one that only contains your word. Replayed on the founder's failing input: first-person denials in the letter 5 of 5 → 0 of 5 on both gpt-6-luna and Claude Sonnet 5.5; a blind hiring panel ranked the new letter first in both replicates.
- **A "no" covers exactly what it names** (founder rulings G-1, G-2; #821). "I have no ECMO certification" no longer counts as "no intensive-care experience". A narrow no reaches a broader requirement only when the gap analysis binds it explicitly. Every declined requirement shows the sentence you said on the gaps page and in the interview sidebar. Measured on two models: a covered requirement stayed not claimable 10 of 10; two broader requirements were not wrongly blocked (10 of 10, 9 of 9).
- **CV and letter tell you when your profile changed after they were written** (founder rulings F-2, F-4, L-3; #820). Both documents show a strip that cannot be dismissed — "Your profile was updated after this was created … [Create again]" — when the profile's content changed from any source, including a "no" you took back or an undone merge. Edits the document itself caused (adding a finding to your profile, accepting a section suggestion) do not trigger it. After an interview added content, a new CV starts once when you open it, never repeatedly.
- **Interview answer ideas are questions that bridge to the asked topic** (founder UAT-2; ADR-064 amended 2026-11-08). Up to three ideas per question: one or two that connect something you did ("Did you also align X with Y as …?") and one honest "not yet, but through …". A click puts the sentence into the answer box for you to edit, it never sends it. Ideas no longer restate your profile or an earlier answer. Measured on Claude Sonnet 5.5: ideas that name the asked topic 27 of 66 → 81 of 81; restatements 37 of 66 → 4 of 81; invented employers, projects or figures 2 of 66 → 0 of 81.
- **The profile page shows its completeness once** (founder UAT-1): one "Profilzustand" card with the percentage, open notes, missing sections and one "Complete profile" button, instead of a badge, a banner and a card that could disagree.
- **A skill you recorded in another language stays on the CV** (founder re-UAT RU-1, #826). An English CV from a German profile could drop "AI Agents" in the last correction round because the check compared spellings. A recorded skill now counts when the posting's term is one of its forms; a posting phrase you never recorded is still removed.
- **Review: no "add to profile" for a sentence about the employer** (#803). A letter sentence that describes the employer ("your platform serves …") no longer offers to write it into your profile; the agent door refuses it too. On the stored letters that showed it: 3 → 0.
- **Review: a skill in different words is checked before it is called missing.** "Lieferkette" on the CV and "Supply Chain" in your profile no longer read as "not in your profile": a bounded check looks for the same skill in other words and can only confirm, never accuse. A goal you marked as not reached yet never counts.
- **Review: fewer false alarms on honest text.** A gap sentence the letter must contain no longer gets a "remove" card; a word inside a different compound ("Kapitalkonsolidierung" for "Konzernkonsolidierung") is not a claim; a motivation sentence you typed into the letter form is not checked as a keyword claim; an experience claim right after a sentence about the employer is checked again. Reviewer notes say "your profile", not "the source", and the panel's counters match its cards.
- **A role whose end date has passed is no longer shown as current** (#822). Several "→ today" jobs after importing several CVs, or a role end parked as an unanswerable question, are repaired on upgrade (migrations 0087, 0089) and no longer created.
- **Import: a file that could not be read is named** (C9). A batch import pauses on it with "Try again" / "Continue without this file"; the file stays in "Recent uploads" as not read. A first import says it created your profile instead of "added 1 item".
- **Claude (Anthropic provider): a reply in prose instead of JSON no longer drops a step.** On Sonnet 5.5 the truthfulness check could silently not run on a CV. Calls with a schema now use structured output, with one corrective turn and more room for thinking; replayed on the failed calls, 35 of 41 → 0 of 41 failures.
- **Agents read results correctly.** `submit_testimony` returns a `summary` that separates saved changes from open ones; `create_application` returns a `pin_reminder` (documents expire after 90 days unless pinned); a failed letter carries an `error_code`; 429, 5xx and connection errors are `retryable` on every door.
- **Phone and flow.** A document switch above the CV preview; the dossier offers the cover letter once a CV exists; generation and interview show elapsed time and "taking longer than usual"; the photo step is an equal, voluntary choice; the CV language is chosen on the template step; every row in the Edit tab has "Edit". The dead notification bell is removed. A lone education year prints as "2004", not "2004 – today", in all templates and the Word file.
- **Operators.** A backup in its first-run grace shows "not set up yet — due by …"; `backup.sh` and `restore.sh` are release assets; the docs say to keep `.env` and `docker-compose.yml` with every backup archive — without them a restore on a new host cannot open the database or decrypt provider keys.

### Profile review: one item at a time
- **"Profil prüfen" shows only the item you are answering** (founder UAT 2026-11-06). Before, the dialog dropped each conflict card once it was answered but kept your answer to it. Those answers then appeared under the last plain question still on screen, as if they answered it, and the current card sat above the older answers. Now each answered item leaves the dialog together with your answer, and a notice names what was saved ("Gespeichert: Aktuellen behalten"). A follow-up question and your reply to it stay in view until the item is answered.

### Anthropic provider: prompt caching
- **The Anthropic provider caches the instructions it sends on every call, so Claude costs less** (ADR-009 amended 2026-11-06). Each step of the pipeline sends the same instructions every time it runs; only your profile, the posting and the draft change. Applire now marks those instructions as cacheable, and Anthropic bills a repeat of them within five minutes at about a tenth of the normal input price. Replayed on two recent end-to-end runs, input cost falls by about 10–17 %; what the model sees and writes is unchanged. Nothing to configure. Instructions shorter than the model's caching minimum are sent as before at no extra cost. The token counts on the admin usage page keep counting cached tokens in full, so they show the volume sent, not the discounted price; the server log line shows the cached share (`cache_read`, `cache_write`). The gateway providers (`requesty`, `openrouter`) are unchanged.

### Admin panel: the provider check
- **You can switch off the background check of your AI provider in the admin panel** (ADR-093 amended 2026-11-06). Applire's check of whether your provider is reachable spends a small model call every 15 minutes, about 96 a day, even while nobody uses the instance. **Administration → Settings → Check the connection to the AI provider** now offers the four modes that were `.env`-only until now (`OPS_PROVIDER_PROBE`): reachability and credit (the default), credit only (free), reachability only, or off. A value set there wins over `.env` and is recorded in the audit log. The card says when "credit only" can read nothing for your provider. A check you switched off now reads **switched off** on the monitoring page and no longer turns the instance status to "needs a look" (ADR-086 amended 2026-11-06). Before, an instance running with `OPS_PROVIDER_PROBE=off` showed a warning that could never clear. `/api/ops/health` `components[].status` gains the value `off`. Today only OpenRouter publishes a balance Applire can read; the `.env.example` text that also named Requesty was wrong and is corrected.

### Hazelnut build 6
- **The cover letter names your gaps one at a time, never as a list** (founder rulings G-1, L-1, L-3; ADR-075 / ADR-076 amended 2026-11-04). Applire counts the posting's key requirements your profile does not meet. A "no" you gave in the interview counts once, even if it names several tools. A requirement where you have related experience is not counted. With one or two gaps, the letter names each of them. With three or more, it names only the most urgent one: the most important requirement, then the one the posting mentions most often. Each named gap gets one sentence: the gap, then what you bring that transfers to it. If nothing transfers, the sentence says you will get up to speed instead. The letter no longer writes "not recorded in my profile" or lists several things you lack. The review no longer asks for a second gap. Measured on the founder's failing letter run: further-gap demands by the reviewer 0 of 20 (both models), the letter writer named exactly one gap in one sentence 10 of 10. On synthetic one-, two- and three-gap postings, run end to end on both models, every delivered letter named exactly the gaps it should, one sentence each.
- **"I will get up to speed on X" is no longer flagged as an unsupported claim** (founder rulings MD6-2, L-2). Every check that reads a letter sentence recognises the clause that closes a named gap, in any wording. Measured: 0 of 30 blocking findings on the clause across three wordings and both models. The truthfulness triage reads the clause as a limit, not a claim: 70 of 70 sentences classified as expected on both models. A clause that adds a figure, an employer, a project or a trait ("as a fast learner") is still checked.
- **The letter says why this employer, even when you typed no motivation** (founder rulings G-2, MD6-5; ADR-057 amended 2026-11-04). It writes one or two sentences from your fit and, if your work history includes a position at this employer, from that position: in the past tense and within its dates, using only what you did there. A motivation you type always wins. On the founder's run, the review no longer blocks such a sentence as an unsupported employer fact: 3 of 5 to 0 of 5 (Claude Sonnet 5.5); gpt-6-luna 0 of 5 before and after. On a synthetic former-employer case, gpt-6-luna no longer moves another employer's achievements onto the target employer (4 of 5 drafts before, 0 of 5 after).
- **A gap sentence that ends with "I will get up to speed on X" is complete when you have nothing that transfers.** The review no longer asks for a transfer to be added to it (gpt-6-luna: 2 of 5 rounds before, 0 of 5 after). Where your own answer names what transfers, the review still asks for it.
- **Shortening a long letter keeps your motivation and each named gap's sentence.** The shortening step now lists both as content it must keep.
- **A current position stored as "present" or "bis heute" is treated as current.** A letter to your current employer no longer writes your current job in the past tense. Employer names that end in "e.V.", "S.A.", "B.V." or "N.V." are now matched.
- **With three or more gaps, the letter names one the posting requires of the candidate.** A gap from the posting's "Your profile" / "Ihr Profil" section now ranks ahead of one that appears only in the job's responsibilities. On the delivery posting, the letter now names the must-have SnapLogic instead of "Capacity management" (founder ruling D-2).
- **The letter no longer calls something "new to you" when your profile supports it but the check could not quote it.** Such a requirement is left out of the letter.
- **Your German CV keeps established business terms and the posting's own words.** The language check no longer translates terms like "Lean Management", "Key-User" or "Shopfloor-Board" ("Schlankes Management", "Hauptanwender"), and it keeps every term the posting itself uses. Genuinely English phrases are still translated. Measured on the delivery run's CV, n=5 per arm: the language check no longer flags these terms (gpt-6-luna 5 of 5 → 0 of 5), and the rewrite keeps all of them (0 of 5 → 5 of 5 on both models). English bullets and skills were still translated in every run.
- **The gap the letter names is the must-have the posting stresses most in its "Your profile" section.** How often a requirement is mentioned now counts only within that section, so a must-have that also appears in the responsibilities no longer jumps ahead of the others. On the delivery re-probe, the letter now names SnapLogic instead of "SLAs" (founder ruling D-6). With three or more gaps the letter still names exactly one.
- **Interview: picking a suggested answer that says "my profile does not yet document X" no longer records X as something you lack** (founder ruling G-3; ADR-064 / ADR-059 amended 2026-11-04). The answer turn now tells the profile reconciler which of its words were Applire's suggestion, and which concepts that suggestion named without claiming them. The reconciler's rule says the profile's silence is not a "no", and when the answer is only the suggested text, a deterministic check drops every denial of that turn; anything you type yourself is judged by the reconciler. A "no" you type yourself ("Mit Boomi habe ich nicht gearbeitet") is still recorded. Measured on a synthetic same-shape case: gpt-6-luna recorded every clause concept as a denial in 2 of 10 runs as built, 0 of 15 fixed; Claude Sonnet 5.5 0 of 10 before and after; typed denials kept 20 of 20. Measured as well: suggestion + an unrelated sentence 0/10; suggestion + 'mit keinem davon habe ich je gearbeitet' recorded as your own no, 10/10.
- **Taking back a "does not apply" no longer makes its wording count as profile evidence** (MD6-10). After "Ja, zurücknehmen", the withdrawn sentence ("…, aber zu X steht in meinem Profil noch nichts") and Applire's own question about it no longer back X anywhere: not as a related skill in the CV and letter instructions, not in the ATS check of unsupported keywords, and not in the pre-download profile comparison.
- **Health hub: one question for every suggested answer that was saved as "does not apply"** (founder rulings A-1, A-2). Profiles that already hold such entries get "Am {Datum} hast du im Interview eine vorgeschlagene Antwort gewählt. Diese Antwort sagte nur, dass in deinem Profil zu … noch nichts steht, nicht dass dir das fehlt. … Sollen wir das zurücknehmen?" **[Ja, zurücknehmen]** withdraws every entry of that answer at once; **[Doch, das fehlt mir]** keeps them, and the question is not asked again. The question is added on upgrade by database migration **0086**, and by any later profile change. A 'no' you gave again in a later answer is never offered for withdrawal. Inflected words (e.g. '…systemen' for '…systeme') and two more wordings are recognised.
- **Upgrade note:** Migration **0086** changes data only: it adds the question above to existing profiles and withdraws nothing. Downgrade removes the questions that are still open.

### Hazelnut build 5
- **A requirement your profile states in another language counts (ADR-100).** The gap analysis used to keep a requirement as a gap unless your profile spelled the posting's own term, so a German profile answering an English posting — or anything you had just explained in the interview in your own words — stayed "not in the profile". The analysis now judges what your profile means, in any language, and must quote the one profile entry that shows it; Applire checks that the quote really stands in your profile, and the review rounds check that it shows the requirement at the level the CV or letter claims. **Your match score can be higher than before for the same profile and posting** — it no longer depends on the language your profile is written in. What a requirement may NOT be claimed for now says why: you said you lack it, the analysis found nothing, or the evidence it named could not be found in your profile. The posting's own term must still appear word for word in the CV or letter where the job portal looks for it.
- **The Anthropic provider works with the current Claude models.** Claude Sonnet 5.5 refused every call from Applire (HTTP 400: the request carried a sampling `temperature`, a JSON "prefill" and a thinking switch the model no longer accepts). The provider now sends what each Claude model generation accepts; the default `ANTHROPIC_MODEL` is `claude-sonnet-5-5`. A long step such as merging an interview answer into your profile no longer fails on Sonnet 5.5 with a "streaming is required" error, and a request the model declines is reported as declined instead of returning an empty text.
- **A "no" counts in every language (ADR-100, #608).** When you tell Applire you do not have a skill, that statement is matched to the posting's requirement by meaning, not by spelling: a "no" given in German reaches an English, French or Chinese posting's requirement and shows as *denied* instead of an open gap — it is not asked again, never claimed, and the letter names it as a stated limit. Denials that already matched behave as before; no data migration.
- **The truthfulness check reads the quote the gap analysis found (ADR-100, #610).** A CV or letter sentence that names a requirement your gap analysis backed with a quote from your profile is judged against that quote first, so an English sentence backed by a German profile entry is no longer left *unverifiable*. The quote can only confirm a sentence, never accuse it; a figure, employer or level the quote does not hold still stays unconfirmed. A skill chip naming such a requirement is backed by the quote directly. Letters are checked with the job's requirement list too.
- **Agents see the backing quote (#788).** `analyze_gaps` returns, on every requirement that may be claimed, the verified profile quote it rests on; the agent guide explains how an agent gets a token on a fresh install.
- **The letter states how long you have used a tool only when your CV shows it (#784).** A duration like "over 12 years of Python" is now computed from the positions that name the tool, and stated only when the CV shows the tool under each of them. The letter no longer copies a span from a summary line.
- **Fewer false review findings on CVs and letters written in another language than your profile (ADR-100, #784, #786).** A language or certificate your profile states is no longer demanded again by the CV's final review; "claimed but not evidenced" no longer appears beside a bullet that does show the requirement in other words; a sentence stating your own limit ("no Kubernetes experience") no longer counts as a keyword you claimed.
- **An English CV translates German role titles (#786).** "Leiterin Labor-IT" becomes "Head of Laboratory IT" — the established equivalent, never an upgraded title. Employer, institution, degree, skill and product names stay as recorded.
- **Interview: open requirements follow your answers (#787).** After an answer that adds to your profile, the interview re-checks the answered topic's still-open requirements, so it no longer says "your example already shows X" while X still shows as open. A requirement moves up only on a quote found word for word in what you answered in this interview. A requirement your profile describes in another language than the posting is no longer flagged as a keyword without a story.
- **A "no" in the interview closes the topic.** When your answer says you have not done something, the interview does not ask a follow-up on the same topic. It no longer asks about the posting's own term for what you just said no to ("Copilots" after "no coding assistants"), and the summary lists that limit once.
- **Interview questions in German keep the field's own terms.** A follow-up question no longer turns "Cloud", "API", "MCP", "Copilot", a product name or your employer's name into invented German words ("Rechnerwolke"), and no longer drops the name. Only English phrases in a German sentence are translated.
- **The profile hub no longer asks "Ist das erreicht?" about work on your own running product or about building your team.** A line like "Building an open-source platform that automates …", when your profile shows the platform in use or in beta, is read as your ongoing work. "Build and develop the team through hiring …" is read as a duty. Goals and open mandates ("Establish … governance", "aiming for 60 %") are still asked.
- **Applire fixes what it can before you see the CV or letter (ADR-099).** Before delivery, a correction round moves a sentence to the role whose experience backs it and removes or narrows a claim your profile does not back, for the CV and now also for the letter. The review then checks the delivered document with the same check the round used, so a point that was fixed no longer shows up.
- **A CV still in two languages gets one more translation round** before delivery; whatever is left becomes one *Translate these passages* action.
- **Duplicate projects are merged by the writing loop**, like duplicate bullets: it is told about the pair and keeps one copy with every detail. Nothing is deleted by code.
- **The CV's page-length card always offers a choice.** When the target length cannot be reached, *Shorten* proposes the shortest length that can and says so. Keeping a letter's length closes its card.
- **Review texts for duplicates, near-identical skills and an unchecked work history now come in your language** instead of an English server sentence. A point without a translated text is no longer shown.
- **A line you said is not reached yet stays a goal in the new CV and letter** (only in the current writing pipeline): it is written as an aim or mandate, never as a result, and the review rounds that revise the draft keep it that way.
- **"Not checked" appears only where *Check now* or *Create a new version* can change it.** Notes that a re-check would only repeat are no longer shown as unchecked: terms checked only word for word in a two-language profile, a missing keyword list, an unset document language, and an open attribution.
- **The CV's page card can also shorten old roles.** When the CV is over its page target, *Shorten* may propose keeping only the title, employer and dates for roles that ended more than 15 years ago (oldest first; a pinned fact stays). This applies only to this CV; your profile is not changed, and nothing is shortened unless you choose it.
- **A letter sentence about the employer's own team is no longer questioned as your claim.** When the posting names its team or division ("our Developer Experience team", "Productivity Solutions Division (PSD)"), a letter sentence about that team no longer turns the team's name into an *Is this true?* point.
- **A letter sentence that states your own limit is no longer questioned.** When you write that you do not have something you told Applire you do not have ("IFS, BRC und direkte Lebensmittelproduktion kenne ich nicht"), the review no longer asks "Stimmt das?" about it, even when the posting's term is part of a longer word. A sentence that claims the denied thing still gets the remove-only note. The review also counts only the places where a term reads as your claim, not the employer sentences around it.
- **The CV's page card no longer offers to cut repeated industry lines.** The industry line is no longer printed on the CV, so that cut saved no space; the document-language check no longer reads that line either.
- **An English CV no longer gets German skill names copied back in.** An internal spelling check paired skills with the wrong profile names and had the last review round "restore" them, so a translated skill could come back in the profile's other language. Skill entries are now also part of the document-language check.
- **A task you confirmed as reached is written as done.** When you answer that a line like "Build in privacy by design …" is reached, the CV and letter now state it as done instead of copying the task wording. A skill that only a not-yet-reached goal backs is no longer listed as a skill, and two names of one skill are no longer joined into one entry with ";".
- **A line that already says it is a target is no longer flagged as a claimed result.** "… remains a target", "Aiming for …" or "Ziel: …" is read as a target, so the review no longer asks *Is this achieved?* about it; a line that states the figure as achieved still gets the question.
- **The cover letter no longer says what you "cannot substantiate".** A requirement you told Applire you lack is not mentioned when the letter already states what you do have for it; where the gap is named, it is one plain sentence with what you bring instead ("no X experience, but …").
- **The duplicate-bullets check no longer pairs two unrelated bullets only because both name the same skill** (for example "computer system validation").
- **A sentence in your cover letter that states what you have not done no longer gets a keyword card about that very thing.** "I have not built CI/CD pipelines or other DevOps capabilities" is your stated limit, not a claim; a sentence that does claim the term still gets its card.
- **A cover-letter claim is checked against the job it names.** A sentence opening with one of your employers is matched to that employer's evidence only; a fact from another position (or from a project with a similar word in its name) no longer counts as its proof.
- **The CV's final review settles more often.** A missing job keyword your profile supports is now asked for in the bullet that carries the evidence, not as a skills-list entry the skills check would remove again, which kept the review going in circles until its round limit.
- **A company figure from your profile stays with the work it belongs to.** When a position in your profile names the company's revenue or size alongside your work, the CV states it in that same sentence ("contributed to the company's €X revenue by rolling out …"), never as a separate line such as "Separately, the company reported …", and never under another position.
- **A figure that belongs to a different position is caught.** The truthfulness check now reads each CV bullet's figures against the position the bullet sits under; a figure your profile holds only under another position (even at the same company) is flagged and moved or removed, while a figure held under both positions stays.
- **Shortening a CV to its page limit no longer empties the skills section.** Skills your profile shows as evidence for the job (for example Python or Docker for a posting that asks for "developer tooling") count as relevant even when the posting does not spell them; only the least relevant skills are left out, only as many as the page needs, and at least eight always stay. The page card now lists what was left out automatically.
- **"CI/CD" and "continuous integration and delivery" count as the same skill** — in the truthfulness check, in *Check now* and when you confirm a skill — whichever of the two your profile uses. The same holds for a few other fixed abbreviations (MCP, LLM, RAG, NLP).
- **The place in the date line is a city, never a state or region.** A profile location like "Kassel, Hessen, Deutschland" dates the letter and CV "Kassel, …"; a location that names no city gives the date alone.
- **The CV's final review no longer asks for edits that undo each other.** It no longer asks to bring back a project whose role already describes it, and no longer asks to add skills to a list that is already full. When a role and its project hold the same work in your profile, the CV now states it once, in the project.
- **Fixed: a CV could be delivered empty.** When the last review round's correction came back without the CV's content, the CV was delivered with no summary, bullets or skills. Such a reply now counts as a failed correction, and the last complete version is delivered.
- **A role in your CV is never left showing only its project.** When a role and its project hold the same work, the CV states it once, in the project, but the role keeps everything else it did, and shortening the CV keeps at least one line of the role's own.
- **Your cover letter no longer pastes job-ad wording into your sentences.** When the posting asks for something your letter already shows ("technical leadership"), the review counts the evidence; it no longer asks for the posting's word to be added as a label such as "I provide technical leadership by …".
- **Your cover letter introduces each system or project once.** A later sentence about it, such as how it relates to something you have not done yet, refers back to it instead of introducing it again.
- **Your cover letter no longer lists what you have not done when the job does not ask for it.** A limit you recorded that this posting does not ask about stays out of the letter; the review no longer asks for a "no experience with …" sentence about it.
- **The CV's final review asks for fewer edits that undo each other on a full role.** When the review asks for a project under a role that is already at its line budget, it now says so, so the project replaces a line instead of being added; and shortening a role never removes its last line of its own while its project keeps lines.
- **Fixed: a project could appear twice in your CV, with one fact printed twice.** A project your profile ties to a role is now always shown under that role, so the review can no longer create a second copy of it; when two copies do meet, a fact they share is written once.
- **Fixed:** *Shorten* on the letter's page card failed every time. It now works and keeps your pinned facts: a shorter version that drops one is refused.
- **The review tab asks one question per point, and only about what you can act on (ADR-099).** Each open point is one card with one question and its answers: *Where does this belong?*, *Is this true?*, *Is this achieved?* (or *write it as a goal*), *Take it out?*. Craft notes, the cross-read between letter and CV and the old "other findings" groups are gone from the tab; agents still get them in the report. The headline counts exactly the points that need you, and the tab badge shows the same number.
- **A check that did not run says so (ADR-099).** *Not checked* with *Check now* (re-runs the checks on this version), or *Create a new version* for a check that only runs while writing. It is never shown as passed.
- **What Applire left out is listed (ADR-099).** One collapsed line names the passages the writing loop removed because your profile does not back them; a removed pinned fact opens it. *Actually, that's true — where?* adds your own words to your profile.
- **The letter's page length and signature are cards in its review (ADR-099).** *Keep* or *Shorten to one page*; *Add a signature in your profile* or *Without signature* (remembered — the hint does not come back). The CV's export footer no longer shows a signature hint. The CV's page card now also shows when the target cannot be reached, with the closest length.
- **Requirements nobody asked you about can be answered in place (ADR-099).** *Answer now* opens a short interview on exactly those requirements.
- **The CV and letter previews show where the PDF breaks pages** ("— Page 2 of 3 —").
- **Mixed-language passages get one action, *Translate these passages*,** which rewrites only those sentences and re-checks the document.
- **A profile conflict is answered with one tap on a clear choice (UAT-1).** The review opens on the item you clicked in the Health hub (U-2) and shows both values in full: *Keep current*, *Use the new one*, *Keep both – two different entries* and, for two points of one list, *Combine*. *Combine* proposes one sentence built only from the two points; nothing is saved until you confirm or edit it, and one *Undo* takes it back. If no such sentence passes the fact check, the option disappears instead of guessing. A typed answer still works; Applire says how it read it, asks at most once more, and then only the buttons remain.
- **You can merge two entries of your profile (U-11).** In work experience, volunteering, projects and education, drag one entry onto another (desktop) or use *Merge…* (any device, keyboard). A preview shows the merged entry, keeps the other title as a recognised name, and asks only what is open — which dates are right, and whether two points say the same thing. Nothing is saved before *Merge*; the banner afterwards offers one *Undo*. When the Health hub asks "Are A and B the same position?", *Yes, merge …* opens the same preview and *No, keep separate* stops the question.
- **The Health hub shows only what you can act on, each with its one action (ADR-099).** Internal consistency checks no longer appear there; the "missing sections" line appears only with its *Improve* action; an item a CV import did not carry over has its own *Add to profile* (or *Go to section*); a budget figure without a unit gets the unit chosen right on the card. A profile point worded as a goal ("reduce scrap below 2 % by 2019") is asked once: *Was it achieved?* — *Yes* records what came out as an achievement, *No* keeps it as a goal. The decisions notice on the gaps page links to the Health hub instead of opening a second review, and a recognised pair the hub asks about is not asked again in the import summary.
- **CV skill chips no longer leave a short row (U-10).** Modern Swiss, Tech Developer and Lebenslauf lay out skills as one list of chips that wraps evenly; a page break falls between whole rows.
- **A job with projects under it no longer leaves a page half empty (D-35).** A job with few bullets of its own but long projects under it used to stay in one piece, so it moved whole to the next page. Now it is kept in one piece only when the job and its projects are short together. Otherwise the page breaks inside it: the job title stays with its first bullets, and a project's name stays with its first bullet. The projects never start a page on their own: at least the job's last bullet moves with them, and when the job has at most two bullets of its own, its title and those bullets move with them. This applies in every CV template and in the preview's page breaks.
- **The line under a job shows only your figures, without labels.** Every CV template and the Word export now show team size and budget as one short line ("12 Personen · ca. 2 Mio. EUR") instead of "Teamgröße: 12 · Budget: … · Branche: …". The industry is no longer printed under a job, and a job without a team size or budget gets no line. Your profile keeps the industry.
- **Fixed: a job that ended no longer reads "– Present" when its end date is unknown.** If your profile marks a position as not current but has no end date, the CV (every template, the preview and the Word export) and My Profile now show the start date alone. "Present"/"heute" appears only for a current position, or when your profile does not say either way.

### Upgrade notes
- **Three data migrations run at start-up (0087, 0088, 0089), nothing to do.** 0087 marks roles, projects and volunteer entries whose end date has passed as no longer current; 0088 adds a Health-hub question for interview answers saved as "does not apply" in an older wording (like 0086, it withdraws nothing); 0089 settles stored disputes that only stated a role's end. Their downgrades change nothing.
- **Back up `.env` and `docker-compose.yml` with your volumes.** A restore on a new host needs the same `POSTGRES_PASSWORD` and `APPLIRE_SECRET_KEY`. `backup.sh` and `restore.sh` are now attached to each release, matching its images (`docs/SELF-HOSTING.md` §3).
- **New optional `APPLIRE_HTTP_PORT`** (default `80`): the host port Applire answers on, for a machine where port 80 is taken. Include the port in `APPLIRE_BASE_URL` when you change it.
- **`LOG_LEVEL` now reaches nginx** (meaning changed, default `INFO`): with `DEBUG`, nginx also logs full upstream error lines, which include the request's query string; otherwise only critical ones. If you keep your own `docker-compose.yml`, take the new `LOG_LEVEL` line of the `nginx` service.
- **The default `ANTHROPIC_MODEL` is `claude-sonnet-5-5`** (was `claude-sonnet-4-6`). Set it explicitly to keep the old model.
- **The `retention` service in `docker-compose.yml` has a new command.** Between its nightly runs it now runs `python -m applire.retention --stale-jobs` every 10 minutes, which marks a dead CV or letter generation as failed (#789). If you keep your own copy of `docker-compose.yml`, take the new `command:` line. With the old one everything keeps working; a dead generation just shows "Generating…" until the next nightly run.
- **A trusted-proxy range wider than `/16` (IPv4) or `/48` (IPv6) now stops the nginx container at start**, naming the entry, the same way a malformed value already did. Set `APPLIRE_TRUSTED_PROXY` to your proxy's address or a range of at most that width (Docker's `/16` bridge is fine). `0.0.0.0/0` let every client pick its own sign-in throttle identity.
- **Deleting another person's account needs an administrator session.** `DELETE /api/admin/users/{id}` with an `api` token now answers `403 forbidden`; delete people under Administration → People. Erasure cannot be undone, so a leaked token must not be able to run it.
- **`docker compose run mcp` waits for the backend to be healthy** (and starts it if it is not running), like the retention worker: the MCP server no longer opens a session against a database the backend has not finished migrating.
- **Accounts retired by the 24-month inactivity rule are now scrubbed like a deleted account:** the email becomes a placeholder (the person can be invited again with it), the password hash, single-sign-on binding and sign-in dates are cleared, and their sessions and tokens are revoked. Their data is handled by the existing profile and application rules, unchanged.
- **`.env.example` has a new last block, "Internal — no stability promise".** The variables in it (pipeline switches, review and truthfulness-check budgets, merge thresholds, score weights, the interview question caps) may change in any 1.x release; everything else in the file is covered by the 1.x promise in [docs/versioning.md](docs/versioning.md). No variable was renamed or removed.
- **The synchronous REST import endpoints are removed (#783, #789).** `POST /api/profile/upload` and `POST /api/profile/import` now answer `410 Gone` and point to `POST /api/profile/import-jobs`. That endpoint returns 202; poll `GET /api/profile/import-jobs/{import_id}` until the import is ready or failed. A LinkedIn export uses the same endpoint: a ZIP is detected automatically; a LinkedIn profile PDF or a JSON export (sent as a `.json` file) takes `?source=linkedin`. The web app and the MCP `import_cv` tool already use the new path. Only scripts that called the old REST endpoints directly need to change.

### Added
- **You can take back something you said does not apply to you (#783).** My Profile lists your denials with your own words and a "Take back" button that asks once before it acts; the Health hub asks when an imported CV names something you had ruled out. A taken-back denial stays in your profile's history.
- **My Profile shows what your last import combined (#783).** One question per combined pair ("Is A the same as B?") and the pairs that were kept apart; a role you hold alongside another at the same employer is shown with its own start date.
- **The 1.x stability promise and its CI check (#793, ADR-095).** [docs/versioning.md](docs/versioning.md) states what stays stable across 1.x — upgrades, configuration, the MCP tool surface, migrations — and what does not. `tests/contract/contract.json` records the promised surface; a CI test fails on a removed or renamed tool, parameter, variable or migration, on an optional parameter made required, and on a stale snapshot (`python3 scripts/generate_contract_snapshot.py` records additions). Every settings-registry entry now has a stability tier.
- **`:1` image tags (#785).** A non-prerelease release also moves `ghcr.io/applire/applire-{backend,frontend,nginx}:<major>`, so pinning `:1` gets every 1.x update and never a 2.0.
- **`SECURITY.md`** names the supported versions from 1.0 on: the latest 1.x minor only.
- **Applire is ready for the official MCP Registry and Glama (US371, #791).** The repository carries the registry entry (`server.json`, name `io.github.Applire/applire`) and the backend image carries the label the registry checks; from the 1.0.0 release on, every release that moves `:latest` publishes the entry automatically. The entry says plainly that the server needs a running Applire instance and your agent token. A separate image under `glama/` lets catalog sites start the server and list its tools without any real data: it brings its own throwaway database and mints a one-time token inside the container.
- **Agents can answer the profile questions Applire parked (#788).** Questions Applire would not guess on its own — "is this the same role?", two values for one fact, two skill names for one skill — waited for you in the Health hub, and an agent could see them but not answer them. `run_interview` without a job starts the same review the Health hub's *Resolve* button opens; your agent relays the option you choose.
- **Agents can read the CV they generated (#788).** `get_cv_status` now returns the CV's text once it is ready, with your own section edits applied, as `get_cover_letter_status` already did for the letter. Both texts are marked for the agent as a generated document that may repeat posting text.
- **A job analysis says whether its review finished (#787).** The analysis result now carries `review`: `pass`, `fail` (findings still open) or `not_applicable` (no verdict was obtained, for example when the reviewer call failed). Until now an analysis whose review failed looked exactly like a clean one.
- **Your notice period is part of your profile (#787).** My Profile has a field for your notice period or earliest start date, shown with the date you last recorded it ("Stand: …"). It is saved once and used for every letter. The API reports when it is missing or older than 90 days (`availability_reminder` on `GET /api/profile`), and a reminder you close stays closed on all your devices until the value changes or another 90 days pass. Edit it with `PUT /api/profile/availability`.
- **A second CV no longer adds the same point again in other words (#783).** When you import a second source (for example LinkedIn and then your CV), a bullet that says what a bullet already in your profile says for the same role is not added. The import summary lists these under "Already in your profile (worded differently)", next to the bullet they repeat, and "Add anyway" adds one. Nothing is deleted. On recorded imports, all 17 repeated bullets were held back and every bullet with a new fact was added.
- **Certificates and education entries can be edited in the CV's Edit tab (#789).** Each entry opens as single-line fields (name, issuer, dates; degree, field, institution, dates) instead of free text, and *Take it off this CV* removes it from this CV only — your profile keeps it, and *Put it back* restores it. The review card's *take it out* removes such an entry whole, without a rewrite. CVs generated before this update get the entries on first open.
- **The letter's *Actions* tab shows the facts you pinned for this application (#786)**, with whether each one made it into the CV and the letter — the same panel the CV's *Actions* tab has.
- **Leaving the letter editor with an unsaved change offers *Save and switch* (#789)**, as the CV editor does; *Discard* and *Keep editing* stay.

### Fixed
- **An AI reply with a note after its answer is no longer thrown away (R2-13, #785).** Some models add a sentence after the JSON answer ("Note: I kept the existing entry …"). Applire read the whole reply as JSON, failed on the extra text, and lost the step's result — on one instance, an interview answer. Every provider now reads the first JSON answer and ignores text after it. A reply that holds a second answer after the first still counts as a failure, so half an answer is never kept unseen. With `LLM_DEBUG_LOG=true`, the debug log now keeps the raw reply of a failed read (it kept nothing before). Over MCP, `send_message`, `resolve_gap` and `import_cv` say when an answer or import was not saved, and that a retry is safe.
- **A CV or letter whose generation died no longer says "Generating…" for a day (#789).** If the backend restarted mid-generation, the document stayed "Generating…" until the nightly clean-up, and the clean-up's 10-minute limit was shorter than the slowest generations we measured. The `retention` service now checks every 10 minutes and marks a generation older than 31 minutes as failed (three times the slowest measured, about 10 minutes); the page then offers to generate it again.
- **The version notice no longer says "seit 1.0.0" on a build before 1.0.0 (#785).** A setting that a later release brings reads "ab 1.0.0" / "from 1.0.0"; one already reached keeps "seit" / "since". [docs/versioning.md](docs/versioning.md) explains why an `:edge` image never shows the notice.
- **An answer, note or CV that could not be processed is no longer reported as having nothing new (#783).** After one retry, Applire now says it was not saved and that nothing was changed, so you can send it again.
- **"Not the same" now also takes back the evidence a wrong match moved (#783),** and a technical skill once combined with a personal one is asked about in the Health hub.
- **Smaller profile fixes (#783, #789):** a conflict whose two values state different figures is marked for your review; a large import lists the pairs it recognised; a name stored in capitals is shown in normal case; confirmation questions in the Health hub follow your interface language; interview answers no longer write CV bullets in the first person or a skill named after the question's wording.
- **A review step that did not run is no longer silent (#786).** When the AI provider timed out or answered unreadably during the language check, the draft check or the final check, the document used to arrive as if fully checked. The review now says which check did not run and offers a new version; agents see the same record as `review_degradation` on `get_cv_status` / `get_cover_letter_status` (migration 0084).
- **The review headline no longer reads "done" while points are open (#789).** With nothing uncovered in the document, the headline now counts the points that need your decision before sending; "Nothing is made up" moves to the line below. The phone's review button shows that count instead of the number of passed checks.
- **Closing the phone's fine-tune sheet asks before an unsaved edit is lost (#789).**
- **A stated qualification your profile never names is flagged (E-2).** A degree, professional title or certification the document ascribes to you that no profile entry names now reads as not covered, on the review surface and in `audit_document`.
- ***Show me where* finds every place the check found (#789)**, including a word inside a compound ("Ärzte" in "Ärzteteam").
- **Explanations under truthfulness findings are shown in your interface language (#790).**
- **A fresh install's ops health no longer reads degraded on day one (#785)** for a backup or a retention run that is not due yet: they show `ok` with the date the first one is due. A provider that refuses the key is still reported down.
- **One failing retention rule no longer skips every later one (#785).** Each rule runs on its own; a failure is logged by rule name, listed in the run's `failed_rules`, and the run is reported as failed.
- **Single-sign-on re-authentication works with Authelia (#785).** Self-deletion and unlinking no longer send `max_age=0`, on which Authelia looped forever; freshness is still checked by Applire against `auth_time`.
- **Pre-0.43 flows show their step on the application card (#789).** Migration 0083 attaches a flow that existed before the 0.43 upgrade to the card the upgrade created for it.
- **`/health` reports the version of the code that runs (#785)** even when a source checkout carries stale package metadata.
- **A cover letter no longer invents when you could start (#784).** Letters stated a notice period or a start date ("Meine Kündigungsfrist ermöglicht einen reibungslosen Übergang", "available to start immediately") although you never gave one — on the small model in 34 of 41 letters. The letter now mentions availability only when you gave it: in the cover letter form ("Notice period / earliest start"), or once in your profile, from where the form fills it in; otherwise a check sends any such sentence back to the review loop, and the reviewer no longer asks for it. v2 pipeline (the default).
- **A typo in a standard number is caught before delivery (#786).** When the CV or letter names a standard or regulation number your profile never states — for example "ISO 4501" for your "ISO 45001" — the review loop is told which number your profile does state and fixes it; if it cannot, the open finding is shown before download. v2 pipeline.
- **A budget line keeps its magnitude when it is translated (#786).** The check that a translated budget line kept its figures now also compares the magnitude word, so "€2M" can no longer become "2 Mrd."; the stored line is shown instead.
- **A strength you named while answering "no" in the interview counts for the CV too (#783).** When you said, for example, "no PSD2 licence work, but I set up least-privilege IAM on AWS", the letter already used the second half; the CV review no longer treats it as unsupported. What you said you lack is still never claimed. v2 pipeline.
- **A skill you only list is named, not narrated (#787).** A job requirement backed only by your skills list (a skill, certification, degree or language with no sentence of yours behind it) may appear in the CV's skills line or a list of tools, never as a responsibility or result you did not describe. A skill you described in a sentence is not affected. v2 pipeline.
- **Certificate dates keep the precision you gave (#783).** A certificate listed as "2010" showed as "01/2010" on the CV. It now shows "2010", and a month you did give stays. Publication dates work the same way. Entries saved before this release keep their stored date.
- **The interview no longer offers answer starters that deny what your CV states, or that read as instructions (#787).** Some suggested answers denied experience your profile shows, for example "no experience with production responsibility" for a production manager. Others ended in an instruction ("…; please add the period and the result") or a promise ("I can describe this in more detail"), and selecting one put that text into your answer. Suggested answers are now written in your own voice (instruction-shaped suggestions 20 → 0 on recorded interviews). An exploratory question no longer offers a one-click "no experience" answer at all. If you lack something, say so in your own words. Questions that confirm something your profile suggests keep that option.
- **The interview records what you said, once (#783).**
  - An answer that repeats a fact your profile already holds no longer adds the same bullet again in other words. Measured: 39 → 17 repeats on recorded interviews.
  - A measured figure such as LTIF or OEE is no longer added to your skills; it stays in the bullet that states it.
  - "Beyond the cosmetics packaging at A, I have no experience in the packaging industry" is now recorded with its exception, not as a flat "no packaging industry".
- **Retrying the same answer no longer asks the same confirmation twice (#788).**
- **A bullet the profile update could not place is now listed as not applied (#783),** instead of disappearing without a trace.
- **The job analysis no longer turns a company's size or an app's user count into a team-size requirement.** A posting's "220 employees", "an app with 800,000 users", "two teams" or the salary it offers could appear as a leadership span or budget you supposedly need. The analysis now counts only the people and money the role itself is responsible for. On five test postings, wrong entries fell from 3 in 20 analyses to 0 in 30, and every real team-size requirement was kept.
- **One job-posting field reached agents unmarked.** The seniority level the analysis reads from the posting is now marked as posting text, like the other fields.
- **The review headline names a check that did not answer (#789).** When a CV's or letter's cross-document check failed or did not run, the headline used to read "findings below don't stand in the way" — even with nothing below. It now says which check is missing and asks you to look at that part yourself before sending.
- **Fewer false "not backed" verdicts on standards (#790).** "ISO 9001/45001", "ISO 9001:2015", "IATF 16949", "VDA 6.3", "ISO/TS 16949" and lower-case "iso 9001" are read as standards, so their digits are no longer flagged as unbacked numbers, and a standard the profile never names is caught in these spellings too.
- **A sentence naming two employers is checked clause by clause (#790).** "At A I built X, and at B I designed Y" no longer flags the B half as belonging to the wrong employer.
- **Stated durations are read in more forms (#790).** "twenty-two years", "6-8 Jahre", "7 Jahre und 6 Monate" and "J." are understood; "seit 2004" is checked as a start year against your earliest dated role, never as a duration to today.
- **An honest limit is recognised by whole words (#790).** A sentence that only contains a limit word inside another word, a "not only … but" sentence, or a figure change ("von 8,2 auf 3,1 gesenkt") is checked against your profile instead of being skipped as a limit.
- **A list of skills is no longer backed by a two-letter fragment (#790).** "IT" inside "scikit-learn" no longer backs "research IT teams"; articles and prepositions in a list never count against it.
- **Plural and verb forms count as the same term (#783, #787).** The keyword and profile checks treat "Zertifizierung"/"zertifiziert", "Produktion"/"produziert", German noun plurals and English "-y/-ies" as one term.
- **"SAP PP/MM" is understood as SAP PP and SAP MM (#797).** A slash list in your document or your profile is read part by part, so a CV that says "SAP PP/MM" is no longer flagged as "nothing in your profile backs this" when your profile names SAP PP and SAP MM. Every part must be in your profile. Several wordings in one review card are now quoted the German way in German („SAP PP“, „SAP MM“).
- **"Stimmt, in mein Profil aufnehmen" closes a finding your profile already holds, in one click (#797).** The review no longer asks "Wo hast du das gemacht?" when your profile already states the wording: it closes the finding, names the profile line that holds it ("Dein Profil sagt: …"), and says when the word check still does not find it word for word. If the matching skill was still unconfirmed, the click confirms it. Only when your profile does not hold it is the question asked.
- **A term your profile may state in another language is no longer called unbacked (#790).** When your profile is (partly) written in the other language, a keyword or skill with no word-for-word match is listed under "Weitere Hinweise" as not checked across languages, instead of "Nichts in deinem Profil belegt das". No AI call is made for this. The row says only that these terms were not checked across languages; it no longer claims your profile states them. A term you said you never used stays flagged in red, whatever language the document is in.
- **Editing a CV's introduction no longer changes your profile summary (#783).** The introduction is written for one posting; saving it now changes this CV only, so text written for one job can no longer back the next document.
- **The agent door's audit grades exactly like generation does (#790).** `audit_document` no longer runs the extra AI check that graded true claims (for example a degree the profile states verbatim) as "inflated" and gave different answers to the same input.
- **The interview's completion screen shows your real profile completeness (#789).** Ending the interview with "Ich bin fertig" showed "0 % Profilvollständigkeit" while the profile stood at 94 %; the done path now reads the profile. "Aktualisiertes Profil anzeigen" opens your profile (it was a dead link).
- **A sidebar click no longer drops an unsaved edit (#789).** The sidebar, the phone menu and the account menu now ask first, like links, the tab strip and the back button already did, while a CV section or the letter has an unsaved draft.
- **"Dazu sage ich gleich mehr" is no longer recorded as something you lack.** When an interview answer put a topic off to a later question ("more on OEE when we get to the MES"), the profile could record it as a denial, and the CV and letter then left out the result you gave in that later answer. Such an answer now records no limit. On the recorded interview turn: 15 of 30 replays → 0 of 10.
- **The review no longer offers to add to your profile something you said you lack.** When a flagged term in your CV or letter falls under a limit you stated yourself (for example "Lebensmittelkunden" under "nie direkt für Lebensmittelkunden produziert"), the card shows that limit instead of "Stimmt, in mein Profil aufnehmen", and the server refuses the profile write for it. "Nimm es für mich heraus" and "Ich bearbeite es selbst" stay.
- **A skill you have not confirmed, or one you took back, no longer backs your CV or letter.** A skill the interview added as unconfirmed, or one you marked as not yours, made a matching skill in your document read as backed in the truthfulness check and kept it out of the keyword findings. Both checks now ignore such entries, so the term is flagged; for an unconfirmed skill, "Stimmt, in mein Profil aufnehmen" confirms it in one click.
- **A phrase your profile states with a different adjective ending counts as stated (#797).** "industrieller Mittelstand" in your CV now matches "im industriellen Mittelstand" in your profile, so the review no longer flags it, and "Stimmt, in mein Profil aufnehmen" closes such a finding in one click instead of asking where you did it.
- **An import of a very long CV says how much of it was read.** A file longer than one import reads (about 25,000 characters) was cut without notice and reported as fully imported. The import result now says "Nur die ersten ≈ N % Deiner Datei wurden gelesen – prüfe, ob alle Stationen übernommen sind.", and the import result's new `source_truncated` field and the agent channel's `import_cv` reply give the characters read out of the total.
- **Dates follow your interface language, not the browser's (#789).** A German interface in an English-language browser showed "Version vom 10/21/2026" or "Gespeichert bis 12/22/2026"; every date on the dashboard, the application page, the CV and letter pages, My Profile and My Documents now reads "21.10.2026" in German and "21/10/2026" in English.
- **My Documents lists a cover letter that has no CV (#789).** A letter whose CV was deleted, or that was written on its own, had no row; it now has its own row that opens the letter, and "Dokumente gesamt" counts every document (a CV with its letter is two). `GET /api/documents` adds `kind` to each item (`cv_id` is empty on a letter row) and `documents_total`.
- **A CV that failed because the AI provider was unreachable says so (#789).** The application page and the CV progress screen showed "Generation failed."; they now say the provider could not be reached and to try again in a moment. The administration overview names this reason, and an import whose merge into the profile failed, in words instead of an error code.
- **On a phone, the first-run steps show how long uploading and reading the gaps take (#789),** as the desktop already did; and the dashboard card's "Lebenslauf + Anschreiben bereit" no longer breaks over two lines.
- **A letter names a gap you stated only where it matters and comes with what you bring instead (#784).** A limit you named in the interview is written into the letter only when the posting lists that point as a requirement, in one sentence with the strength that carries over; a nice-to-have ("IFS/BRC von Vorteil") or a term the posting merely mentions is no longer admitted, and a limit with nothing to set against it is left out. In replays of recorded letters the unrequested admission fell from 5 in 5 to 2 in 8.
- **The executive letter's header shows your role line, like its CV (#784).**
- **A letter takes its colour the way its CV does (#784):** the CV's own colour, else the company's, else your default. A letter whose CV had its own colour could fail to render.
- **A qualification recorded both as a certificate and as education is printed once (#786).**
- **The executive CV's name no longer touches the edge of its header band in print (#786).**
- **On the Tech developer templates a signature stays readable (#789)**: it sits on a light backing plate.
- **The letter's last, unreviewed correction is checked for its structure (#784)** and is not applied when it would break the letter.
- **A point the review asked you to add is no longer flagged as a repeat (#786)**, and saving a change from a review finding runs the review once instead of twice.
- **The CV keeps the scale facts you confirmed, a deputy role included, and its summary reads as noun phrases (#786).** The review's "missing" finding names the profile wording that already covers the term.
- **The page-count card says why cutting is no longer possible (#789)** once the CV changed after the proposal.

### Changed
- **The interview's summary shows what was added, once (#783).** At the end of an interview you see a short summary per section (new points per role, skills, certificates, limits you named) and the most important additions first; the full list is one click away. Before, every change of every interview was listed, long lines were cut off, and one fact could appear twice.
- **A skill level is recorded only when your source states one (#783).** An imported or interview skill without a stated level is stored with no level, and the profile shows "not stated" instead of an invented "intermediate". Levels you gave stay as they are.
- **Confirming a skill in the interview no longer uses up a question (#787).** Confirmations such as "is 'SAP PP' the same as SAP?" are not counted against the interview's question budget, and the question count in the header is the one the server counts.
- **The "decisions" card on My Profile says where its questions came from (#789).** It names an import, your answers, or both; and "keep both" is offered only where two entries can really coexist.
- **First contact is re-cut (#789).** A person without a profile is welcomed on `/` and on `/dashboard` with the five steps of a first application and how long each takes, before the upload. The gaps page puts the decision first: one match card with a single requirement bar (shown · likely · open of N, counted from the analysis' requirement ledger) and the two choices — interview or CV now — under it; the profile summary is one line, open requirements are drawn as open questions in blue instead of red, a posting term the match does not count (e.g. a tool named in passing) is shown neutrally as a term from the posting instead of as an open requirement, and each topic labels its sentence as what the role expects. The interview opens with a short intro (why, how long, how to stop, that a no is recorded as a no), its header counts open requirements the same way the gaps page does and updates after every answer, and its side ring is labelled as the match with the job. Also: the processing steps say "reading" instead of "uploading", setup ends on a choice between inviting people and starting, the sidebar entry reads "Lebenslauf oder Stelle hinzufügen", all-caps CV names show in normal casing in the shell and greeting, and the flow pages have a main landmark.
- **Install docs (README, `docs/SELF-HOSTING.md`; #785).** Prerequisites now state disk and RAM; the installation names `GET /health` as the "it is up" check, shows the three `.env` lines the provider step needs, gives the one-line setup-code command, and says what the first screens look like; the `/api/profile` example now works on a fresh instance; the MCP section says where the `mcp` compose service comes from and how to copy the shown-once agent token whole.
- **A promotion stays a promotion in your profile (#783).** A LinkedIn export that lists "Senior Designer 2014–2015" and "Art Director 2016–2018" at one employer now becomes two entries, not one "Art Director 2014–2018" with the earlier title tucked away. Your CV no longer claims the senior title for the whole time. A CV line such as "Senior Designer → Art Director, 2014–2018" keeps that wording. When your profile already holds such a line and an import brings the dated positions, Applire asks whether they are separate positions or part of the one you have.
- **An import whose automatic check could not run is held until you confirm it (#783).** If the check of the data taken from your CV fails (for example on a provider timeout), nothing is added to your profile until you confirm. The import shows *This import wasn't checked* with *Merge anyway* and *Discard*. Every import's record also notes whether its check ran.
- **The upload screens say what this instance can read (#789).** If no text recognition is set up, the upload areas no longer offer images. A failed image upload says why, and a file over 10 MB is refused with that reason. Uploads were already capped at 10 MB through the proxy, and the server now enforces the same limit.
- **The agent guide is updated (version 2026-10-20).** It now says that `ready` means delivered, not checked, and how to read the `terminal-review` result. It explains that calling tools directly does not move the flow, that an empty profile answers `get_profile` with "not found", and that a letter sentence with a figure should name its employer.
- **The token dialog shows a command that works on every install (#788).** The MCP snippet now starts the agent inside your running backend (`docker compose exec … backend python -m applire.mcp`). The old `run … mcp` form failed when your compose file had no `mcp` service.
- **The agent door's `audit_document` grades a document exactly like generation does.** It no longer runs the extra model check that could grade true claims as inflated, so one document carries one report whichever way you ask.
- **Install docs (README, `docs/SELF-HOSTING.md`; #785).** Prerequisites now state disk and RAM; the installation names `GET /health` as the "it is up" check, shows the three `.env` lines the provider step needs, gives the one-line setup-code command, and says what the first screens look like; the `/api/profile` example now works on a fresh instance; the MCP section says where the `mcp` compose service comes from and how to copy the shown-once agent token whole.
- **Pending profile decisions on the gaps page are one notice, not a stack (#789).** One notice instead of one identical popup per decision; after it hides, a small "N Entscheidungen offen" entry point stays. On a phone it sits as a row at the top of the bottom action bar and no longer covers the page.
- **"Lebenslauf erstellen" says what skipping the interview costs (#789).** One line under the button while open points remain; the stepper no longer marks a skipped interview as done.
- **The "Job Matches" page (`/match`) is removed (#789).** It had no menu entry and its only button lost the job you picked. Start an application from the dashboard instead. `GET /api/jobs/match` is unchanged.
- **The English interface spells "analyze" consistently (#789).**

## [0.44.0-beta] – 2026-10-19 (Hazelnut build 1)

### Upgrade notes
No action required. Three new optional settings (commented in `env.example`):
- **`CV_PIPELINE`** — default `v2` (new). The model writes the CV and code only checks it. `v1` keeps the 0.43 pipeline.
- **`LETTER_PIPELINE`** — default `v2` (new). The same for the cover letter. `v1` keeps the 0.43 pipeline.
- **`PROMPT_CONTEXT`** — default `c` (new), v2 pipelines only. It adds a short pipeline context and a reasoning field to every generation and review prompt. `off` sends the prompts without it; `a` / `b` are measurement arms. Under `v1` it has no effect.

### Added
- **Choose how your photo is framed (#781).** Uploading a photo now opens *Choose the framing*: drag the photo and zoom until your face sits in the frame; a dashed circle shows what the round templates show, and two small previews show the round and the portrait result. *Adjust framing* next to *Replace* re-opens it for the photo you already have. Your photo is stored as you uploaded it; only the framing is saved, and every CV template and the Word export use it, so you can re-frame at any time without uploading again. A new upload starts unframed.
- **The interview tells you when an answer was not recorded (#763).** When an answer stated something and nothing reached your profile, the interview now shows it under your answer, before the next question: *Nothing was recorded from what you said — say it again in one sentence, or enter it in your profile*, or, when that is why, *That is already in your profile, as stated* / *Your question arrived — nothing was changed for it*. Until now only the profile's Health panel said so. The same line appears on the gap page: after *Tell the story* or a gap question, an answer that saved nothing no longer reads *Story added*. Answering a confirmation question in your own words, instead of picking an option, gets it too. Agents receive the same `no_write_receipt` from `send_message`.
- **Health hub: a skill duration you never stated (#764).** A profile could hold a skill duration marked as your own words although Applire had calculated it from your role dates. An import before 0.43 could relabel it that way. The Health hub now names such a duration, for example "SAP CO: 8 years is marked as something you said, but nothing you wrote or told us states it". *Recalculate from role dates* then fixes it in one click, and your cover letter states it as an approximate figure from then on. A figure the role dates would raise is never flagged. Agents see the same item in `get_profile_health`.
- **Cover letter pipeline v2 (`LETTER_PIPELINE`, the default since this release — see *Changed*; ADR-094 clause L, #779, #773).** The model writes the letter and code only checks it: the writer is told the document language in its first line (a weak model wrote 17 of 18 English letters in German), the sender's name, address, phone and email come from your profile instead of the model, and the steps that used to delete or insert sentences after the last review — the figure floor, the invented-limit cut, the salutation and sign-off fixes, the extra length passes — now report what they find to the review loop and on the letter's report instead. A letter not written in its language shows the same red language row the CV has in the pre-download review. Your recorded alternate names for employers, titles, institutions and degrees reach the writer so it can use the form that fits the letter's language (#709, #716). Not yet the default; the v1 letter is unchanged.
- **CV pipeline v2 (`CV_PIPELINE`, the default since this release — see *Changed*; E068, ADR-094; #773–#777, #767; the CV half of #709/#716).** With `CV_PIPELINE=v2` the CV writer also writes the role's industry line, the field of study and the language levels in the document's language, and picks a job title, employer, institution or degree from the names your own documents recorded (so an English CV can show "Working Student" where your German CV said "Werkstudent"). Nothing changes the CV's text after the last review any more: the former clean-up steps report what they found into the review loop instead of editing. The model sees short ids instead of internal identifiers, and the writer's answer follows a JSON schema when `LLM_STRUCTURED_OUTPUT=auto`. The default stays `v1` until the quality bench shows v2 better.
- **On the v2 pipelines, every CV and letter prompt now carries the pipeline context and a reasoning field (E068 US370, `PROMPT_CONTEXT`, default `c`, v2 pipelines only).** Under `CV_PIPELINE=v2` (CV, job analysis and gap calls) and `LETTER_PIPELINE=v2` (letter calls) each generation and review call starts with a short preamble: what Applire does, that a truthful strong document wins and an invented claim fails in the interview, the pipeline with *you are here*, and what happens to its output next. The model's JSON reply also begins with an `analysis` field in which it works out the task before writing; the field is removed before anything is stored, reviewed, shown or delivered, so it never reaches a document. Measured on the quality bench with the v2 pipelines (2026-10-17, 14 cells): on gpt-5.6-luna, mixed-language text fell from 21 to 0 per 100 documents and letters over their page budget from 43 % to 14 %, confirmed by the Sonnet judge, with no class worse; on ministral-8b no class improved and one letter reply in 14 broke its JSON — that reply is now repaired or the call retried once without the field, so it no longer fails the letter. The letter condense keeps the preamble but not the analysis field (its job is to keep the letter's structure); a condense or corrector reply that comes back without a proper letter body is no longer stored — the condense keeps the current letter and the review loop keeps its last good draft, on v1 and v2 alike. Under `CV_PIPELINE=v1` / `LETTER_PIPELINE=v1` every prompt is unchanged. Set `PROMPT_CONTEXT=off` if a small local model keeps returning broken JSON.

### Changed
- **v2 generation pipeline is now the default (CV + letter, with the analysis-field context), v1 available via `CV_PIPELINE=v1` / `LETTER_PIPELINE=v1`** (E068 US368, founder ruling 2026-10-18). Measured on the quality bench against 0.43 (2026-10-18, 14 cases, Sonnet judge): mixed-language text fell from 66 to 12 per 100 documents on gpt-5.6-luna and from 409 to 95 on ministral-8b; on ministral-8b no generation failed any more (24 of 100 runs did on 0.43); letters fit their one page on gpt-5.6-luna (1 % over before, 0 % now). Duplicates and upselling did not improve on either model, and none of the measured classes got significantly worse. **Watch item, stated plainly:** on the small model (ministral-8b) upselling — a claim stated stronger than your profile backs it — trends up, +58 per 100 documents (95 % interval −7 to +113, so not proven either way; +70 in the CV). The truthfulness checks that catch an unbacked claim are unchanged, and it is re-measured before v1 is removed. If you run a small local model and see claims stated more strongly than your profile, set `PROMPT_CONTEXT=off` or `CV_PIPELINE=v1` / `LETTER_PIPELINE=v1`.
- **Photo uploads are checked to be the image type they claim to be** (JPEG, PNG or WebP) and within a size bound before they are stored.
- **Job analysis and reconcile prompts, measured (#765, #766).** The reconcile response schema sends one plain line per operation instead of developer docstrings (schema 11.8k → 8.1k chars, no change on the measured models). The job-description analysis keeps the posting's own wording for language requirements (no invented CEFR levels), asks only for KldB codes the lookup holds, and its correction rounds are told the posting's language. Before/after rows: `tests/files/model_matrix/results/2026-10-16/`.

### Fixed
- **Truthfulness check: a standard you never mentioned is no longer "backed" (#701).** Before this fix, a CV bullet or letter sentence naming a standard such as "ISO 45001" that your profile never mentions could still be graded *backed* when the same sentence also carried a true figure. It is now *unbacked*, and the reason names the standard. A standard named in your own "no experience with …" statement is not counted. Measured on 1,219 earlier documents: 3 claims change, each a mistyped version of the profile's own "ISO 45001".
- **Interview: "I can't give more detail" is no longer stored as a denial.** An interview answer that ended with a sentence such as "I can't name a concrete figure for that" could be saved as if you had denied experience with the topic, and your cover letter could then treat it as a gap. Only a named skill, tool, standard, certification, language, industry or responsibility you say you lack is recorded as a denial now. Measured on the captured calls with no earlier false denials in the profile: such denials fell to 1 in 15 calls on both tested models (from 15 and 6 in 15), and no real denial or stated fact was lost. Rows already saved stay as they are.

- **Cover letter: no more admissions, no keyword list at the end.** A letter could repeat an interview answer that only held back detail ("I can't name a concrete example") as if it were a shortcoming, write "limits my experience with …" for a requirement you never said you lack, and end with a list of every skill from the posting. Now a sentence that only holds back detail is never written into the letter; the letter states a lack only when you recorded it yourself and the posting asks for it; and the closing is a short call to action. Measured on the delivery case (6 replays): admissions 0 of 6, keyword-list closings 4 of 6 → 0 of 6.
- **Interview: taking part in something is no longer recorded as the skill the question asked about.** Answering a question about investment planning with "I took part in the MES project, from selection to rollout" could add *Investitionsplanung* to your skills, and the CV and letter then claimed it. Only your answer confirms a skill now, never the question. Measured on the captured call: 5 of 5 → 0 of 5, with every genuine skill still confirmed (55 of 55).
- **CV and letter: a figure the gap analysis paraphrased no longer reaches your documents.** The analysis's one-line summary of a requirement ("14 years of leadership experience in production" where your profile says 14 years in discrete manufacturing) was handed to the correction rounds as if it were your profile. It is now marked as a summary, and figures come only from your profile. Measured: 2 of 4 → 0 of 5 in the CV correction, 3 of 3 → 0 of 8 in the letter review; real profile figures kept.

## [0.43.0-beta] – 2026-10-14 (Strawberry)

Applire Community now has **built-in accounts**: several people can share one instance, each with their own vault, and nobody sees another person's data. Sign-in is always on. **Read the Upgrade notes below before you pull** — the first start after the upgrade stops at a setup screen.

### Added
- **Accounts and sign-in (ADR-091).** Local email + password accounts (passwords hashed with scrypt, 12–256 characters), server-side sessions in an `HttpOnly` cookie (14 days idle, 90 days absolute), and a delay-only login throttle that treats known and unknown emails alike. Two roles: `admin` and `user`. There is no user cap in Community.
- **First-run setup.** An instance with no account yet prints a one-time **setup code** in the backend log at every start and shows `/setup`. Entering the code plus an email and a password turns the existing single-user data into the first administrator in place — same account row, nothing moves. `docker compose exec backend python -m applire.admin create-admin --email you@example.org` does the same from the server. A new code is generated at every start until the instance is claimed.
- **Administration area.** Admins create or invite people (a single-use link, valid 7 days), change roles, disable, re-invite, issue a password-reset link (valid 1 hour), revoke all of a person's tokens, and delete an account. The people list shows email, role, status, last sign-in, number of applications, storage and AI usage over the last 30 days — never profile content or documents. Every administrative action writes an audit row (who, what, when, target; no IP address), kept `AUDIT_LOG_RETENTION_DAYS` days (730 by default; `0` keeps them forever).
- **Optional single sign-on (OIDC, US323).** Set `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` and `APPLIRE_BASE_URL` to add a "Sign in with …" button for any OIDC provider (code flow + PKCE). The issuer must be `https` (only `localhost` may use `http`). An OIDC sign-in binds only to an invited, still-pending account whose email the provider reports as verified; existing accounts link it from Settings. See `docs/SELF-HOSTING.md`.
- **Optional outgoing mail.** With `SMTP_HOST` set, invitations and "forgot password" go out by mail. Without it, the administrator hands over the invite or reset link. `python -m applire.admin reset-password --email …` resets a password from the server.
- **Personal tokens.** Each person creates and revokes **agent tokens** (for the MCP stdio server) and **API tokens** (a bearer token for scripts against the REST API) under Settings. Tokens are stored hashed, shown once, and checked on every call. Admins can also create **monitoring tokens** that may read `GET /api/ops/health` only.
- **Self-service account deletion.** Settings → delete account (password, or a fresh sign-in with your identity provider) erases the person's data, keeps everyone else's, and is refused for the last administrator.
- **Document links for agents are signed.** The `html_url` / `pdf_url` / `docx_url` an MCP agent receives are signed, expire after 60 minutes and stop working when the agent token is revoked.
- **Per-person AI usage.** Every model call is attributed to the person who triggered it; the people list shows the last 30 days.
- **Runtime settings for administrators (ADR-093, #710, #726, #738).** Administration → Settings switches the LLM provider, the model and that provider's API key with no restart. The next request, the next agent tool call and the next nightly clean-up use the new value. Work already running finishes on the provider it started with. A key entered there is stored encrypted, is never shown again, and is never logged. The same page holds two switches: **fetching LinkedIn job pages** (`SCRAPER_FETCH_LINKEDIN_GUEST_PAGES`, default on; when off, both the web page and the agent door ask for the posting text instead) and the **GDPR retention switch** (`RETENTION_ENABLED`, default on; when off, only the scheduled deletion of personal data stops, never account deletion or a cancelled application's purge). A value set in the panel wins over `.env`, and each field says where its value comes from. Every change is written to the audit log. See `docs/SELF-HOSTING.md` §17.
- **Administration dashboard data (#694).** New admin-only endpoints for instance health, user counts, failed background jobs of the last 7 days (no content), AI usage per person, per model and per document kind, the retention state, a filterable and paged **audit-log view**, and the count of open notices for the admin's one-line signal on the dashboard.
- **Each person picks their colour scheme (#770, ADR-023 amended).** Settings → Appearance lists the colour schemes the administrator offers; the choice applies at once, only to that person, and is already in the first painted frame. Under Administration → Appearance the admin's active scheme is now the **default for everyone**, and an *Offered to people* list decides what others may pick (the default is always offered). A scheme that is deleted or taken off the list sends the people who chose it back to the default. Default and offer changes appear in the activity log. Migration `0082`: the built-in schemes and the current default start offered; schemes an admin created earlier are not offered until ticked.

- **The import summary shows what was recognised (#717).** After a CV or LinkedIn import, "Already in your profile" lists every entry the import recognised under another name (`English → Englisch`, `Varena → Varena Diagnostics GmbH`), with a link to the entry and a one-click "Not the same" that adds the entry as its own and records both steps in the profile history. Language-name pairs (`German → Deutsch`) are a fixed fact and have no undo.
- **The profile remembers other names (#709, #716).** Skills, languages, employers, volunteering organisations, institutions and degrees keep the other names your own documents used for them, shown as removable "Also known as" chips. The next import recognises them without asking the AI again. `get_profile` returns them; `update_profile` keeps them when you send them back.
- **Cross-read: cover letter and CV (#702).** The review panel of a cover letter gains a section *Gegengelesen: Anschreiben und Lebenslauf* above the other findings. A letter sentence stating things your CV never mentions is now one card instead of one quiet row per concept, weighted when it carries a year, a figure or a duration, with three actions: open the CV on its Edit tab, take the details out of the letter (undoable), or keep it as is. While such a card is undecided, the headline no longer says the rest does not stand in the way of sending. Agents see the same items as `critic_report.cross_document`.
- **Terms the writer was asked for again and again (#703).** When the writing loop demanded the same job term in two or more rounds, the final-review check now says so per term (`terminal-review.driver.repeated_demands` and `signals`): still missing although your profile covers it (tagged *2× nachgefordert* on its row), or landed only late (a hint to re-read the sentence it ended up in). The reviewer itself keeps no memory between rounds.

### Changed
- **The Edit tab of a CV or cover letter is for your own hand (#737).** Gaps are handled in one place, the review tab: the Edit tab no longer repeats them as section counts and "related gaps" cards. When the review sends you to Edit (*I'll edit it myself*, a group-2 row, or *Add it to my CV* on the letter's cross-read card), a note says why — the flagged wording, or the letter-only facts — with a way back, and a save from a finding says whether the review still flags it. Leaving the Edit tab with unsaved section text asks first (save, discard or keep editing). Everything that makes a new version now lives on the Actions tab under *Create a new version*: same template, another template, the language switch and your pinned facts, which apply from the next version on. Each of these paths asks once and names the edits that will not carry over. On a cover letter, *Cancel* returns to the last saved text; before, it returned to the generated text and could bring back a passage you had taken out. The cover letter's Edit tab states that it takes its template and colour from your CV, replacing seven template buttons that discarded the choice.
- **Re-imports recognise more (#715).** A job, project or volunteering entry that an import names with a different employer spelling (`Varena` for `Varena Diagnostics GmbH`) is no longer listed as "not confirmed as carried over"; language names in German or English (`Englisch`/`English`) are matched through a fixed name table.
- **Every person's data is private to them (ADR-092).** Every table that holds a person's data carries an owner, every REST route and MCP tool is scoped to the signed-in person, and an id that belongs to someone else answers exactly like a missing one (404). A guard at the database-engine level refuses any statement on an owned table that has no owner. Account deletion, the GDPR retention worker and the erasure path work per owner.
- **Job postings are one shared, immutable analysis per posting.** Two people who analyse the same posting share the analysis; everything personal (title and company overrides, gap analysis, interview, CV, letter, flow) stays per person, reached through your own application card. Analysing a posting that you already have asks before it creates a second application for the same job (UI and agent). A posting is only deleted when nobody references it any more.
- **`GET /health` is liveness only.** It returns `status`, `edition` and `version`. `llm_provider`, `upgrade_notice`, `debug_log_on`, `topology` and the ops summary moved to `GET /api/ops/health`, which needs an admin session or a monitoring token (ADR-086/087 amended; the four-field freeze of 0.42 is broken once, here). `GET /api/ops/health` also reports `retired_profiles` (a count).
- **`/docs`, `/redoc` and `/openapi.json` need a sign-in.**
- **The MCP stdio server needs a token** and acts only for that person; it no longer reads "the first user".
- **The retention worker tombstones an account on inactivity** (last sign-in or write older than `PROFILE_INACTIVITY_TTL_DAYS`, 730 by default), never on its creation date, and never an administrator.
- **nginx forwards `Host $http_host`** (with the port) and trusts `X-Forwarded-For` only from the addresses named in `APPLIRE_TRUSTED_PROXY` (none by default), so the login throttle keys on the real client behind a TLS proxy you name. Its access log records method and path only — no query string, no Referer; invite and reset link paths are masked.
- **Language.** Signed-out pages follow the browser language (German for `de-*`, English otherwise); a person who never chose a language keeps it after signing in.
- **A Release now carries its own install files.** When a Release is published, from the command line or from the GitHub web page, the release workflow attaches `docker-compose.yml` and `env.example` from the tagged source. It checks that both can be downloaded before any image tag moves. The README's `releases/latest/download/…` install path no longer depends on someone remembering to upload them.
- **`APPLIRE_BASE_URL` defaults to `http://localhost`**, the stock install's own address, instead of `http://localhost:8001`. Whether it is set is now decided by whether your `.env` names it, not by comparing it with the default (upgrade note 16).
- **`scripts/backup.sh` finds your stack from any folder.** It backs up the compose project that `docker compose` resolves in the current folder and prints its name. With `COMPOSE_PROJECT_NAME` set, it also works from a folder without a compose file. When that project is not running, the error lists the Applire stacks that are, instead of telling you to start a stack that is already up. The archive's `manifest.txt` now records the project name, not the folder name.
- **Reasoning is off by default on OpenRouter and Requesty (ADR-009 amended).** `OPENROUTER_DISABLE_THINKING` and `REQUESTY_DISABLE_THINKING` now default to `true`: Applire asks the model not to reason. Every model measured was as good or better that way on the profile step, the one the matrix measures, and much faster (`gpt-5.6-luna` 2–4 s per interview answer instead of 11–18 s; `glm-5.3-flash` 5–14 s instead of 80–120 s). The CV, cover-letter and review calls follow the same default; their quality with reasoning off rests on the delivery runs, not on the matrix. A model that refuses the request, in whatever words, is retried once with reasoning on (bounded by `*_REASONING_EFFORT` when set). The refusal is remembered for that model until the backend restarts, so it costs one extra request per process, not one per request: the memory used to live on a provider object that is rebuilt for every request. On Requesty a refused `none` now falls back to your configured effort instead of no effort at all. The #756 schema fallback now also holds for the rest of the process, as described. Set the variable to `false` to let models reason (upgrade note 17).
- **The admin panel links the model guide instead of judging the model (ADR-093 amended).** Administration → Settings no longer shows "measured: works / does not work / not measured" next to the model; it links `docs/llm-models.md`, where every measured model is listed with its date, route and reasoning setting. `GET /api/admin/settings` no longer returns `qualification`, `qualification_reason` or `qualification_as_of` on a provider.
- **Model guide re-measured (#688).** `docs/llm-models.md` gains a dated *Model qualification* section (the profile step, OpenRouter, re-measured 2026-10-10 with reasoning off, the new default). `gpt-5.6-luna` and `mistral-medium-3-5` qualify; `claude-haiku-4.5` works again with the shipped settings since the #756 fix and is *usable, with caveats*: on answers that open with a denial it records the employers' facts as one skill instead of under each employer; `glm-5.3-flash` is clean on eight of nine situations but still times out on a five-employer profile; `llama-3.2-3b` (the size `.env.example` names for Ollama) is sub-par. `scripts/model_matrix.py` can now measure a prompt change as a before/after pair (`--system-prompt`, `--schema`, `--dump-prompt`), counts every model call a run makes and stops at `--max-calls`, and the results are committed under `tests/files/model_matrix/results/`.

### Security
- **URL fetches are SSRF-guarded.** When Applire fetches a job-posting URL it resolves the host, refuses private, loopback, link-local, metadata, CGNAT and multicast addresses (including IPv6-embedded IPv4), pins the connection to the address it checked and re-checks every redirect.
- Sign-in, setup and link endpoints check the request origin on every state-changing request; invite and reset tokens travel only in the URL fragment and POST bodies; document responses carry `Referrer-Policy: no-referrer` and `Cache-Control: private, no-store`; the backend access log redacts signatures and tokens.
- **Error detail hardening.** Unexpected errors no longer echo internal exception text. A REST error that the route does not classify answers `500 {"error_code": "internal_error", "message": …, "error_id": …}`; the full error is in the backend log under that id. The MCP server answers such an error with a fixed message and the same kind of error id. Provider SDK errors leave the provider layer as Applire's own error type with a short message (provider, error type, HTTP status). Error details, stored job error texts and backend log lines are scrubbed of configured secret values. Provider API keys (`MISTRAL_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `REQUESTY_API_KEY`, `ANTHROPIC_API_KEY`) must be printable ASCII: surrounding whitespace is stripped, and a key with a space, control character or non-ASCII character inside stops the start with an error that names the setting (never the value).
- The NoAuth mode is retired as a product mode. It survives only as a **test harness** (`AUTH_HARNESS=true`) that the backend refuses to start unless the database is a throwaway test database (SQLite in memory, or a name ending in `_test` / `_ci`, with no profile at boot).
- **Dependency updates (#752, #762, #755, #753, #761, #751).** pypdf 6.19.0 closes three high-severity advisories in which a crafted PDF could keep the backend in an endless loop or exhaust its memory while the file is read — reachable, because you upload PDFs. Next.js 15.5.27 closes the open Next.js advisories, among them cache poisoning in self-hosted apps. sharp 0.35.5 brings the patched libvips and librsvg for photo processing, and source-map-js 1.2.2 closes a denial-of-service advisory. cryptography moves to 50.0.0; brace-expansion is a development-only dependency.

### Fixed
- **A new OpenRouter or Requesty install named a model the gateway does not offer.** The suggested `OPENROUTER_MODEL` in `.env.example`, and the code default for both gateways, was `mistralai/mistral-large-latest`, which OpenRouter rejects ("not a valid model ID") and which Requesty does not list. Every call failed while `/health` stayed ok. The suggestion and the defaults are now `mistralai/mistral-medium-3-5` (OpenRouter) and `mistral/mistral-medium-3-5` (Requesty), the Mistral model qualified in `docs/llm-models.md`. If your `.env` still names `mistralai/mistral-large-latest`, change it to a model id from your gateway's list.
- **No-clone installs are told how to get the backup scripts.** The README (EN/DE) and `docs/SELF-HOSTING.md` now carry a copy-paste block that fetches `backup.sh` and `restore.sh` from the latest release's tag.
- **Applire could stay on "Loading" in Firefox, and setup reloaded without a word.** Seen on an instance reached over a private address (Tailscale's 100.x): a bookmarked page never moved on to sign-in, and the setup and sign-in forms reloaded with no message. The cause was not found. The app's service worker was a suspect, because it fetched the app's own scripts itself; it now handles page loads only (offline page as the fallback) and leaves scripts, styles and images to the browser. That change did not clear the affected browser on its own; restarting the computer did, and Firefox, Chrome and Safari worked afterwards. If a page stays on "Loading", restart the computer before clearing anything. The sign-in card's logo also no longer prints "Applire" over the wordmark when the image cannot load.
- The GDPR retention run aborted on PostgreSQL when a calendar purge hit a document that a flow still pointed to (the run skipped every later rule). Purges now release the pointer first.
- **A skill duration Applire computed is no longer stored or written as if you had said it (#747).** A duration derived from your role dates (e.g. "SAP CO: 8 years" for a role that started 7.6 years ago) could be re-labelled as stated by you during a second CV import, and a cover letter then wrote "seit acht Jahren". Computed durations now keep their label; the cover letter may mention them only hedged and rounded down ("über sieben Jahre", "knapp acht Jahre"), estimated durations not at all; and the truthfulness check flags a stated duration that exceeds the dated roles naming that skill, unless your own words state it.
- **Claude models via OpenRouter lost every interview answer and import merge (#756).** With the default `LLM_STRUCTURED_OUTPUT=auto`, every Claude host refused the reconcile response schema with HTTP 400, worded in a way the plain-JSON fallback did not recognise, so each turn ended with nothing written. Now any 400 on a call that carried the schema is retried once without it; when that retry succeeds, the schema stays off for the rest of the process. A 400 that also fails without the schema surfaces as before. The schema's `empty_reason` field is now a plain string enum, which Anthropic's schema check accepts.
- **A German CV built from an English profile is in one language (#759).** After the language pass had made the CV German, the final review could ask for a skill to be shown and its corrector then wrote the English profile wording in verbatim, next to the German bullet that already said the same. Every text written after the language pass is now produced in the document language or re-checked, the languages list reads "Deutsch · Muttersprache" instead of "German · Native", and a role's budget line is translated with every figure kept (if a figure would change, the original line stays). A language pass whose answer comes back reshaped no longer drops entries: the text it was handed is kept. When the document still is not in one language, the review shows it in its own open block, "Look at this before you send it", instead of under "nothing here stands in the way of sending".
- **A re-import in another language no longer adds translated duplicates of your skills.** "REST APIs" next to "REST-Schnittstellenentwicklung" appeared when the AI linked an English skill to a job of yours but could only do so by creating a new skill. It can now attach that evidence to the skill you already have; the English name is kept as an alternate name and listed under "Already in your profile". An entry stated word for word the same ("Django" → "Django") is no longer listed there as renamed.
- **Switching automatic deletion off no longer says nothing is deleted.** Cancelled applications, expired sign-in links and old activity-log entries are still deleted whatever the switch says; the admin page now lists them separately.
- **Agent channel: the LinkedIn refusal names its reason in the text.** The MCP library drops structured error data from a tool error, so `analyze_jd` now includes `[linkedin_guest_fetch_disabled]` in the error text an agent receives.

### Upgrade notes
**Action required** on every existing install. Back up first (`scripts/backup.sh`, see `docs/SELF-HOSTING.md`) — migrations 0071–0076 are one-directional.

1. **The first start after the upgrade stops at `/setup`.** Applire now always asks for a sign-in. Read the one-time **setup code** from the backend log (`docker compose logs backend | grep "SETUP REQUIRED"`), open `/setup`, and enter it with your email and a password (12 characters or more). Everything that was in your instance — vault, applications, documents — becomes **your account**. The code changes at every start until someone claims the instance; only a person with access to the server can read it. Alternative: `docker compose exec backend python -m applire.admin create-admin --email you@example.org` (refuses once the instance is claimed). After the claim, add the other people under Administration.
2. **`AUTH_PROVIDER` must not be `none`.** The value is still accepted but now means `local`, with a startup WARNING; sign-in is on either way. Delete the line from your `.env`. The NoAuth behaviour exists only as a test harness (`AUTH_HARNESS=true`), which the backend refuses on a database that is not a throwaway test database — never set it on a real install.
3. **A development database** (`docker-compose.override.yml`, database `applire`) is not a harness database: claim it with `create-admin` as above, or reset it with `docker compose down -v` (this deletes the dev volumes — never on a real install).
4. **`COOKIE_SECURE`.** Default `false`, so plain-http LAN installs keep working. Set `COOKIE_SECURE=true` as soon as Applire is served over https (browsers drop `Secure` cookies on http, so do not set it on a plain-http install).
5. **Behind your own reverse proxy, forward the `Host` header unchanged — or set `APPLIRE_BASE_URL`** to the externally reachable `scheme://host[:port]`. Every sign-in and other state-changing request compares the browser's `Origin` with that address; otherwise Applire answers 403 `origin_mismatch` and the message names both remedies. The same variable builds the links in invitation mails and for agents.
6. **MCP clients need a token.** Create an agent token in Settings → Tokens and pass it as `APPLIRE_AGENT_TOKEN`. Docker form: add `-e APPLIRE_AGENT_TOKEN` before `mcp` in the `docker compose … run --rm -T` arguments and an `"env": {"APPLIRE_AGENT_TOKEN": "apl_…"}` entry to the client config. `python -m applire.mcp` without a valid token exits with an error naming Settings → Tokens. The compose file is unchanged. A compose file you wrote or trimmed yourself may lack the `mcp` service; `docs/SELF-HOSTING.md` §16 shows the `exec … backend python -m applire.mcp` form. Copy the token from the dialog, because the token list shows only its first characters.
7. **`/health` is reduced; the details moved.** Uptime probes that only check the HTTP status keep working. Anything that reads `llm_provider`, `upgrade_notice`, `debug_log_on` or `topology` from `/health` must switch to `GET /api/ops/health` with a **monitoring token** (an admin creates it under Administration → Monitoring; send `Authorization: Bearer apl_…`). `GET /api/ops/health` is no longer open.
8. **AI usage starts at 0 after the upgrade.** Usage recorded before 0.43 is not attributed to anyone, so the people list shows only usage from now on.
9. **Extra profiles are retired.** If your database held more than one live Master Profile for the same user, the migration keeps the newest (the one the app showed) live and soft-deletes the others. Their number is shown in the administrator's upgrade notice (`retired_profiles` on `GET /api/ops/health`) and their ids are in `instance_state`; they can be restored. One user still has exactly one profile.
10. **URL fetches ignore `HTTP_PROXY` / `HTTPS_PROXY`.** Fetching a job-posting URL goes straight out through the SSRF guard. An install whose only way out is an outbound proxy can no longer fetch posting URLs and falls back to pasting the text.
11. **After this release you decide who may sign in.** Create accounts under Administration → People; there is no open sign-up. If other people will keep their data on your instance, you are the one who is responsible for it: see the retention settings (`*_TTL_DAYS`) in `.env.example` and `docs/SELF-HOSTING.md`.
12. **Mail needs `APPLIRE_BASE_URL`; behind your own TLS proxy, set `APPLIRE_TRUSTED_PROXY`.** Links in invitation and reset mails are built only from `APPLIRE_BASE_URL`. With `SMTP_HOST` set and `APPLIRE_BASE_URL` unset, no mail is sent, and a WARNING at every start says so. Applire's nginx no longer trusts `X-Forwarded-For` from private addresses. If a proxy of yours sits in front, add one line to `.env`, `APPLIRE_TRUSTED_PROXY=<the proxy's address>`, so that the login throttle sees each client and not just the proxy (`docs/SELF-HOSTING.md` §8, §15).
13. **Backups now also hold any provider key an administrator entered in the panel.** The key is encrypted under the instance secret, which is in the same database, so a full backup can recover it. Keep backups as private as `.env` (`docs/SELF-HOSTING.md` §17).
14. **If `LLM_DEBUG_LOG=true` is in your `.env`, it now records other people's data too.** The debug log holds every prompt in full. Once other people have accounts on your instance, that includes their CVs and interview answers. The backend warns at every start while it is on. Unless you are debugging right now, set it to `false` and delete the files (`docs/SELF-HOSTING.md` §7).
15. **Old `.env` comments.** The comment block above `AUTH_PROVIDER=none` (beginning `# 'none' disables authentication`) describes the old behaviour. Delete it together with the line (note 2). `docs/SELF-HOSTING.md` §10 shows how to list the variables the new `env.example` has and your `.env` does not set.
16. **`APPLIRE_BASE_URL` defaults to `http://localhost`** (was `http://localhost:8001`, a port only the development override publishes). Agent document links on a stock install now open when the agent runs on the same machine. **Who must still set it:**
    - anyone whose agent or browser reaches Applire under another address (a LAN IP, a domain, a proxy);
    - anyone who wants mail, since invitation and reset mails are sent only with it set;
    - anyone using OIDC.

    "Unset" now means the line is absent or empty, never "equal to the default". So mail stays off and sign-ins keep working under any host name exactly as before while you do not set it. If your `.env` spells out the old default (`APPLIRE_BASE_URL=http://localhost:8001`), that line now counts as a setting: it turns mail on with links to port 8001 and refuses sign-ins from any host name but `localhost`. Delete it, or set the real address.

17. **Reasoning is now off by default (OpenRouter and Requesty).** If your `.env` does not name `OPENROUTER_DISABLE_THINKING` / `REQUESTY_DISABLE_THINKING`, your models stop reasoning after the upgrade: answers come faster and cost fewer tokens. The model guide's measurements were taken this way. To keep the old behaviour, set the variable to `false` in `.env` and restart.

New and re-meant environment variables: `AUTH_PROVIDER` (meaning changed), `COOKIE_SECURE`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_BUTTON_LABEL`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_SECURITY`, `AUDIT_LOG_RETENTION_DAYS`, `APPLIRE_TRUSTED_PROXY`, `SCRAPER_FETCH_LINKEDIN_GUEST_PAGES`, `RETENTION_ENABLED`, `APPLIRE_BASE_URL` (default and meaning changed, note 16), `OPENROUTER_DISABLE_THINKING` and `REQUESTY_DISABLE_THINKING` (default changed, note 17). All are optional; the defaults are in `.env.example`.

## [0.42.1-beta] – 2026-10-06

Patch release on top of 0.42.0-beta. Recommended for every installation.

### Fixed
- **The retention worker no longer aborts on Postgres (#749).** When an expired CV, cover letter or interview session was still referenced by an application flow, the calendar purge hit a foreign key, the whole `python -m applire.retention` run exited with an error and every later retention rule was skipped — so expired data stayed past its retention period, run after run. Each purge now releases the flow's reference to exactly the rows it deletes before deleting them.

### Security
- **Storage hardening.** The local storage provider now reads and deletes only files inside the configured upload directory; any other path is refused and logged. Profile photo and signature downloads answer 404 for a refused or missing file (a missing file used to answer 500). The profile photo is set only through the photo upload — an import, a section edit or an interview answer no longer changes it, including when no photo is set yet.

### Upgrade notes
None — no environment variable or compose change. Pull the new images and restart.

## [0.42.0-beta] – 2026-10-01

### Added
- **A measured model guide instead of a default model (#688).** `docs/llm-models.md` now carries a dated qualification matrix: every model is run on the same three interview-reconcile shapes (n=10 each) and graded on lost turns, malformed operations and wrong-slot writes, and the models that clear that bar get a second, harder record — one full application on a designed case judged by a blind HR + hiring-manager panel. Eight earlier rows were re-measured on this release's prompt (one moved to qualified, one to usable-with-caveats, six stay sub-par on named metrics), and the three tier-2 records show that a model can pass the vault test and still fail to finish an application (timeouts and malformed JSON on the long calls). Applire still ships no default model; the guide says which ones were measured, on what, and when.
- **Every way of importing a CV now passes the same integrity gate (#367).** Applire has always held an import before it commits when the document does not look like a CV, or when the name on it shares no token with the account holder's — and asked you. It held it on one of three doors. A CV sent by an agent over MCP, and a LinkedIn or XING export uploaded in the browser, both merged straight into the vault: no hold, no question, and no record of the source document at all — so an access request under-reported what had been ingested, and there was no way to tell which document a claim in your vault came from. The fix is one ingest function behind all three doors rather than a second copy of the gate, because a second copy is the same defect one layer down. What you see: a held import is a held import whichever way it arrived, resolvable in the same place; an agent gets `gated: true` with a handle and must put the merge-or-discard question to you (identity is never the agent's call); and every import — including a pasted CV and a LinkedIn export — now keeps its source document with a content hash, its size, the provider that read it and its deletion date.
- **Master Profile Health reaches the agent channel (#58).** Three MCP tools that the browser has had since E033 and an agent has not: `get_profile_health` (the deterministic health assessment — severity-tagged integrity issues, a completeness score with its field-level gaps — plus every import the pre-merge integrity gate is currently holding, in one call), `undo_last_merge` (restore the snapshot taken before the most recent merge; single-level, idempotent, and explicit when later edits went with it), and `resolve_held_merge(staged_id, decision)`. The last is deliberately a **relay**: Applire holds an import when the document does not look like a CV, or when the name on it shares no token with the account holder's, and the agent's job is to put that question to the human and pass the answer back — identity is never the agent's call. There is no separate no-JD review-interview tool, by design: `completeness.field_gaps` is the same agenda the built-in review walks, so a capable caller asks in its own words and writes back through the doors that already exist.
- **The instance says what an upgrade changed, and what you can configure (#687, US310).** Every environment variable the backend reads is declared once in `backend/applire/settings_registry.py` — the 39 typed settings, the 29 that `constants.py` read directly (all five GDPR retention TTLs among them, which `.env.example` never mentioned), and the deployment variables — each with its default, the release it appeared in, and the release its *meaning* changed in. `.env.example` is now **generated** from that registry and a unit test fails when the two drift, so the shipped template can no longer contradict the code the way `MISTRAL_MODEL` did. A second test asserts declared == read in both directions: a new variable costs a registry entry or the suite is red. After an upgrade the backend compares the release that last ran against the running one and names two things — settings introduced since then that your environment does not set, and settings you *do* set whose meaning changed — as a WARNING block on the log, as `upgrade_notice` on `GET /health`, and as a dismissable notice on the dashboard. Dismissing records the running version as seen. New table `instance_state` (Alembic 0062) holds those facts about the installation. `GET /health` also gains `debug_log_on` and `topology`; its four original fields are unchanged, because the compose healthcheck and every uptime probe read them.
- **Two silent losses in the vault now leave a receipt (US311 step 3).** A turn where you said something and nothing was recorded — the answer states a fact, and the merge produced no change, no question, no conflict and no other receipt — is recorded as such and shows up on your profile's health hub, instead of the interview simply reading as "nothing changed". And a bullet whose own words name a different employer than the entry it is being attached to is now turned into a question rather than written: the attribution guard reads the bullet's own text as well as the sentence it came from, and knows about employers this same answer is creating, not only the ones already in your profile.
- **`LLM_STRUCTURED_OUTPUT` — your model is handed the vault's operation vocabulary as a schema, not only as prose. On by default (`auto`).** The one call that writes your profile now carries a JSON schema of the 16 operations it may emit, generated from the same types that validate the answer, so the two cannot drift; it shows exactly what the prompt asks for and nothing more. Measured on the same fixtures as the model table: one model's station coverage on a one-employer answer went from 0.10 to 1.00 and its malformed-operation rate halved, with no regression on the two models that were already clean. It costs about 2,300 extra input tokens per interview turn — set `LLM_STRUCTURED_OUTPUT=off` to save them. An endpoint that does not support schemas rejects it once, Applire falls back to plain JSON mode for the rest of that process, and the turn it happens on still completes.
- **Backup and restore, documented and scripted (US314).** New [`docs/SELF-HOSTING.md`](docs/SELF-HOSTING.md): the two compose topologies and how to tell them apart, backup, verify, restore, secrets, TLS, disk and pruning, upgrading, and troubleshooting. `scripts/backup.sh` archives the database **and** the `applire_uploads` volume in one file — a backup with only one of them is not a backup — records the timestamp in `instance_state`, and `--verify` checks an archive without restoring it (both volumes present, `pg_restore --list` runs, size > 0). `scripts/restore.sh` verifies the archive first, refuses a database that already has tables unless you pass `--force`, and never runs `down -v`. The restore was exercised once end to end on the production compose topology before this shipped. The `down -v` warning now stands where operators actually look: both READMEs' update section, the runbook, the `docker-compose.yml` header and `docs/CI_CD_GUIDE.md`.
- **The instance says whether it is healthy, and what it costs (E060 / US312 #145, US313; ADR-086).**
  A self-hosted Applire had no operator-side monitoring at all: `GET /health` returned four static
  fields and answered "ok" with Postgres gone, the GDPR retention worker printed a JSON report to
  stdout that nothing read, a provider 402 was once misdiagnosed as latency for hours, and no token
  was ever counted. New: **`GET /api/ops/health`** aggregates seven probes — database, migration
  head, retention last-run age plus a deletion-count anomaly check, free disk, last backup age,
  provider reachability and credit, and a rolling error count — behind one verdict, with the verdict
  in the HTTP status (200 ok/degraded, 503 down) so an external uptime probe can alert without
  parsing. `GET /health` keeps its four fields byte-for-byte and gains a cached `ops` summary. The
  retention worker now writes a `retention_runs` row per run (the same JSON it still prints), which
  is what makes "the worker has not run for 51 hours" visible at all. Every provider call records its
  token counts in `llm_usage` — numbers and ids only, never prompt or answer text, kept 365 days —
  aggregated per day, per document and per application; counts a provider does not report are
  estimated and **labelled** as estimated. The admin page shows the same facts as one quiet line
  while the instance is fine. The provider check is configurable
  (`OPS_PROVIDER_PROBE` = `off` / `reachability` / `credit` / `both`) because a credit check makes no
  sense for a local Ollama. Alembic 0063.
- **A first-use explainer can be dismissed for good, and the mechanism is general (#679).** `user_settings` gains `dismissed_explainers`, a set of explainer ids the user has turned off with *Nicht mehr anzeigen*, served on `GET /api/settings` and written additively with `PATCH {dismiss_explainer}` against a server-side allowlist (unknown id → 422; Alembic 0061). The first entry is the fact-pin explainer; the next explainer costs an allowlist entry rather than a migration. `hide_predownload_notice` is unchanged, and no setting is exposed over MCP.
- **The empty My Profile page offers the CV upload (#704).** A first-time user with no Master Profile met a dead end — "No profile found. Please import a CV first." and a link home — with no way to import from that page. The empty state now embeds the same upload component the welcome screen uses, under the page's own bar, with a link back to the dashboard; a successful import loads the profile in place. A transient load failure keeps the plain error, because an upload prompt would misdirect for a problem an upload does not fix.

### Changed
- **A gap you answered stays answered, and a partial answer gets one follow-up (ADR-089).** Answering a gap on the gaps page used to turn its card green whether or not the answer covered it, and the green lived only in the browser: re-entering the view showed a re-rolled gap list and a lower score. Now every gap carries a saved record — how often it was asked, which of its requirements are covered or declined — and the page renders that record. Each requirement is coloured (green covered, yellow partial, red open, grey declined) and a card takes the colour of its weakest requirement. When an answer covers only part of a gap, Applire asks **one** follow-up about exactly the requirements the answer did not name, inside the same card. The number of questions per gap is the existing `INTERVIEW_MAX_QUESTIONS_PER_GAP` setting (default 2), now shared by the gaps page, the full interview and the agent channel's `resolve_gap`: a gap worked on the gaps page is not asked again in the full interview, and the full interview's questions see the earlier exchange instead of offering your previous answer back as a choice.
- **The gaps page tells you when your profile has moved on (ADR-090).** The gap analysis no longer re-runs silently when you change your profile somewhere else. The gaps page now says "Your profile changed since this check" and offers **Re-check gaps**, which updates the score and the gaps without losing what you already answered. Editing contact details or your photo does not count as a change. The re-check is unavailable while a gap question is open. `GET /api/job/{id}/gaps` carries the new `inputs_changed` field, and a new nullable column `gap_analyses.gap_inputs_fingerprint` (Alembic 0069) backs it.
- **The match score no longer drops because of an unrelated re-classification (ADR-089).** After an answer, requirements outside the gap you answered keep their previous status unless you denied one or its evidence left your profile; the gap list keeps its identity (same ids, same labels) instead of being re-clustered on every answer. This replaces the earlier whole-score clamp, which could publish a headline that disagreed with its own table.
- **A follow-up no longer asks again about what you already said in other words (ADR-089, amended).** After a partial answer, the interview asks one follow-up about what is still open. Which requirements your answer named used to be read word for word, so an answer that said "two manufacturing areas" where the posting said "production", or answered in another language, was asked again. The model that writes the follow-up now also judges what your answer already covered in other words, and asks only about the rest, or nothing when nothing is left. This decides only what is asked, never what counts as covered. The same judgement now runs when your answer changed nothing in your profile because it repeated what was already there: instead of asking you for "a more specific example" of something you just described, the interview moves on when the answer covered it. The line above a follow-up now names what that follow-up asks. On the agent channel, `resolve_gap`'s `follow_up_question` follows the same rule; the API adds `follow_up_concepts` to the interview turn response and to a resumed session.
- **Finished gaps move out of your to-do list, and you can leave a gap open on purpose (ADR-089, amended).** A gap card that can no longer be asked — covered, declined, or with all its questions used — used to stay in the list of gaps to address; a gap you had answered as far as you could stayed a red card with nothing to click. Those cards now sit in a folded **Done** section below the open gaps. Each open gap also has **Leave this gap open**: no question asks about it again — not on the gaps page, not in a new interview, not through the agent channel — until you choose **Pick it up again** under Done. The gap still counts in your match score; only the card moves. A card your answer closes stays where it is until you leave the page, so you see what your answer did. Skip in the full interview is unchanged: it lasts only for that interview. API: `POST /api/job/{id}/gaps/{gap_id}/left-open` with `{"left_open": true|false}`; a gap's record in `analyze_gaps` and `GET /api/job/{id}/gaps` carries `outcome.left_open`, and a session opened on such a gap is refused with `gap_left_open`.
- **Agent channel:** `resolve_gap` returns the gap's `coverage`, its `open_concepts`, the `budget_remaining` and, when part is still open, a `follow_up_question`; calling it again on the same gap answers that follow-up. `analyze_gaps` carries each gap's saved record. An identical retry is refused without spending a question.
- **The review tab turns findings into decisions (ADR-090).** Every place in a generated CV or cover letter that your profile does not cover now has four actions: **Show me where** highlights the wording in the preview and steps between places; **It's true, add it to my profile** records your own words and re-checks the document at once; **Take it out for me** rewrites only the sentence that holds the wording, saves it, shows what changed and offers **Undo**; **Let me edit it** opens that section in the editor. Your decisions are saved with the document and survive leaving and returning. The "All at once / One at a time" switch and its setting are gone: the tab shows one list with the current finding open, and the count counts only what is still open. A finding that the check matched only through a different word form (a verb for a noun) is not taken out automatically; use *Let me edit it*.
- **The keyword check counts your profile's own wording.** A flagged job keyword now also counts as backed when the words the document actually uses are backed in your profile by the truthfulness check's grounding. On earlier test documents this removed most of the findings that had nothing to act on.
- **API:** the ATS report's keyword coverage gains `present_unsupported_matches` / `present_denied_matches` (the wording that matched, with a `stem` flag), and the CV and cover-letter report responses carry `review_state`. New endpoints under `/api/cv/{id}/review/` and `/api/cover-letter/{id}/review/`: `add-evidence`, `take-out`, `undo`, `edited`, `walked`. New nullable column `review_state` on generated CVs and cover letters (Alembic 0070). The agent channel's report tools carry the same additive fields.
- **The model guide answers "which model should I pick?" first.** `docs/llm-models.md` now names a recommendation for price versus performance (`gpt-5.6-luna`) and opens with two tables, one row per model with any gateway-specific caveat in that row — models measured to work (with what each costs per call and whether its documents got invited) and models measured not to work, with what went wrong in plain words — followed by how to choose for EU residency, cost or a local model, the settings that matter, and the symptoms of a model that does not fit. The dated run-by-run history moved to `docs/llm-models-measurements.md`, unchanged.
- **A weak model's malformed JSON no longer crashes CV generation.** The reviewer and corrector steps caught a truncated or timed-out answer but not one the model had simply mangled, so a model that returned an unquoted key or trailing text took the whole generation down with a 500. Malformed output now settles the review the way exhaustion does — the last valid draft ships and the review report names `review_malformed` as the reason — and the writer's own malformed answer falls to the segmented fallback it already had. Found on the glm-5.3-flash tier-2 run.
- **A cover letter no longer throws away the content it was asked to add (#547's letter half).**
  When the finished letter runs a line over the one page a DACH Anschreiben gets, Applire
  shortens it once and reviews the result. If that review's correction made the letter longer
  again, the shorter version used to win — so on one real run the three things the reviewer had
  just demanded (Arbeitsvorbereitung, 5S, Supply Chain) were added and then discarded together,
  and on the next run the same thing happened again. Now the corrected letter is shortened a
  second time instead of being thrown away: what the review asked for stays in, and the page
  norm still holds. The older version comes back only if that second shortening fails or does
  not actually help. In the same pass, the length floor stopped being unreachable for a letter
  that was inside the norm until the very last correction pushed it over — it is the page
  guarantee, so it now applies whenever the page count says so.
- **The letter's reviewer asks for two missing keywords a round, and now it really is two.**
  The rule was a sentence in the prompt while the same prompt handed the model the full list of
  everything absent and told it to name them in its findings — two halves saying opposite
  things. On a captured run the first round demanded eight. The list itself is now capped and
  ranked before the model sees it, and it says so. Measured on that run's own exchange, five
  runs per arm: demands per round went from 5.6 on average (10 at worst) to exactly 2, and the
  writer then delivered every term it was asked for (10 of 10, against 19 of 28 unbounded).
- **The profile review can finally ask for your professional summary.** An empty summary is stored as an empty object, and the code that builds the review agenda read "an object" as "there is one" — so the Health hub never listed it and the enrichment interview, the only place that asks for it, was never handed the question. The score had always counted it correctly, which is why nobody noticed: the two halves of one model disagreed, and only the half you can act on was wrong.
- **The enrichment interview stops asking you to re-tell what it already knows.** Filling in one missing detail on a job that is already in your profile ran under the prompt written for building a profile from scratch — it told the model you had no CV and were being asked about a whole section. Asked for a team size, it came back wanting a breakdown by production area and shift organisation. It now runs under its own instructions, and a blind review of both versions scored the new one better on every axis (precision 4.0 → 5.0, brevity 2.6 → 4.5, pitch 4.3 → 5.0), with no question left asking you to restate something the profile already holds.
- **A CV no longer says the same thing twice without anyone able to act on it, and the
  redundancy detector now reads German (#659, #424).** The check that finds repeated
  bullets filtered its words with an eleven-word ENGLISH stop list while the documents it
  reads are German — so on the last two delivery runs it flagged two roles at two
  different employers as duplicates on the strength of *als*, *der*, *tätig* and *und*,
  and told the candidate their CV repeats itself when it does not. It now knows German
  function words, and it keeps every real find (8/8 labelled pairs, zero false positives
  across both delivered documents and 147 fixture pairs). The pairs it does find no longer
  arrive one stage too late either: they are handed to the corrector during the review
  loop, bounded at two per round, as something to merge — never as a deletion, because a
  threshold that deletes a bullet can silently take the one achievement only that bullet
  carried. Alongside it, a project rendered twice — once under its employer and once in
  the projects section — is now reported as one finding about the PROJECT rather than two
  about its sentences.
- **The CV writer can finally write a project that belongs to no employer (#424).** A
  freelance engagement, a voluntary project or a study project reached the single-call
  writer's output — and vanished from it, five times out of five, because its response
  format had nowhere to put one; the document then carried the vault's own wording
  verbatim, untailored to the posting and outside the length budget. Both writers now ask
  for the same sections, and the project lands in exactly one place: nested under its
  employer when there is one, standalone when there is not.
- **Kaile's section suggestions are checked against your own data before you see them
  (M5.7.1).** The per-section assist is the oldest writing surface in the product and had
  no truthfulness control at all — no reviewer, no grounding check. Every suggestion is
  now checked against your profile *and* the answer you just typed, and a sentence neither
  supports is withheld rather than shown with a warning: the count is named, so you know
  something was held back, and nothing unsupported is one paste away from your CV.
- **Reviewers stop being asked for two fields nobody reads.** Every reviewer prompt in the
  chain solicited a `location` and a `check` on every finding, and the loop discarded both
  — about 1,800 characters of instruction across nine doors, on prompts measured against
  size limits. Replayed at all nine on captured real records before removing anything:
  verdict validity unchanged, findings if anything better explained. One door measurably
  needs the field and keeps it.
- **JD analysis no longer loses the seniority the posting states (#617).** On a posting titled *Leiter Operations*, five runs produced five different answers — `''`, `Leitung`, `''`, `Senior`, `Manager` — and three of them are values the schema does not even permit. The cause was four missing sentences, not a flaky model: nothing told the extractor where a seniority tier may be grounded, the reviewer's check sanctioned a job-board metadata line but never the job TITLE, and the corrector's only way to answer "that tier overreaches" was to delete the field. Downstream, an empty tier silently withholds the *"N years of experience meets the seniority bar"* signal from gap analysis — on a 14-year candidate answering a posting that asks for 8+ years of leadership. The extractor now knows what grounds a tier (and may answer `null` when nothing does), and both the reviewer and the corrector know to **demote to the tier the posting does support** instead of deleting it. Measured on the real provider, n=5 per arm: the grounded tier was delivered 0/5 before and 5/5 after.
- **Extracted job-posting terms follow the posting's language (#617).** It was never specified, so the same posting came back in German on one run and English on the next — while those terms are matched literally against a CV and letter that follow the posting's language, so a translated term matches nothing and reads as a missing keyword. The language is now computed and stated rather than argued for in prose: runs agreeing on one language went 4/5 → 5/5 on the German case, and term-set stability on the delivery-run posting improved from 0.63 to 0.79.
- **A cover letter can no longer disclose a limit you never stated (#664).** Asked to name
  the limits a posting asks about, the writer could manufacture one — the 2026-09-05 run
  delivered *"Eigenständige Investitionsplanung, Vertriebserfahrung und Qualitätsmanagement
  beanspruche ich nicht"*, and the vault holds ISO-9001 audit evidence. Reading that run's own
  records round by round showed the cause was not the writer: the same ledger row reached the
  corrector in the *"claimable — surface it"* block and the *"you do not have this — position
  the gap"* block at once, the reviewer demanded the disclaimer under one check and flagged it
  under another a round later, the corrector then repaired it — and the final length floor
  discarded the repair because the repaired letter was a line too long. Three things change.
  A concept you are only claimable *through* an adjacent capability may no longer be offered
  the "name the gap honestly" option at all: you never denied it, so the only honest move is
  the transfer argument. Every limit the letter states is checked against the limits you
  actually stated, and the finding reaches the corrector each round. And a length preference
  may never discard a truth repair — the floor now keeps the composition that invents no
  limit, page count second. If no round can ground the sentence it is removed before the PDF
  is rendered, and the terminal-review report tells you which sentence went and why.
  Measured on the captured population: 6 findings over 240 body sentences of 10 real drafts,
  all 6 true, none false; one real generation delivered a letter whose one limit sentence is
  correctly recognised as yours and left alone.
- **Repetition can now block a cover letter (#668's letter half).** The CV doors took this in
  the previous release and the letter's was held back for a measurement, which is now in: on a
  letter that names one employer ten times and states the same leadership scope in two
  paragraphs, the reviewer raised it as blocking 5 times in 5 where it previously raised it as
  blocking 0 times in 5, and the corrector cut the repetition 5 times in 5 without touching the
  honest gap disclosure blind readers call the strongest reason to trust a letter.
- **Your signature goes on the document (#359).** Upload a signature image once in your profile and Applire places it on the cover letter above your printed name — the DACH convention — and, if you switch it on, at the end of the CV with `Ort, Datum` above it. The point is the step it removes: printing, signing, scanning and sending a picture of a document, which loses the PDF's text layer and is exactly what an ATS cannot read. All seven letter templates, all seven CV templates and both Word exports render it. The two switches are per document kind and are read at download time, so changing one takes effect on your next download without regenerating anything. A transparent PNG looks best; JPEG and WebP work; 2 MB cap. **No consent checkbox**, unlike the profile photo: a signature is ordinary personal data, not GDPR Article 9 special-category data, and asking for a consent the law does not require would have implied otherwise. The agent channel cannot upload one yet — the same limitation the profile photo has, now stated in the agent guide instead of discovered.
- **The JD chain's null-seniority laundering, approval-bar contradiction and German leadership phrasing are fixed (#675 lines 39–44, WP-J).** A posting that states no seniority tier is stored as `NULL` now, not `""` — the two used to be the same stored value, silently withholding gap analysis's "years of experience meets the seniority bar" signal (migration required; the JD summary hides the seniority row instead of showing an empty one). The reviewer's own approval bar named a narrower list of blocking defects than its numbered checks already covered and never named `company_culture_signals`, despite already treating an ungrounded one as blocking in practice — the bar's text now matches its actual scope, backed by an explicit new check. A German posting stating people-leadership as a nominal phrase ("Führung und Entwicklung der Schicht- und Bereichsleiter") rather than an English gerund was rejected 3 of 13 invocations; the reviewer is now given the posting's own recognised constructions as a computed fact. And the reviewer's grounding-facts line for `seniority_level` — a closed English vocabulary that can never be verbatim in a German posting — now keeps the genuine confirming signal and drops the structurally uninformative "not verbatim" noise. Exhaustion on the hardest posting in the corpus (`operations_marcus_de`) re-measured at 2 of 5 (down from 10 of 13 before this build's fixes).
- **A claimable gap on the review surface takes you into the section editor again (#667).** E058 grouped findings by the question they answer and, in doing so, lost the old "click the gap, land in the editor with it selected" path. It is back: a claimable gap cluster in group 2 is a button that opens the *Bearbeiten* tab with that section open and the gap preselected, and group 2's copy now names the section editor as a fourth handle alongside raising the page target, pinning the fact and regenerating. Navigation is not the surface offering a fix it cannot honestly make — the writing is still yours, nothing arrives pre-filled — which is the distinction the ADR-081 amendment records. An honest gap still routes to profile enrichment rather than inviting a written claim.
- **The document review surface's craft group is pinned by tests, and one premise corrected (#671).** The terminal review's own findings — the voice and claim-balance observations that never block — were believed to be computed and shown to nobody. Measured against the real reports of a full generation run: they were already rendered in group 4 on both document pages. What was missing was the guarantee, so nine tests now hold it, including that a review which settled on minor findings only stays a *pass with observations* and never invents a warning state.
- **A narrow "no" no longer swallows a broad "yes" in the gap analysis.** A candidate who
  said they had *never produced directly for food customers* had the job's bare requirement
  *Produktion* published back to them as a critical gap — while the same screen still listed
  it under their strengths — because the denial floor asked whether a requirement is denied
  using every name the analysis has for it, and asked whether the vault affirms it using only
  one. German compounding did the rest: the role they hold, *Produktionsleiter*, is not the
  word *Produktion* at a word boundary. Both questions now run over the same set of names,
  through one instrument used at every place the floor is applied; a denial that names the
  term itself is still absolute. And `strengths` is now filtered against the same analysis's
  own ledger, so one response can no longer call a concept a strength and a critical gap at
  once.
- **A turn that wrote nothing now says why.** The receipt that appears when you say something
  and nothing lands used to read "nothing was recorded from what you said" in all three
  cases. The reconciler now names the reason, and you read the one that fits: *that is
  already in your profile, as stated* · *your question arrived — nothing was changed for it* ·
  or, when the reason is anything else or the model does not answer, the original wording plus
  what to do next. The fail-safe is the wide one, so a model that ignores the question never
  costs you the receipt.
- **`docker-compose.yml` takes its database credentials from the environment.** `${POSTGRES_USER:-applire}` / `${POSTGRES_PASSWORD:-applire}` / `${POSTGRES_DB:-applire}` feed both the postgres service and `DATABASE_URL`. The defaults are today's values, so an install that changes nothing behaves identically; setting real credentials is now a three-line `.env` edit instead of a compose-file edit. PostgreSQL reads them only when the data volume is first created — the runbook says how to change them on an install that already has data.
- **`docker-compose.override.yml` announces itself.** It sets `APPLIRE_TOPOLOGY=dev`, so the backend logs a startup WARNING and `GET /health` reports `"topology": "dev"`. Compose applies that override automatically whenever it sits beside the compose file — i.e. in every source clone — which publishes an unauthenticated API on `:8001` and PostgreSQL on `:5433`, and until now said so nowhere. The production file never sets the variable.
- **While `LLM_DEBUG_LOG` is on, the instance says so** at every startup and on `GET /health`. That log records CV and interview PII and deliberately has no size or age cap: a cap on a diagnostic tool truncates evidence silently, so you are told instead.
- **`:latest` can no longer move on a release whose install assets are missing.** `release.yml` runs the compose install guard as a gate *before* the jobs that publish tags, and in full afterwards. `v0.41.1-beta` was published without its `docker-compose.yml` and `env.example`; the guard fired, but only after `:latest` had already moved, so the documented install 404ed for everyone in the meantime.
- **The reviewer and the corrector are shown the same document, and repetition may now block (#668).**
  In the terminal round the reviewer read the composed CV while the corrector patched the
  prose draft, and the gap ran both ways: the corrector could not see the assembled
  sections a finding named, **and** it could still see bullets the length budget had
  deleted — so a true blocking finding read as false and 2 of 3 corrections never reached
  the document. The corrector now receives the composed document read-only beside its own
  draft; it still returns only the prose shape, so no vault-verbatim field is ever
  LLM-authored. With that closed, `repetition` leaves the minor-by-definition line on both
  CV doors and becomes named check 8, REDUNDANCY. Replay of the captured exchange that
  shipped the six near-duplicate bullets, n=5 per arm: blocking redundancy findings 0/5 →
  4/5, corrector emitted a `projects` array 0/5 → 5/5, delivered near-duplicate pairs
  2.0 → 1.0. **Halved, not cleared — #659's acceptance criterion is not claimed.** The
  cover letter is deliberately unchanged (it ships with #664).
- **The per-role bullet cap yields to a bullet the round's review loop asked for (#666, ADR-072 clause 4).**
  The under-claim signal asked for a bullet and the cap deleted it inside the same round,
  so no retry budget could help — 1 of 4 demanded bullets survived on the 2026-09-05
  delivery run. A demanded bullet is now outside the cap's reach (a partition, not a
  ranking tier, which a tight ceiling silently defeats) and the cap takes an unrequested
  bullet instead; where the ceiling still binds it yields under a
  `BUDGET_VS_SIGNAL_CONFLICT` warning naming both producers. Coverage for a demanded
  concept is read over the bullet corpus, not the whole document, because a skills tag is
  what the demand said was insufficient. Measured at the delivery point on the captured
  run: implementation fraction 2 of 4 → 3 of 4 on identical inputs, with the per-role
  ceiling intact in both arms.
- **The loop stops asking for a bullet the document already delivers (#666).**
  Honouring every demand bought the bullet "Deutsch als Muttersprache." at the price of a
  quantified safety figure and a budget bullet, on a CV whose Languages section already
  said it. A concept the composed document carries in a vault-joined structured section —
  languages, certifications, education — is delivered, not under-claimed. The skills list
  is deliberately not in that set.
- **Reading the keyword ledger now fixes and re-scores it (#670, ADR-048).**
  All four document-facing reads persist the refreshed row and re-source the match score,
  so a generated document, the Gaps screen and the score cannot disagree. ADR-061's
  affirmative invariant runs at a read for the first time, which catches a profile that
  **shrank** since the analysis before the document is written. **A score you have already
  been shown may move, down as well as up** — the monotonic-up clamp that applies where
  evidence can only be added is deliberately not applied here.
- **The vault-evidence digest offers every sense of a concept, not the wordiest one (#415).**
  For each claimable concept the digest picked "the longest matching vault sentence", and
  on a coarse concept longest is not most specific: for `HGB` it picked the *Monatsabschluss*
  sentence over "Betreuung der Wirtschaftsprüfer im **Jahresabschluss** (HGB)" — 134
  characters against 57 — and the delivered CV contained neither `Jahresabschluss` nor
  `Wirtschaftsprüfer` while the blind reviewer scored the role's first-named duty only
  partly met. Choosing between two qualifying sentences is a judgement, so the selector
  stops choosing: it offers up to three and the writer decides. The CV chain's digest
  ceiling rises with it, because widening per concept under the old ceiling buys the
  answering sentence by starving the others. Measured on the captured run: the answering
  sentence absent → present, represented concepts 8 → 9, +3.6 % on that writer prompt.
- **Fact pins, said plainly (#680).** The pin control changed what it says, not what it does. On the gaps page it is now a teaser card directly above the decision buttons ("Gibt es Fakten, die unbedingt in deinen Dokumenten stehen müssen?" · *Fakten festlegen*) instead of a "(0/10)" panel inside the job-ad block; the panel's title is the promise (*Muss in diesem Dokument stehen*), the counter appears only once a pin exists, a collapsed *Wie funktioniert das?* carries the explanation, each quote shows the profile entry it comes from, and target and fate are one chip (*Lebenslauf · enthalten*). The picker asks plain questions and skips the statement step for single-statement entries. A first-use explainer (*Bevor du Fakten festlegst*) with *Nicht mehr anzeigen* precedes the first pin. German says *festlegen* everywhere; *Vault* left the user-facing copy in both languages. Two incidental fixes: the at-cap tooltip rendered next-intl's error fallback, and the picker repeated a skill's name as its statement.
- **The reconciler stops losing an answer that opens with a denial, and stops crediting one employer's work to another (US311 step 3).** Three changes to the one prompt that writes your vault, each measured before and after on three models. Rule 9 said *"an answer that does not address the question contributes nothing about the question's topic"* and stated its own empty-output escape a second time; a model reading *"I have not worked with insulin in particular, but I have 15+ years at A, at B and now at C"* had two explicit instructions telling it to record nothing, and eight of eleven models measured took one of them. It now says a denial is about its own item and nothing else, and the escape is stated once. Rule 1 gained the missing instruction for a sentence naming several employers — bind each clause to the employer that clause names, never fold the whole sentence onto the one your profile happens to hold — which is the failure that would have credited fifteen years of work at two other companies to your current job. And every operation now states its required fields beside itself, including that they are required when merging into an entry that already exists. Measured on the harness (n=10 per shape, three input shapes): `z-ai/glm-5.3-flash` went from sub-par to qualified on the first change alone, and spent 48 % fewer output tokens doing it; `mistralai/ministral-8b-2512` went from sub-par to usable-with-caveats on the second. The prompt now carries a version header recording each rule change with the number it moved.
- **A reasoning model's thinking is never mistaken for its answer.** Some models emit a chain of thought inline, in front of the JSON they were asked for. That made the parse fail, and a failed parse on the vault path was swallowed as "nothing to merge" — your answer gone, with nothing on screen to say so. Every provider now strips the trace before parsing, on one shared implementation; Anthropic's thinking blocks and Ollama's `thinking` field route to the same place. The trace is never stored and never fed back into a later turn: it reaches only the developer debug log, which is off by default. A call that bills output tokens and returns no answer at all — a model that spent its whole budget thinking — is now reported as a truncation and retried once, instead of looking like a model that chose to say nothing.
- **`OPENROUTER_DISABLE_THINKING` stops costing you a wasted request on every call.** Some models refuse to have reasoning turned off and reject the request with an error; Applire has always retried correctly, but it re-sent the doomed parameter on every subsequent call. It now remembers the refusal for the life of the process, as the Requesty provider already did. If you run such a model — `z-ai/glm-5.3-flash` is one — the setting saved you nothing before and cost you latency and a higher chance of timing out; now it costs one wasted request per restart. The setting is a request the model may refuse, not a guarantee.

### Removed
- **`NGINX_PROXY_TIMEOUT` is gone from the documentation, because it was never read by anything.** Both READMEs and the old env template offered it; the reverse proxy's `proxy_read_timeout` is 300 s and is baked into the `applire-nginx` image. Keep `LLM_TIMEOUT` below 300, or bind-mount your own nginx config.

### Fixed
- **The README's CV-import example works as written.** It named a multipart field `files` with two documents; the endpoint takes one document in a field named `file` and answered the example with a 422. The example now shows `file`, says to post again for a second document, and names the terminal states to poll for (`ready`, `failed`). Found by the release's blind install test.
- **A cover letter could print its sign-off twice.** When the writer ended the letter text with "Mit freundlichen Grüßen" (or "Kind regards") as its own paragraph, the template printed it again above the signature. A final paragraph that is only a sign-off — alone or followed by the sender's name — is now dropped on both the generated and the agent-written letter; a sign-off inside a sentence is left alone.
- **Vault import hardening (ADR-041, ADR-084).** A CV that yields no readable name and shares no employer with your profile is now held and asked about (the same "Is this yours?" dialog as a name mismatch) instead of merging someone else's work history unasked — on every import route (browser upload, agent `import_cv`, LinkedIn/XING import); one employer in common and it merges as before. The text of an uploaded CV or import is now marked as data, never instructions, at every extraction, review and correction call that reads it, as job postings already were. The synchronous `POST /api/profile/upload` is documented as superseded by the async `POST /api/profile/import-jobs` for anything large or slow.
- **A cover letter edited by hand kept its paragraphs only on screen.** A saved letter body was rendered as a single paragraph in every template, so an edit in the Edit tab flattened the delivered letter. The body is now split on blank lines.
- **The truthfulness check now reads numbers written as "40k", "1.2M" or "200k".** A profile that said "~40k users" did not back a document's "40,000 users", so the check reported a figure as unbacked when it was not. Lowercase "m" after a number (metres, minutes) and units like "40kg" are deliberately not read as multipliers.
- **Taking out a disputed figure keeps the rest of the sentence.** When the truthfulness check disputes only a number, *Take it out for me* removes that number and keeps every other fact in the sentence; before, the whole claim was removed. The verdict lists its figures in a new `figures` field.
- **Adding something to your profile updates both documents.** *It's true, add it to my profile* on the CV now also re-checks the cover letter of the same application, and the other way round.
- **Editing a letter after a take-out no longer brings the wording back.** The letter's Edit tab started from the originally generated text instead of the saved one; it now starts from what you see. The letter status response carries the saved `section_overrides`. The letter's review panel is also reachable on a phone now.
- **The review tab no longer lists the job title or the employer's business as your unsupported claims (ADR-090).** A cover letter names the job it applies for and usually says what the employer does, and the keyword check read those words as things you claimed. *Take it out for me* on such a finding would have deleted the job title. Words that appear only in the target job title, in the employer's name, or (in a cover letter) in the clause that describes the employer (from the employer's name up to the next "I", "my", "ich", "mein"…) no longer count as an unsupported claim. They still count as present for the ATS coverage figures. *Take it out for me* now refuses, and points to *Let me edit it*, when the passage it would rewrite holds a job title or employer name, yours or the posting's, that contains the wording. New 409 reason: `take_out_unavailable_protected_name`.
- **A missing profile photo showed as a broken image.** When the stored photo file could not be read, the CV kept the raw file path and the preview drew a broken-image placeholder. The photo is now left out, and the log says the file is missing.
- **Importing a CV inside an application stopped at an error instead of moving on to the gaps (#677).** When the application flow showed the import step (a profile below the completeness threshold) and a job was attached, the hand-off to the gaps step called a route that was removed when gap analysis became a background job, and the page showed "Method Not Allowed". It now starts the gap analysis the same way the rest of the flow does, names it as a third progress step ("Comparing your profile with the job…"), and continues to the gaps page. If the analysis fails, your profile update is kept and a **Retry** button re-runs only the hand-off. Also: the frontend now sets a time zone for its date formatting (Europe/Berlin while the page is rendered on the server, your browser's own zone once it has loaded), which removes the `ENVIRONMENT_FALLBACK` error from the frontend log.
- **Your agent now sees the truthfulness verdict where it already looks, and a few install rough edges are gone.** The ATS report of a CV or cover letter (REST and MCP `get_cv_ats_report` / `get_cover_letter_ats_report`) carries a `truthfulness` summary: the verdict counts and `stop_and_fix`, true when the review tab lists an open finding — a claim the truthfulness check flagged or a job keyword your profile does not back, the same rows you see. No new check runs; it summarises the stored one, and when none is stored it says so (`available: false`) instead of reading as clean. The agent guide tells agents to stop and fix before sending. Setting an application to **Applied** now records the date when none is set, from the agent and from the dashboard and dossier status controls alike — the dossier then shows "Applied <date>"; a date you entered is never overwritten. The README has a copy-paste `mcpServers` block for Claude Desktop, Cursor and other MCP clients. The retention worker waits for the backend's database migrations on a first start instead of logging missing-table errors, and the `LLM_STRUCTURED_OUTPUT` description no longer states a stale operation count. An agent told a CV is too large for `import_cv` is now pointed at the async import, not the upload that times out.
- **Fresh-eyes pass on the same build (adversarial, 0 provider calls) and the blind agent-channel probe, all fixed before this shipped:** a confirmation parked before the option keys existed (pre-#669) could still write a denied skill on a refusal — such a record now matches the answer against its own options and re-asks like every other; the cover letter's final length-floor rewrite shipped text no reviewer had seen while the terminal-review check still said "pass", and a clean earlier verdict could bury a real finding — the check now judges the draft that actually shipped; a story figure written as "80 Prozent" counted as missing and raised a false demand — spelled-out percent forms are read like "80 %"; and the terminal-review diagnostic silently dropped findings past 1,200 characters — every finding is now named, shortened if it must be.
- **An import that only re-confirmed what your profile already said no longer reports as partial (#674, F-7).** Applire tells you after every CV or LinkedIn import whether everything landed, and it lists any incoming entry its merge did not write. Ten different things can put an entry on that list, and only some of them mean anything went missing — the most common one means the opposite: the reconciler recognised the entry as one your profile already carries under another name. The status was derived from the list simply not being empty, so a LinkedIn export whose only unwritten entries were two languages you had already listed came back as *partial*, and the agent guide then instructed an assistant to tell you what was missing. Nothing was. The status is now derived from the reasons that actually are evidence of loss — a rejected operation, a dropped summary, an answer that wrote nothing, content still held behind a question, an entry that could no longer be found — while the list itself keeps every fact it always did, now with a count of how many of them are losses. The agent guide says which reasons are bookkeeping and must never be reported to you as missing.
- **“Neither” is now an answer Applire can hear — and a refusal is never read as a yes (#730).** When two of your skills share a word, Applire asks whether the new one belongs on its own or should be folded into the one you already have. Both answers added something, so declining the whole question was only possible by writing it in your own words — and that is where it went wrong: a sentence like *“please do not add it as a separate skill and do not merge it either”* contains the word *separate*, and Applire matched on that word. The skill you had just refused went into your profile as confirmed, every later check read it as your own attested fact, and it was printed on a CV. Two things changed. The question now offers a third answer — “Neither — don’t add it” — in German and English, and choosing it writes nothing. And an answer that is none of the offered options no longer decides anything at all: Applire says your answer matched none of them, changes nothing, and asks again. That holds on both places the question can be answered — in the interview and from your profile review — and over the agent channel, where the reply now carries the options and their meanings so an assistant relays your choice instead of describing it.
- **A gap in your cover letter no longer stands alone as a flat "I have not" (#732, #731).** On a real application the letter named two things the candidate had not done in one bare sentence, directly after a sentence listing their achievements — and two independent reviewers reading it blind both declined the application on that single sentence, while both also called the document *refreshingly honest*, one of them saying it made him trust every other claim in it. So the honesty is not the problem and it stays: what changes is where and how it is said. Applire had a rule for the inside of that paragraph — name the gap, then the strength that carries over — and the delivered letter obeyed it. What it had no rule for was the shape you actually read: a gap and the strength that transfers now belong in the SAME sentence, the way you said it yourself in the interview ("I have not done X, but I have run Y for eleven years"), never split into a negative sentence and a separate list of strengths further down, and never as a standalone negative directly after a sentence about what you can do. Applire also now prefers, in that order, a claim scoped to what your record really carries, then the argument that your adjacent experience transfers, and names the gap plainly only where neither is true. Measured on a run of the real writing path: every delivered gap sentence now carries its own transfer clause, where none did before, and the letters disclose more rather than less. **And the second finding of that run (#731) closes on the founder's reading of the same letters:** a capability you denied can still be named when it is part of a system you own — "I manage an AI automation use case using … RAG methods" — because the vault genuinely records that system. The writer and the letter's reviewer are now told that a reader credits the owner with the technology named, so such a sentence is written as a scoped claim: what you do own, with the part that was a colleague's attributed to them in your own words. Measured on the real writing path: both delivered letters carry the limit ("I have not personally built a retrieval pipeline …; my system engineer owned the embedding and reranking work") next to the mention, where the 2026-09-20 letter carried the mention alone.
- **The match percentage now tells the same story as the table underneath it — and an honest "no" is allowed to cost you something (#675).** Two halves of one number. First: when you answered interview questions, Applire recomputed your match and then quietly refused to let the headline fall, while the per-requirement table beside it was always rewritten from the fresh result. So the big number and its own explanation could disagree — one recorded run showed 64% above a table that adds up to 63% — and every further answer widened the gap. Worse, the refusal applied to the one case the product exists for: telling Applire you do *not* have something could never lower your score, although a denied requirement earns exactly nothing. Now the headline and its table are published together or not at all, so they can no longer contradict each other; a recompute that records a denial is never held up and the number drops with it; and the guard that stops a score wobbling downwards for no reason survives only where you added evidence, where it moves the whole row rather than the headline alone. Second: the requirement list that number is measured against stops counting things you cannot evidence. A posting's degree line, a field of study, "English" (which has its own field), "Presentation skills", "Proactive approach", the employer's own product name, and the same concept listed twice in two capitalisations were all landing among the required skills — 45 to 53 entries from a 2.6k-character advertisement, inflating the denominator, the gap chips, and the interview agenda, which spent a paid question eliciting "Presentation skills". Measured on that posting over six runs each before and after: the non-skills go from 9/8/8/5/9/3 per run to none in five of six, and a duplicate entry can no longer be stored at all. Third: the one requirement in that list that IS a real bar — a degree, a completed course of study — now has a field of its own instead of either inflating the list or disappearing. Applire stores the posting's own education sentence as it is written and shows it beside the role and the company; it is not a skill, it is not scored, and Applire does not judge whether you meet it — it shows you what the advertisement asks. Fourth, and one layer down: the alternative spellings Applire records for each requirement — the words it looks for in your documents — had no rule saying they must be names of competences, so bare nouns lifted out of an advertisement ('roadmap', 'vendor selection', 'AI automation use case') could travel all the way onto your CV's skills line, where a blind reviewer read them as keyword stuffing. They now have to read as something a person could claim. The same list is also where a requirement's own parts belong — 'vector databases' and 'retrieval pipelines' under 'RAG methods' — because that is the only way telling Applire "I have not built a retrieval pipeline" can stop the broader requirement being claimed for you. Measured over eight runs each side: the bare nouns drop from 38 to 10, and the requirement's own parts are recorded in half the runs instead of a quarter — better, and openly not finished.
- **Applire no longer tells you a good CV was delivered unreviewed (#672).** The last step before your CV ships is a review over the finished document, and when it runs out of rounds Applire reports what the reviewer still had open. It was reporting the wrong thing: the reviewer reads one draft, the corrector then rewrites it, and the version you receive is that rewrite — which no reviewer has read. So the four honesty problems a real run had **already corrected** were listed as still open, and the document was called "delivered unreviewed". Measured on every recorded review of the last month: in 46 of 46 cases where the review ended with something open, the corrector had already acted. The report now answers the one question it can answer — is the document you received the one the reviewer read? — and says *unverified, and here is what the reviewer had raised* when it is not, *open* only when the findings really do stand against your document, and *clean* when the reviewer approved it. Every finding is still named, in full: the check was wrong, not unnecessary.
- **Your strongest story stops being left out of your CV in silence (#672).** When an interview elicits a signature story — the concrete one with a number in it — Applire's writer is told, in so many words, that the story's measured figure must appear in the document. Nothing checked whether it did. A run in which the story was elicited, recorded and then simply not written produced a CV that two independent blind reviewers both faulted for having "no concrete example"; the example was in the vault the whole time. The final review round is now handed the plain fact — this story's figure, the job it belongs to, and whether it is on the page — and can send the document back for it. Truth still outranks it: if the figure cannot be placed without breaking one of the honesty checks, that is reported instead, and no number is ever invented.
- **The skills line stops listing pieces of your sentences (#672).** "application processes", "enterprise-scale", "vendor selection", "System Owner" — phrases lifted out of your own bullets, standing among your skills as if they were competences. Applire's writer is already told that a skill is a named competence, tool or method and not a requirement phrase or a job title, but nothing downstream ever looked: the one existing guard only removes phrases echoed from the job ad, and the reviewer had been told explicitly not to question a skill it could ground anywhere in your profile. The final review round now receives the list of skills entries that match nothing your profile names as a skill and appear word-for-word inside your own summary or bullets, and decides per entry whether it is a competence or a fragment. An entry your vault genuinely names is never touched.
- **A skill you told us you do NOT have no longer counts as keyword coverage (#672).** The ATS panel lists which of the posting's keywords your document contains. Two of them — "Agile methodologies" and "DevOps" — were listed as present on a CV where the same run had recorded you explicitly denying both; one of them appeared only inside an honest sentence saying so. The keywords are still listed as present, because they are literally on the page and a recruiter's filter will find them, but the ones you denied now appear on their own line saying so, so a denial can never read as a win. Whether the sentence around such a word is an honest mention or a claim stays the Truthfulness Oracle's question, not the ATS panel's.
- **Your cover letter is no longer accused of a mix-up it did not make (#697 line 24, blind review 2026-09-19).** A letter paragraph usually names the employer once and then keeps going — "At X I did A. B and C build on that." Applire reads the later sentences as belonging to X too, which is right, and that is how it finds the evidence for them. But it also used that carried-over employer to accuse: a sentence that named nobody at all could be marked *misattributed* — "rendered under a role it does not belong to" — while the evidence the report itself printed underneath came from exactly the right job. The sentence names no role, so there is no role for you to have got wrong. Such a sentence is still checked against the carried job's evidence, it simply can no longer be accused; the report now also shows that the employer was carried over rather than stated, so you can see why. A sentence that names its own employer is judged exactly as before.
- **The skills line stops echoing the job ad, and stops disowning your own words (blind review 2026-09-19).** Two halves of one problem, both visible on the same CV. Bare nouns lifted from the posting — "Gruppe", "Vertrieb", "Produktion" — were landing among your skills, and Applire's own truthfulness check waved them through because those letters happen to occur inside real words in your profile ("Vertriebsreporting", "Produktionsstandorte"). A hiring manager reading the result blind called it keyword stuffing without evidence. At the same time the check marked "Produktionscontrolling" as having no backing, although the posting's own vocabulary list records it as another word for the "Werkscontrolling" your profile states three times. A skill now has to appear in your profile as a whole word, not as a fragment inside a longer one; where the job and you use different words for the same thing, the job analysis already says so and the check follows it to the sentence in your profile that proves it, and cites that sentence. And a noun that the posting merely mentions in passing is no longer added to your skills line at all — the step that used to re-add these ran after the check that drops them.
- **A job description fetched from a URL is now the posting, not the page (#722).** On a logged-out job board the posting sits in a `<main>` it shares with a sign-in box and a "similar jobs" rail, and Applire stored all of it: on one captured page 11,775 characters of which the posting was 5,547, the rest being a login form and ten other employers' job ads with their titles, locations and salaries. Everything downstream reads that text as the employer's own words, so the writer's input view could end up quoting another company's advertisement as this job's requirement — and because the rail is re-shuffled on every fetch, Applire could never recognise the same posting twice. The extractor now looks for the posting's own container and, on boards it does not recognise, trims a page wrapper down to the block that actually carries the advertisement; a posting laid out across several sections is left whole. Measured on that page: 26 mentions of "(m/w/d)" down to the posting's own 2, and no foreign employer left in the text.
- **The gaps page no longer labels a group of gaps more or less urgent than its contents (#675).** Each cluster of related gaps carries a B or C label that decides how the interview prioritises it and how an agent is told to treat it — and that label was asked of the language model although Applire already knew the answer from its own analysis. Across every recorded clustering call, 53 clusters carried a label that contradicted their own members, every one of them understating urgency; one recent run went the other way and even listed a demonstrated strength among the gaps. The label is now computed from the members, a strength is refused as a member of a gap cluster, and the model is no longer asked for something it cannot know better than we do.
- **Answering "where does this belong?" now moves the sentence (#723).** When Applire is unsure which employer a sentence from your interview answer belongs to, it holds the sentence and asks. Answering that question recorded your answer and nothing else: the held sentence was not written to the employer you named, not written back to where it was, and not reported as dropped — you were told your answer was recorded, and the fact was in none of your roles. All three answers now write. *Move it* appends it to the employer you named; *keep it here* appends it where it was; *discard* drops it and says so on the receipt. If you have several roles at the employer you named, Applire places it by a year the sentence itself carries when exactly one of those roles covers that year, and otherwise asks one more question naming the roles — it never guesses which of your positions a fact belongs to. No answer can leave a receipt that mentions no outcome any more: every path leaves either a change to your history or an explicit line saying what happened to the sentence and why.
- **The question is asked about the whole clause, not only the sentence that repeats an employer's name (#723, #674).** Two halves of the same guard. Where one sentence of your answer is clearly about another employer, everything the same answer put on that entry is held and asked about together — previously only the sentence that happened to repeat the employer's name was held, so its siblings (and the technologies named with them) were merged silently under the wrong role. And where Applire's own reading of an answer already splits it across several employers, it stops second-guessing that split: on a compact answer naming three stations it used to ask about correctly-placed sentences 23 times over 80 recorded runs, because two of the three employers were named in words it could not match to your profile. Measured on the same runs, those questions drop to 4 and the check that reads a sentence's own words is untouched.
- **A second CV in another language is no longer reported as partly lost when it was not (#674).** Importing a German LinkedIn export onto an English profile said items "did not reach your profile" while the same receipt recorded writing them: the check that decides whether an incoming entry was carried required one identifying field to match exactly, which a translation can never do — a university named with its city suffix on one side and abbreviated on the other, a degree named in German on one side and English on the other. It now also counts an entry as carried when Applire correlated it with an existing entry by that entry's own id and wrote its value, which is the same judgement it already honours elsewhere. An entry nothing correlated is still reported, unchanged.
- **A German CV no longer ships English sentences from an English CV (#724).** If your saved career history is in English and you apply for a German-language job, Applire writes the CV in German — but four steps that run *after* the German pass used to put your own English text straight onto the page: sentences restored from your history to cover a required skill, the `Branche:` line under each role, projects copied across untouched, and a required skill added back in its English spelling next to the German one you already had. On a real application that meant four English bullets among fifteen and an English industry line on every role, and both reviewers in the blind hiring panel said the document read as unedited. Those four steps now run **before** the language pass, so everything they add is translated with the rest of the document. Nothing is rewritten in your saved profile — only the document changes language, and the sentences still come word-for-word from what you recorded. The CV report also gained a **document language** check that fails when anything on the page is in the wrong language, because the reviewer that used to catch this ran out of rounds and the CV was sent anyway.
- **A project is listed once, in the right place (#672).** A project your history ties to a job showed up both under that job and again in a separate PROJECTS section, restating the same numbers two or three times; the report flagged it and the CV was sent anyway. Each project now renders in exactly one place — inside the role it belongs to, keeping the tailored wording — and a project tied to no role still gets its own entry.
- **The skills line no longer shows the same skill twice in two languages (#672).** With a bilingual profile, 'Große Sprachmodelle' and 'Large Language Models' could both appear: the step that makes sure a required skill is not missing added it back in your profile's own spelling, after the duplicate check had already run. It now goes through the same language step as everything else, so the two forms become one chip. Your saved profile keeps both spellings; only the document picks one.
- **Interview: a confirmation re-rendered after an answer keeps its language and its option keys (#669 residual, found by the close-out delivery run).** A skill-namesake confirmation (e.g. "SAP MM" against an existing "SAP") that was re-shown after the candidate answered a preceding confirmation in the same turn silently fell back to English and lost its stable option keys — a German "zusammenführen" answer could then resolve through the legacy English substring matcher and add the skill instead of merging it. Fixed at all three sites that could emit an unrendered or unkeyed confirmation (the interview's queued-confirmation promotion, the hard-question-ceiling completion path, the Mode C profile-enrichment door); one seam test per site, mutation-killed.
- **CV writer: the ADR-072 sole-carrier tier no longer reads a text-flattening artefact as coverage (#415 follow-up, adversarial pass).** Two unrelated structured-section entries (e.g. two certifications) or two unrelated bullets whose joined text spelled a claimable concept across their boundary could make the deterministic tail delete a CV's only real evidence for that concept, or withhold a legitimate demand exemption. Fixed at the six corpus-join sites feeding the tier (`cv_gap_hints`, `cv.py`, `cv_budget.py`) through one shared `ats_audit.join_corpus_fragments` primitive (a record separator that survives normalisation); one seam test per site, mutation-killed.
- **The CV no longer loses the only sentence that evidences a skill it lists (#415).** Two parts of Applire disagreed about what "the only place this appears" means. The pass that trims a role to its bullet ceiling asked whether a concept appeared anywhere in the document — and a one-word entry in the skills list counted, so the sentence behind it looked expendable. The report that tells you whether your claims are evidenced asks whether the concept appears in an actual work-entry or project bullet, where a tag does not count. On a real run the cap removed the candidate's only ISO-9001 sentence and the delivered report then flagged ISO 9001 as claimed but not evidenced — each pass correct by its own rule, the document worse for it. Both now read one corpus: the work history's own sentences plus the sections a CV renders as their own block (languages, certifications, education), which a recruiter does read as evidence. A skills tag is not evidence, and a bullet that only restates one is still not protected. Your per-role bullet ceiling and your page count are unchanged — this changes which bullet is cut when a role is full, never how many; measured on the run that reported it, the sentence is kept, the page count is identical, and what goes instead is a figure that answers none of the posting's stated requirements. When a role genuinely has more must-keep evidence than slots, something is still cut and the log now names both the budget that squeezed and the coverage that paid, instead of deleting in silence. Also finished here: a bullet the coverage check asked the writer to add in a round is no longer deleted in that same round — one of the two demands that produce such a bullet was already protected, the other was not, so the loop could ask for a sentence, delete it, and ask again.
- **Importing a German LinkedIn export no longer reports every position as "not carried over" (#713).** The quality check behind the agent door's CV import and the LinkedIn import insisted that dates appear exactly as written in the source, so it rejected `2024-12` for "Dezember 2024". Its retries rewrote every date into German month names, and the import's own check could then match none of the positions, although all of them had been merged. The check now accepts a date in the profile's `YYYY-MM` form and only rejects a year or month the source does not state — the rule the browser upload's check has used since June.
- **A re-import no longer reports a position as "not carried over" when its title is already stored as that position's alternate title.** The same German LinkedIn re-import still listed two positions whose employer it names differently ("Varena" for "Varena Diagnostics GmbH"). The import's check now also counts a position as carried when exactly one stored position started in the same month, has the incoming title among its alternate titles, and shares a word of the company name. Translated degrees and positions without a stored alternate title can still be listed; those are planned for the next release.
- **The Admin page no longer reports a working LLM provider as down.** The provider check sends one tiny test call. The model stops on that call's token budget, which the check misread as "provider did not answer", so `GET /api/ops/health` reported `provider: down` — and the whole instance as down — while the provider answered every check in under a second. A stop on the budget now counts as an answer, and the check allows 16 tokens so that most models finish on their own and the check costs one call instead of two. Found on a self-hosted instance during release testing.
- **A second CV in another language no longer reports every translated entry as "not carried over" (#707).** After a German CV, an English one restates the same skills, languages and degree under English names — `English` for `Englisch`, `Machine Learning` for `Maschinelles Lernen`. The reconciler recognised them (identity is semantic by rule) and, correctly, wrote nothing, but its only way to say "already there" was silence, and the import's post-merge check cannot tell silence from dropping: the section callout listed nearly every entry of the second CV and told you to add them back, which is how the check would have created the duplicates the merge had avoided. The reconciler now has an operation for exactly this — *this incoming entry is that existing one* — and the check reads it: an entry the model bound to an existing entry counts as carried. The binding leaves its own line on the profile's history ("Recognised as already present: English → Englisch"), deliberately not as a change, so a restatement never closes an interview gap. The callout now says the remaining entries were *not confirmed* as carried over and asks you to check for them under another name first. Nothing in the vault changed for this fix; the prompt change was measured on the model matrix before it shipped.
- **The "not retained" overlay names every item, grouped by section, with one way in per section (#705).** After a second CV upload the Health hub's overlay said how many extracted items were not carried over, named at most three, and its single button landed on one of the affected sections at random. The health assessment now carries the full receipt (section, label and reason per item, never capped); the overlay lists it grouped by section with the reason per group and a "go to the section" action per group, and the section it opens shows a dismissible callout naming exactly what the import did not carry over there.
- **One lost import is one Health card, not two.** The same not-retained items showed as a red "critical" accuracy card and a yellow "review" not-retained card, with different resolution paths. When a merge record carries the not-retained receipt, the older loss detector defers to it; a record from before that receipt existed keeps its loss card, and the low-confidence check is unchanged.
- **An agent that hands Applire the CV it just generated no longer has that handover quietly ignored (#676).** The workflow records which CV belongs to which application. It accepted the CV's id at the step that produces the CV, stored nothing, and answered as though everything had worked — so the application kept reporting that it had no CV until the id happened to be passed again at the final step. The id is now recorded at the step that produced it, and the step still works without one, because that is the step you enter in order to generate the CV in the first place. Anything an agent passes that the workflow has no place for now comes back as a stated notice on the response instead of disappearing, and the agent guide says in plain words which id belongs to which step — and that the cover letter needs none, because it files itself.
- **An agent no longer tells you your second CV was lost when Applire recognised it (#674).** When a translated CV restates something the vault already holds — `English` for `Englisch` — Applire records that it recognised the entry rather than writing it again. That receipt reached the profile history page and no further, so an assistant working through the agent channel saw entries missing from the list of changes, no explanation, and reported them to you as data loss. The import summary, the profile health read and the testimony door now all carry it. The import summary names only what you submitted and what section it was recognised in; the vault's own wording for the entry ("English → Englisch") comes from the health read, which is the door that is allowed to quote your vault back to you.
- **The truthfulness report stops marking an honest "I have no experience with X" as unverifiable (Oracle collector #697, lines 15 and 20).** A cover letter that names a gap in the candidate's own words asserts nothing the profile could confirm — the vault holds no evidence of absence — and Applire has routed such a sentence to *not applicable* since v0.32. Which sentences counted was decided by one list of phrases, and four shipped letters in a row stated their limit in wording the list did not carry ("… habe ich keine Erfahrung", "… fehlen mir", "… gehört nicht zu meiner Rolle"): each was graded *unverifiable* instead, so the more honest letter scored worse. The sentence classifier that already reads every letter sentence now has a fourth answer for a stated limit, alongside employer facts and letter courtesy — phrasing-independent, and still conservative: a sentence that names a gap *and* claims something positive ("I did not own the budget, but I prepared the investment case") stays fully checked. The phrase list keeps its job for an instance whose model is unavailable, and learned the three registers the shipped letters used. Measured: the four shipped limits move from *unverifiable* to *not applicable*, and seven affirmative sentences carrying a negation word ("… so that no rework was needed") stay checked, 30 runs out of 30.
- **A truthfulness report no longer names the wrong employer for a sentence that names its own (Oracle collector #697, line 16).** When a letter shortens a company's name ("Bei Rasselstein" for *Rasselstein Umformtechnik GmbH*) and the profile holds two roles at that company, Applire could not decide which role the sentence meant — correct — but then treated the sentence as naming *no* employer at all and attached it to the previous sentence's employer. One shipped report showed a Rasselstein sentence filed under Weberit and called it verified; another accused an honest sentence of misattributing its evidence, on the same false premise. A sentence that names an employer is now recognised as naming one even when the mention is too short to resolve: it carries no employer id at all, and the report says what it can prove instead of guessing.
- **Fresh-eyes pass on the same night (adversarial):** a posting split across two sibling page blocks is no longer cut to one of them at either extraction arm; an answer to a "where does this belong?" question that matches no offered option parks the held bullet with a receipt instead of losing it; a soft-deleted document id is refused by the workflow instead of being recorded.
- **Two more cross-language residuals caught by the E2E tier on the same build:** on an English profile rendered as a German CV, a two-word "Branche" line is now translated like the rest (it used to slip under the per-item language check), and a skill the writer had already listed in the profile's own spelling is no longer added a second time after the language pass translated it.
- **A German CV no longer ships one work bullet twice, once in English from the profile and once in the writer's own German wording:** on a profile whose language differs from the document's, the final restore step used to re-add a profile bullet it could not recognise in its translated form; it now remembers what the writer already covered before the translation pass and logs a genuine miss instead of pasting the original.
- **Flow endpoints resolve a flow for its owner only.** `GET /api/flow/{id}/state` and `POST /api/flow/{id}/advance` resolved the authenticated caller but never checked it against the flow's owner, so another authenticated user's request is now answered as not found, as the profile and job routes already did.

### Upgrade notes
New and re-meant environment variables in this release. Nothing here requires action on an existing install — every default reproduces current behaviour.
| Variable | Code default | What it does | Required? |
|---|---|---|---|
| `POSTGRES_USER` | `applire` | Database user; the compose file feeds it to postgres and to `DATABASE_URL`. | optional |
| `POSTGRES_PASSWORD` | `applire` | Database password. Set it on any host where the database port could be reachable. PostgreSQL reads it only when the data volume is first created — see `docs/SELF-HOSTING.md` §Secrets before changing it on an existing install. | optional |
| `POSTGRES_DB` | `applire` | Database name. | optional |
| `NOTICE_AUTO_DISMISS_SECONDS` | `30` | Seconds before an unattended in-app notice pop-up hides itself; `0` = never. Instance-wide, served read-only on `GET /api/settings` as `notice_auto_dismiss_seconds`. | optional |
| `APPLIRE_TOPOLOGY` | `production` | Which compose topology this instance runs. Set by `docker-compose.override.yml` to `dev`, never by hand; surfaced as a startup WARNING and on `GET /health`. | do not set |
| `OPS_DISK_FREE_WARN_PERCENT` | `10` | Free space on the uploads filesystem, in percent, below which the ops health endpoint reports a warning. | optional |
| `OPS_RETENTION_INTERVAL_SECONDS` | `86400` | How often the retention worker is expected to run. The ops layer warns after more than two of these without a run. | optional |
| `OPS_RETENTION_ANOMALY_FACTOR` | `10` | A retention deletion counter is flagged when it exceeds this multiple of the median of previous runs. | optional |
| `OPS_RETENTION_ANOMALY_MIN_RUNS` | `3` | How many previous retention runs must exist before the anomaly check runs at all. | optional |
| `OPS_RETENTION_RUNS_KEEP` | `90` | How many retention-run records to keep. 0 = keep all. | optional |
| `OPS_BACKUP_WARN_DAYS` | `30` | Days without a successful backup before the ops health endpoint warns. Requires `scripts/backup.sh` to have run. | optional |
| `OPS_ERROR_WINDOW_MINUTES` | `60` | Rolling window for the ops error-rate counter. | optional |
| `OPS_PROVIDER_PROBE` | `both` | Which checks the instance runs against your LLM provider: `both` (default), `reachability` (a tiny test call, about 96 a day), `credit` (reads your balance where the provider offers one — costs nothing), or `off`. | optional |
| `OPS_PROVIDER_PROBE_INTERVAL_MINUTES` | `15` | Minimum minutes between two provider probes. | optional |
| `OPS_PROVIDER_CREDIT_LOW_THRESHOLD` | `1.0` | Remaining provider credit below which the ops health endpoint reports 'low'. Only providers that publish a balance (OpenRouter, Requesty) can report anything but 'unknown'. | optional |
| `OPS_REFRESH_SECONDS` | `60` | How often the backend recomputes its own health picture in the background, so the log warning and `/health`'s ops summary do not wait for someone to open the dashboard. | optional |
| `LLM_USAGE_TRACKING` | `on` | Whether every LLM call records its token counts. Numbers and ids only — no prompt or answer text is ever stored. | optional |
| `LLM_USAGE_RETENTION_DAYS` | `365` | How many days token-usage records are kept. 0 = keep forever. | optional |
| `LLM_STRUCTURED_OUTPUT` | `auto` | **On by default.** `auto` sends your model the reconciler's operation vocabulary as a JSON schema alongside the prompt, on the one call that writes your vault. It costs about 2,300 extra input tokens per interview turn. An endpoint without schema support rejects it once and Applire falls back to plain JSON mode for that process; the turn still completes. Set `off` to save the tokens. | optional |

This release runs Alembic migrations `0057`–`0070` on backend startup; no manual step.
Two are user-visible: `0065`/`0066` add the document signature and its per-document
on/off override, and `0067` makes `job_analyses.seniority_level` nullable — `NULL` now
means the posting states no tier. The rest (`0057`–`0064`) are internal.
`0068` gives a posting's formal education bar its own field (`job_analyses.education_requirement`): a stated degree is no longer split into skill keywords that no answer could ever cover. **A posting analysed before this release keeps its old reading** — re-run the job analysis to move a degree out of its gap list. `0069` lets the gaps page say "your profile changed since this check" (`gap_analyses.gap_inputs_fingerprint`), and `0070` keeps the review decisions on a generated CV or cover letter on the server (`review_state`); both are additive with no backfill.

**`docker-compose.yml` changed:** the retention worker now waits for the migrated backend (`depends_on: backend: condition: service_healthy`), so a first start no longer logs a missing-table error from the worker. Optional — fetch the new compose file from this release if you want it; an existing file keeps working.

**Re-meant since your last release** — these keep their names and no longer mean what they did:
| Variable | Changed in | What changed |
|---|---|---|
| `INTERVIEW_MAX_QUESTIONS_TARGETED` | 0.41.0 | It is now a **cap** applied on top of a budget derived from the session's own gap plan, not the budget itself (ADR-080). Setting it below the derived budget truncates interviews on gap-rich jobs. This shipped in v0.41.0-beta without a changelog line; it is recorded here so the instance's own upgrade notice and this file agree. |
| `INTERVIEW_MAX_QUESTIONS_GUIDED` | 0.41.0 | Same change, for guided (MODE B) interviews. |
**Not re-meant, but worth knowing** — `OPENROUTER_DISABLE_THINKING` and `REQUESTY_DISABLE_THINKING` keep their names, their `false` defaults and their meaning. What changed is the honest description: they are a *request* the model may refuse. On a model that mandates reasoning the setting saves nothing, and until this release it cost a rejected request on every single call. `LLM_MAX_OUTPUT_TOKENS` likewise keeps its meaning — but on a reasoning model, note that it caps the budget the answer and the thinking *share*, so setting it low on such a model can leave no room for the answer. The generated `.env.example`'s suggested model ids also changed — `MISTRAL_MODEL` from `mistral-medium-latest` to `mistral-small-latest` and `OPENROUTER_MODEL` from `mistralai/mistral-medium-3` to `mistralai/mistral-large-latest` — an existing `.env` that already sets these is unaffected; `REQUESTY_MODEL`'s suggested value did not change.

## [0.41.1-beta] – 2026-09-06

The Stracciatella release, published as this patch on top of the unpublished
v0.41.0-beta candidate (everything in that entry ships here). Three founder rulings
of 2026-09-05 land as code: ADR-076 clause 6's rank gate engages on the CV drafting
loop, the agent door's provenance mark says what Applire can attest, and the mark no
longer names the operator's model provider.

### Changed
- **The CV coverage rank gate now engages on the drafting loop (ADR-076 clause 6).**
  `cv_coverage_budget`'s occupancy measure read `work_history`, but the two reviewer
  chains that review the writer's PROSE draft — `cv_tailoring` (the drafting loop)
  and `cv_language` — hand it a draft whose work list is named `work`. It therefore
  measured 0 bullets on every round of both loops, `under_pressure` was permanently
  false, and no below-rank coverage demand was ever withheld; only
  `cv_terminal_review`, which reviews the composed document, ever saw a real
  occupancy. The measure now goes through the same prose/composed adapter the
  under-claim signal uses, moved to the module that owns the narrative-corpus rule
  so both readers share one definition of narrative space. Measured on the
  2026-09-05 delivery run: 31 of 31 captured drafting-loop rounds measured 0 before
  and their true bullet count after.
- **A document rendered through the agent door is marked composite (ADR-085).**
  A CV or cover letter whose content the caller's own agent supplied verbatim
  through the BYOI door now carries `DigitalSourceType =
  compositeWithTrainedAlgorithmicMedia` — Applire rendered it and cannot attest its
  authorship. The mark is derived from the persisted row's `origin`, so it is
  correct on the PDF and on the `.docx`, on the first download and on every later
  one. Documents Applire's own writer produced are unchanged.

### Removed
- **`modelProvider` is no longer part of the provenance mark (ADR-085).** The XMP
  packet's `applireAI:modelProvider`, the PDF Info dictionary's `/AIModelProvider`
  and the `.docx` `AIModelProvider` custom property are gone. The mark carries the
  generator, its version, the timestamp, the `DigitalSourceType` and the marking
  spec — which is what Art. 50(2) asks for; which model vendor produced the text is
  the deployer's business, not the document's.

## [0.41.0-beta] – 2026-09-05

The Stracciatella release candidate: the document gets the screen and the
findings get the user's questions, the job posting is treated as data, every
delivered document declares its provenance, and the review loop learns to say
what it could not finish. Seven work packages, one database migration (0060).

> **Completed 2026-09-09.** As first written, this entry covered only the release
> candidate's seven work packages (PR #663). Roughly ten pull requests merged
> between 2026-08-31 and 2026-09-04 shipped inside the same tag and were in no
> entry at all — including the Word export, which is a headline feature. They are
> folded into the sections below and marked *(backfilled)*. Found while writing the
> release announcement, by reading the commit range instead of the changelog.

### Added
- **The document review surface (E058)** — the generated document is the largest
  thing on the screen; what the system found about it renders as four questions in
  a fixed order (in the document but not in my profile · missing although my
  profile covers it · missing and not covered · is the craft sound) headed by one
  verdict sentence whose number is the count of rows actually rendered. Two
  reading modes over one data model, `overview` and `guided`, with `auto`
  following the document (guided while it still has unwalked findings, keyed on
  the generated-document id). Group 2 names the length trade and the three
  existing handles instead of offering a fix that would lie. A producer that did
  not run reads as *unknown*, never as zero (US299–US302; ADR-081, amended;
  migration 0060 `user_settings.review_mode`).
- **Untrusted job-posting text is data, not instructions (ADR-084)** — one
  boundary helper marks the posting and every posting-derived string at all 33
  points where they enter a prompt, in two forms (a fence for contiguous
  third-party text, a provenance note for blocks that interleave our own rules
  with posting terms the writer must reproduce verbatim); MCP tool results that
  hand posting-derived text to the user's agent carry an `untrusted_content`
  marker; a 12-posting injection corpus with benign twins is the measurable
  control in the real-provider tier (#445, #446, #447).
- **Every rendered document says, machine-readably, that AI made it (ADR-085,
  EU AI Act Art. 50(2), in force 2026-12-02)** — an indirect XMP packet (IPTC
  `DigitalSourceType = trainedAlgorithmicMedia` plus a documented `applireAI`
  namespace) and Info-dictionary duplicates on every PDF, applied at the single
  render seam below all templates, both languages and both doors; the `.docx`
  export carries the same claim in OOXML custom properties and finally a Title.
  The mark records the generation event and nothing else; downstream
  re-processing strips it, which is documented and pinned rather than hidden
  (#577).
- **The review reports whether the review finished** — a `terminal-review` check
  on the CV and cover-letter reports carries the terminal review's own outcome
  (approved / exhausted / cycle) and its unresolved findings, carried forward
  across re-audits so an edit cannot launder an exhausted review; a
  `narrative-evidence` check on the CV names claimable, JD-relevant concepts the
  document carries only as a skills tag (#563, #542; ADR-039 amended).
- **Under-claiming becomes a bound signal (ADR-076 clause 5)** — a claimable
  concept present in the vault and absent from the CV's narrative enters the
  terminal review round as an issue the corrector must act on (bounded to the two
  highest-weighted, satisfied only by a bullet or sentence, never by a tag), riding
  the ADR-083 transport; exhaustion disposition ship-and-report (#542).
- **The terminal review asks the whole-document questions (ADR-076 clause 9)** —
  named checks for claim balance and voice (mechanical uniformity as the tell),
  visibility-only, one finding per document; a reviewer replay went from 0/5 to
  5/5 on the blind panel's own tells with zero findings on a clean document (#545).
- **Applire installs on a phone and receives a shared posting (E040, US229)** —
  a web-app manifest, icons and a service worker that caches the app shell and
  nothing the user owns (`/api/` and `/static/` are never cached, so no Cache
  Storage entry can outlive the retention TTLs); an Android `share_target` and a
  `?jd_url=` / `?jd_text=` deep link prefill the Quick Tailor intake — prefill
  only, analysis stays user-triggered. A posting URL shared from Chrome or
  LinkedIn arrives inside `text`, and is recognised there (ADR-050 amended).
- **The remaining pages work at 390 px (E040, US230)** — profile hub, My Documents
  and the application dossier stack single-column; the mobile lane's overflow
  predicate was rewritten so it can fire (the old body-scroll assertion could not,
  and had hidden a squeezed language chip and a clipped Expires column). The CV
  page's real editing surface opens and saves on a phone, and a sentence that
  told mobile users to use a computer — which also pushed Save behind the
  keyboard — is gone (US228, edit/save half; reorder is not claimed).
- **The Word export — an editable working copy of every document (E057)**
  *(backfilled)* — CVs and cover letters download as `.docx` alongside the PDF,
  rendered by a dedicated `office_export` package straight from the tailored data:
  no HTML, no template engine, no subprocess, and no tables, text boxes, positioned
  frames or borders, verified by direct XML inspection. The layout is built for
  editing rather than for reproducing the seven PDF designs — the measurement
  behind that choice is that automated checks could not separate the two designs
  that survive conversion from the five that do not, only looking could. Both
  files carry the same truthfulness and ATS audit, and the download states that
  edits made afterwards are not re-checked (US296–US298; ADR-079; #642).
- **A GitHub Sponsors link and a "Support the project" section** in both READMEs
  *(backfilled)* — the first funding surface the project has had (#572).

### Changed
- **The DO-NOT-CLAIM list can no longer contradict the profile beside it** — the
  persisted Keyword Ledger is re-derived against the current vault at every
  generation and report read, so a term the vault has learned since the analysis
  is not forbidden to the writer and enforced against the candidate's own words
  (#592; ADR-048 amended). A coverage demand now names the position that owns the
  evidence, so a corrector cannot weld a term onto the wrong employer (#525).
- **The cover letter names the employer once per paragraph, not once per
  sentence** — the position-anchoring rule in the writer, the shared reviewer
  check, the corrector and the condense prompt is rescoped from "every sentence
  carrying a figure" to "the first sentence of an employer run in a paragraph";
  a false justification (a guard that has not dropped unanchored figures since
  #299) is removed. Replay: the old reviewer door demanded per-sentence anchors
  5/5, the new door 0/5, while an unanchored paragraph is still caught 4/5 (#565;
  ADR-021 amended).
- **A limit the candidate stated in their own words is now an obligation, not a
  permission (ADR-075, in force)** — the writer receives the denied concepts as
  its own block, the reviewer has a named check for a missing disclosure, and the
  positioning inputs carry it; replay on the run that shipped silent: disclosure
  2/5 → 4/5 (#532).
- **A cover-letter section override other than  is rejected at the door
  with 422** instead of being accepted and silently dropped at render (#641), and
  the letter's identity re-entry now carries the fact pins it used to lose (#601).
- **The cover-letter dialog prefills the recipient company** from the job
  analysis, and the upload dropzone lists what the backend actually accepts (#604).
- **Vault housekeeping** — a targeted `set_field` on an existing entry is no longer
  reported as a lost import; schema-rejected reconcile ops are logged at WARNING
  with their type; `skills[].last_used` survives a merge import; an ALL-CAPS
  employer name from a layout source yields to a mixed-case rendering; a mismatching
  incoming scalar in personal info raises a conflict instead of vanishing (#602,
  #620).
- **The mock provider now recognises the skill-estimation prompt**, so that seam is
  exercised by the mock-stack E2E tiers; an enumeration test fails when any
  `*SYSTEM*` prompt lacks a fingerprint (#658).
- **The gap interview's question budget is derived from its own gap plan
  (ADR-080)** *(backfilled)* — the budget was the flat constant 12 while an
  analysis produces 5–12 gap clusters costing one to two answers each, so a
  targeted interview stopped with clusters it had identified itself never asked,
  and those became honest gaps that both writers then read. It is now
  `INTERVIEW_MAX_QUESTIONS_PER_GAP × critical gaps + 2`, with the old constants
  demoted to an upper bound (defaults 12/20 → 30/30). Measured on the real loop
  before the change: 8 clusters → 6 closed / 2 never asked; 12 → 6 closed / 6
  never asked (#646, #648).
- **The gaps page no longer promises three minutes** *(backfilled)* — "Quick
  Interview (3 min)" was a fixed string connected to nothing, while a 12-cluster
  posting runs to a worst case of 26 questions; it is now "Full Interview" with no
  minutes claim, and progress counts against the session's derived budget. The
  string was the credited time-estimate control on Marcus's journey FMEA row
  JF-M-5.5, which a wrong figure actively harms (#649).
- **Prose redundancy in the delivered document is detected, not manufactured
  (ADR-082)** *(backfilled)* — #659 and #424 both proposed widening
  `skills_near_dupe` from skills to bullets; measured on the delivered artefact it
  returns False on all 15 bullet pairs, because a threshold calibrated for
  2–5-token names does not transfer to 30-token sentences. A prose-shaped
  detector was built instead, reporting only — repair is deliberately out of
  scope (#661).
- **A reviewer's blocking findings reach the corrector that acts on them
  (ADR-083)** *(backfilled)* — the transport folds them into corrector feedback
  rather than leaving the corrector to re-derive them; the neighbouring doctrine
  question (role framing vs. a named check) was measured at 0/5 against 5/5 and
  settled in favour of the named check (#662).
- **The data destination is the operator's choice, not a project rule**
  *(backfilled)* — `.env.example` now states per provider where data goes (Ollama
  local, Mistral/Requesty EU, OpenRouter/Anthropic/OpenAI US) and marks its own
  value an example rather than a recommendation (#657).
- **A document's PDF title follows the document's language**, and My Documents
  says so when a document failed instead of showing nothing *(backfilled)*
  (#604, #647).

### Measured, not changed
- ADR-076 clause 6's rank gate never fired on the CV drafting loop (the coverage
  measure reads `work_history` while the writer's draft says `work`); the
  reconcile rule ONE CONTAINER held 14/14 on a real provider; near-duplicate
  re-adding was confirmed in a production log but not reproduced by replay (0/16);
  JD extraction stability after PR #623 still varies across identical runs,
  including the language its terms are rendered in — all recorded as collector
  lines and FMEA rows, none silently fixed.

### Fixed
- The `.docx` export identifies itself: a language-correct Title in the document
  properties (#601).
- The documented Ollama path said nothing about pulling a model first and nothing
  about the CPU-inference timeout; both READMEs and `.env.example` now do (found by
  the pre-release blind install test).
- **A tabular Word CV imported as an empty one** *(backfilled)* — the extractor
  read `document.paragraphs` only, and Word table cells are not paragraphs of the
  body, so the layout standard across German-speaking Europe lost its entire
  employment and education history before the extraction model was called; the
  headings survived, so the text looked structured while carrying nothing. Text
  boxes, used for contact blocks and side columns, were invisible for the same
  reason. It now delegates to the document-order walker built for E057, one
  implementation for one operation. Measured on three real Word CVs: a
  paragraph-only CV byte-identical, a tabular CV 0/10 → 10/10 facts, a tab-stop CV
  unchanged bar one character class (#640, #643).
- **Angle brackets were silently deleted from the delivered document**
  *(backfilled)* — `select_autoescape(["html"])` decides per filename suffix and
  every Applire template is `*.html.j2`, so autoescape never fired on a single
  one. Free text containing angle brackets was emitted verbatim and swallowed by
  Chromium as an unknown tag: "Koordination mit &lt;Projekt Phoenix&gt; und
  R&D-Teams" shipped as "Koordination mit und R&D-Teams" — still grammatical,
  which is why it went unnoticed. Closed at the cause and at detection, with the
  ATS audit extended to the candidate's own prose (#634; ADR-039 amended, #636).
- **#547's orphan case, measured rather than assumed** *(backfilled)* — a
  per-template real-render sweep with a calibrated regression gate; the driver is
  each template's own page-1 capacity, not the shared signature margin, and two
  rendered hypotheses were refuted rather than shipped as dead CSS (#636).
- **An abandoned Gap-Click micro-session was resurrected by the next interview
  start** *(backfilled)* — `create_session`'s idempotency branch returned any
  active session for a job regardless of kind, so a micro-session closed without
  answering came back in place of a full interview. One predicate now separates
  the two (#627).
- **Merge conflicts named the field but not the entry** *(backfilled)* — the
  entity→label ladder moved out of the Health hub into one shared resolver, so the
  live interview's conflict card and the Health hub speak one convention; the
  Health-hub conflict card had no E2E coverage at all and now has one (#626,
  #604, #644, #647).
- **Vault reconcile gaps** *(backfilled)* — `flag_conflict` reaches all nine
  id-bearing sections, `set_field` no longer vanishes silently on some of them,
  certifications and education use their section-aware duplicate classifiers
  instead of the generic one on two-source imports, and an op batch writes once
  per entity with one container per project (#633, #618, #424, #632, #644).
- **The import doors disagreed about which fields exist** *(backfilled)* — the
  flat and MCP door schemas gained the 17+1 fields the CV extractor already
  produced, and the profile-extraction door gained projects, publications and
  volunteer activities; a null project role no longer rejects an import, found by
  the first real run through the flat door (#228, #619).
- **LinkedIn reached the delivered document again** in the contact block
  *(backfilled)* (#644).
- **A local image rebuild could bake user data into the image** *(backfilled)* —
  no `.dockerignore` existed anywhere, while the backend Dockerfile does
  `COPY . .` and the tracked dev override bind-mounts `./backend:/app`, so the
  running stack wrote its LLM debug log and uploaded CVs straight into its own
  build context. On a machine that had served real traffic that is prompts and
  model output plus uploaded CVs, going into the next image. Images published from
  CI were never affected — verified, not assumed: the `:edge` backend image has no
  `/app/logs` and no `/app/data` (#660).
- **Dependency updates** *(backfilled)* — pypdf 6.16.1 (#650), browserslist
  (#645), brace-expansion (#631).

## [0.40.0-beta] – 2026-08-30

An interim release inside Stracciatella: the vault gets structured editors
instead of a JSON field, the user gets the language and the facts of their
documents in hand, and three defect classes that hit every submitted application
are closed. 19 commits, two database migrations (0057, 0058).

### Added
- **The document language is a decision, not a detection (E054)** — a DE/EN
  control on the gap view governs the language of every document generated for an
  application; each document pins its own language, so switching later never
  repaints an existing CV or letter. After generation the language can be
  switched, and every document carries a language badge. Agent channel:
  `update_application(language_override=…)`, and `analyze_jd` reports the detected
  `jd_language` (US288, US289; ADR-038 amendment; migration 0057).
- **Structured profile editors replace the text field (E055)** — work experience
  and education are edited in their own forms, skills, languages and
  certifications through chip editors, projects through a write door of their own.
  The JSON textarea is retired. An edit made on stale data can be refused instead
  of silently overwriting (US290–US293; ADR-063 amended).
- **Fact pins (E056)** — the user can mark a fact as required for one
  application; pinned facts keep their place in the document's budget and are
  attributed as such in the review report (US294, US295; ADR-077; migration 0058).

### Changed
- **The CV reviewer respects pinned facts** — a backstop with a precedence rule
  and attribution stops the review loop from working a pin back out (#580;
  ADR-077 amended).
- **The model sees the vault's content, not its bookkeeping** — a dedicated
  prompt-facing profile view replaces the raw dump: −89.4 % prompt volume on a
  real profile, with no loss of content (#593; ADR-078).
- **Team-size statements mean what they say** — a managed span is no longer
  inferred upward from an aside (#562).
- **The import says what it did not apply** — every import returns a merge status
  and a list of what was not applied, on both doors (#615; ADR-063 amended).
- **The install instructions and the running image agree again** — the documented
  commands fetch `docker-compose.yml` and `env.example` from the newest release
  rather than from `main`, which can run a whole flavour ahead of it — including
  the quick-start comment inside the shipped `docker-compose.yml` itself, which
  still pointed readers back at `main`. A post-publish check fails if either file
  is missing from the release.

### Fixed
- **Importing a second source silently lost whole sections** — the cause was in
  the prompt: the extraction's ids read as "an entity that already exists" at the
  reconcile stage, and 10 of 11 merges lost content with them, 0 of 5 without. The
  prompt's input view no longer carries those fields (#615).
- **Cover letters without a salutation** — the salutation is now a control of its
  own on both doors, alongside the rule in the prompt (#564).
- **Continuation pages had no margin** — the visual margin now lives in `@page`,
  which Chromium re-applies on every page; text on page 2 previously began at
  0.5 mm. Page 1 of the letter keeps its capacity through `@page :first` (#621,
  all 14 templates).
- **Page breaks cut entries in half** — the break policy now works over
  keep-together groups instead of `break-before/after: avoid`, which was measured
  to have no effect here (#622).
- **Cover letters grew back to two pages after being condensed** — a final length
  floor now sits between the terminal loop and the identity gate, measuring the
  delivered version rather than the one repaired in between (#547).
- **The job analysis eroded its own requirements** — 5 of 21 survived, because the
  reviewer discarded verbatim-grounded terms as fabricated. It is now handed the
  grounded terms as facts (#617).
- **Vault receipts** — a revert makes the receipt fail rather than pass silently;
  an empty string clears like a missing value (#597, #595).
- **Partially covered testimony** — a statement only partly applied is reported as
  such instead of being dropped (#370, #371).
- **Academic cover letters** were too thin and are densified (#431).
- **Rule 7 addressed the wrong target** in the cover-letter review (#391).

### Security
- `next` to 15.5.24, `sharp` to 0.35.4, `postcss` to 8.5.26 — closing eight
  reported advisories on the web surface and one in the image processing of
  uploaded photos. Also `pypdf` 6.15.0, `nanoid` 3.3.18, `js-yaml` 4.3.1.

## [0.39.0-beta] – 2026-08-19

The Tiramisu closing release: truthfulness becomes architecture. One write path
into the vault, one review loop over the composed document, and documents that
earn blind hiring-panel invites — the release gate ran all four canonical
panel cases end-to-end (8/8 invite decisions, every designed denial recorded
and never claimed). 93 commits, five database migrations (0052–0056).

### Added
- **One vault write path (`commit_ops`)** — every writer (interview, import,
  section editor, conflict/confirmation resolution, role lifecycle, metadata,
  first-profile creation) routes through a single committed write seam with
  per-entry receipts; the strict clause-6 guard deleted the twentieth ad-hoc
  writer (#480, PRs 1–9; ADR-063).
- **Terminal review over the composed document** — the CV and cover-letter
  verdicts now close over the document as assembled, not the draft before
  composition; ship-and-report bounds re-entry (ADR-076 waves 1–3; #537, #538,
  #539, #540, #543).
- **Compliance instrument on the real corpus** — measurement reach grew from
  2% to 58%/73% per class; the fallback fires on every early-settle path
  (#537, #540, #551, #553).
- **Outcome critic on both mounts** — a persisted critic report for the
  assembled CV and letter, advisory-only, with dropped-citation accounting
  (E049 49.6/49.7; migrations 0052/0053).
- **The attested partial is deliverable** — an honestly bounded partial
  (assisted-not-independent, in-progress) reaches documents as data instead of
  being dropped (ADR-070, #411).
- **A JD's stated bar is data** — scope requirements, leadership-vs-hands-on
  weighting, decomposition-never-demotion (ADR-069, #271, #387, #397;
  migrations 0054/0056).
- **The interview can produce a partial match** — denial chips carry mirrored
  evidence conditions; the denial floor is reachable on the agent door
  (ADR-064, #341–#344, #347).

### Changed
- **Presence is a fact the letter reviewer is told, not asked** — blocking
  demands dropped 70→52, false demands 10→4, false presence 2→0 (ADR-021
  amendment; #530, #531, #534, #535).
- **CV prose custody** — the writer emits prose only; facts are joined
  deterministically, and the deterministic tail may never silently delete
  evidence (E049 / ADR-067, ADR-071, ADR-072).
- **Test strategy** — a replay tier, mutation-verified detection credit, and a
  coverage gate that measures every tree CI actually invokes (ADR-073, #438,
  #444).
- German UI pinned to Du; review rationale keys localized de+en (#311, #523).

### Fixed
- The review loop's unsatisfiable cell, closed at its cause (#526) — and the
  corrector is told the coverage it already holds (#306).
- A denied requirement is never a gap at the read seams; denying a compound is
  not denying its head noun; a retraction demotes a confirmed skill and
  reverses upgrades on both doors (#351, #352, #383, #485).
- Oracle precision: durations and date fragments are not figures; currency
  multipliers fold numerically; stated tenure may not exceed the vault's
  derivable span; sentence triage gates letter grading (#214, #215, #220,
  #309, #373, #403, #469).
- CV rendering: position blocks stay atomic across page breaks; projects with
  no bullets never render a heading; no duplicate project blocks or bilingual
  language rows; skills passes stop reshaping the page (#312, #357, #386,
  charter-run-11 batch).
- Profile/vault: parked confirmations survive the next import; every
  confirmation a turn raises is asked; `_meta.na_fields` survives schema
  round-trips; unrecognised declared proficiency falls to basic (#319, #333,
  #353, #505).
- Interview: retry follow-up hints name the gap, not its cluster id; denial
  statements are write-once and recorded on every turn (#301, #348, #380).
- Education entries with unknown start dates render without a dangling dash;
  language-field seam and silent summary replacement fixed (#113 partial,
  #461).

## [0.38.0-beta] – 2026-07-28

Two development cycles in one release — **Spaghettieis** (the returning-user
journey: portfolio, mobile, application lifecycle) and **Tiramisu**
(truthfulness and the agent channel). This is the largest release since the
project opened: 295 commits, nine database migrations, and the completion of
the bring-your-own-agent surface.

The theme running through it is that Applire now **checks its own output**. The
Truthfulness Oracle grades every generated document against the vault before it
is delivered and reports what it cannot ground; the keyword ledger records what
the candidate has explicitly said they *cannot* claim and treats that as a
floor no generator may cross. Where earlier releases tried to write well, this
one tries to be checkable.

Migrations run automatically on backend startup — self-hosters update with
`docker compose pull && docker compose up -d`. No `.env` changes are required.

**Two things to know before updating:**

- **Docker Engine 25 or newer is now required.** The shipped `docker-compose.yml`
  uses healthcheck `start_interval`, which older engines reject.
- **Uploaded files now persist across image updates.** A named `applire_uploads`
  volume is mounted at `/app/data/uploads`; previously CV uploads and profile
  photos lived inside the container and were lost on every `docker compose pull`.
  The volume is deliberately scoped to the uploads directory rather than
  `/app/data`, so read-only release content shipped in the image is not shadowed
  by stale volume state.

Container logs are now size-capped (10 MB × 3 files). Without rotation the
json-file driver grows unbounded and can fill the host disk, which takes
PostgreSQL down with it.

### Added

- **Truthfulness Oracle** — every generated CV and cover letter is audited
  against the Master Profile before delivery, and the report is available in the
  UI and over the agent channel (`audit_document`). Each claim is graded
  `grounded`, `unverifiable`, `unbacked`, `inflated` or `misattributed`, with
  the vault evidence that backs it — including which employer a figure belongs
  to, so a number cannot silently migrate between roles.
- **The agent channel is feature-complete** (ADR-054). `render_document`
  produces a PDF from supplied data, `submit_claims` lets an external agent
  contribute evidence through the same honesty checks as the UI, `resolve_gap`
  closes a single gap statelessly, and `audit_document` exposes the Oracle.
  An agent-usage guide and an explicit honesty contract ship with the server
  (ADR-056), so a connecting agent is told the rules rather than guessing them.
- **Signature Stories** are a first-class vault entity (ADR-055) — a
  challenge/mechanism/outcome narrative the candidate owns, reusable across
  applications instead of being re-invented per document.
- **Application portfolio and dossier view** — applications are tracked through
  their lifecycle, with a detail view per application, staleness signals when the
  underlying CV has moved on, and cancellation with a short retention window.
- **The mobile journey** — capture, triage and CV review work on a phone, with
  a dedicated mobile end-to-end test lane.
- **Length-aware tailoring** (ADR-051) — page targets are region-aware, bullets
  are budgeted per role before drafting, and a bounded condense loop trims to fit
  without discarding quantified evidence.
- **Denials are a real ledger status** (ADR-059/ADR-061). "I have not done that"
  is recorded as the candidate's own position with their verbatim wording, kept
  distinct from "nobody knows yet", and enforced as a floor at every point where
  something is written to the vault.

### Changed

- **Positioning** — Applire describes itself as the open-source, agent-ready job
  application tool for Europe. README, public docs and `AGENTS.md` were rewritten
  to match, and a condensed public architecture digest was added.
- **DACH document conventions** are applied consistently: MM/YYYY dates, the
  Anrede on its own line, and no comma after the Grußformel. One template factory
  now backs every rendering path, so a convention fix reaches all of them.
- **Deterministic rules no longer make judgement calls** (ADR-062). Several text
  heuristics that decided questions of meaning — whether a denial limits a claim,
  whether a negation attaches to a concept — were deleted rather than tuned. They
  had been narrowed repeatedly after real-model incidents and were firing on
  precisely the honest output the product exists to produce. Facts stay in code;
  what a sentence *means* goes to the model with the evidence attached.

### Fixed

- Quantified evidence is retained through tailoring: a claim the vault backs with
  a figure can no longer reach the page as a bare keyword without the guard
  noticing (#315). See *Known issues* — the delivery half of this is not complete.
- A cover-letter figure can no longer be attributed to the wrong employer, and the
  guard that enforces this no longer deletes whole sentences over a tenure figure
  or a nested project's employer count.
- Interview answers no longer arrive as fabricated skills: an off-topic answer
  cannot mint a claim, and a denied technology cannot become a work-entry tag.
- Gap surfaces show grounded chips and canonical counts, long-running steps report
  honest progress, and the follow-up flow scopes its gap view to the right context.
- Numerous import-fidelity fixes across CV, LinkedIn and XING sources —
  certifications, publications, current-position detection, and entity dedupe.

### Known issues

Recorded because they are visible in generated output and are being worked, not
because they block use:

- A claim the vault holds only inside a denial statement, or only in a typed field
  such as `budget_managed`, can reach the cover letter and not the CV. Both
  documents remain individually truthful; the pair can read as padded to a careful
  reader (#322, #328, #326).
- The Anschreiben can break to a second page carrying only the signature (#320).
- The cover-letter review loop can exhaust its retries and ship the last draft
  unreviewed (#306).

## [0.37.2-beta] – 2026-07-06

Truthfulness patch for the Chocolate line. Two blockers surfaced by the
2026-07-04 blind real-LLM journey run: an honest "I don't have that experience"
could become a claim on the generated CV, and English project bullets could
ship untranslated in a German CV. Both are generation-pipeline fixes — no
schema change, no migration; existing installs update by pulling the images.

### Fixed
- **A denied skill can no longer become a CV claim** (ADR-046 amended, #127).
  The profile reconciler encoded an interview answer's explicitly *denied*
  technology ("no production RAG experience") as a work-entry technology, and
  could fabricate a skill from an off-topic answer. The reconciler prompt now
  carries an explicit stance rule and must declare every denied item; a
  deterministic guard inside the engine strips any operation matching the
  model's own denials (never-claim outranks claim) and drops interview-turn
  skill/technology claims that appear nowhere in the turn's question and
  answer. Verified by replaying the failing interview turns verbatim against
  the real LLM.
- **Project bullets now pass the document-language check** (ADR-038 amended).
  Project bullets — including those copied verbatim from the Master Profile —
  entered the generated CV *after* the output-language review, so English
  project text could ship inside a German CV. Project nesting now runs before
  the language pass, and the language reviewer covers project bullets (project
  *names* are treated as proper nouns and kept).

### Added
- **CI guard: the shipped `docker-compose.yml` must pull clean** (#126). A new
  workflow verifies — after every release publish, weekly, and on any change to
  the shipped compose file — that every referenced image resolves on its
  registry, so a missing published image (the v0.37.1 `applire-nginx:latest`
  gap) is caught at publish time instead of at a self-hoster's first
  `docker compose pull`.

## [0.37.1-beta] – 2026-07-05

The Chocolate release, finalised: the fix batch accumulated on top of the
0.37.0-beta pre-release — claimable keyword coverage now self-heals inside the
generation pipeline, the reverse proxy ships as a published image, and the
retention worker runs clean on Postgres.

### Changed
- **The pre-download notice is reduced to the AI-content warning** (ADR-040 amended).
  The red-flag diff rows were retired: their references resolved incorrectly, the
  texts were cut off, and the net effect discouraged rather than informed. The notice
  now shows only the AI-generated-content warning with the "don't show this again"
  checkbox (and remains informational — never a gate). A redesign is parked for a
  later flavour.
- **The reverse proxy now ships as a published image — self-hosting needs no config
  files on the host** (ADR-033/ADR-032 amended). Previously `nginx/self-hosted.conf`
  had to be present on the host and bind-mounted, so anyone who wrote their own compose
  or fetched only `docker-compose.yml` got an nginx with no routing ("site not found").
  The config is now baked into `ghcr.io/applire/applire-nginx` (built by the edge and
  release lanes alongside the backend and frontend images), so `docker compose pull &&
  up -d` fetches a complete, working stack with nothing to place on the host. The
  self-hosting quick-start drops the separate config-fetch step. Operators who want a
  custom domain or TLS can still bind-mount their own file over
  `/etc/nginx/conf.d/default.conf`; the dev stack is unchanged.

### Security
- **The self-hosted stack no longer publishes PostgreSQL on the host.** The shipped
  `docker-compose.yml` mapped the database to `0.0.0.0:5433` with the default
  `applire:applire` credentials — on a machine with an open firewall that is an
  internet-reachable database. The port mapping moved to the development override;
  in the self-hosted topology the database is reachable only on the internal compose
  network. (Found by the pre-release blind install test.)

### Fixed
- **Self-hosting quick-start drift.** The manual `alembic upgrade head` step is gone
  from the README and compose header — migrations run automatically on backend
  startup, and the documented step implied a broken install when it "did nothing".
  The README API examples now show the async CV import (`POST /api/profile/import-jobs`
  + poll) instead of the retired synchronous `/api/profile/upload`. A new
  "Self-hosting from source" section documents the build-it-yourself fallback on the
  production topology — and warns that a plain `docker compose up` inside a clone
  auto-applies the development override.
- **Generated documents no longer ship with system-detected claimable-keyword misses**
  (#122, ADR-048 amended). One deterministic presence predicate (surface-form union +
  plural/hyphen fold) is now shared by the ATS panel, the gap hints, and the generation
  pipeline itself: a verified missing-claimable list is recomputed before every reviewer
  pass and blocks approval until each term is surfaced from its profile evidence — or
  explicitly waived, because grounding still outranks coverage. Applies to the CV and
  the cover letter; the panel's "supported by your profile but not yet in the document"
  row is no longer Marcus's manual repair work.
- **The coverage gate also watches the pipeline's last writer** (#122 follow-up).
  The output-language pass (ADR-038) runs *after* tailoring and could translate a
  covered keyword into an unlisted synonym after the gate had already approved the
  draft ("Efficiency Improvements" → "Effizienzsteigerung"). The language reviewer now
  carries the same verified-coverage check, prescribes the exact required-language
  surface form as a word-choice correction, and its refine output is re-reviewed
  instead of shipping unseen (language-review retry ceiling 1 → 2).
- **Retention worker no longer crashes on Postgres.** The `cv_import_jobs` and
  `gap_analysis_jobs` TTL purges bound their `expires_at` cutoff as an ISO-8601 *string*;
  asyncpg infers the bind type from the `timestamptz` column and rejects a `str`
  (`expected a datetime … got 'str'`), so the daily retention run aborted on every real
  Postgres deployment. The cutoff is now bound as a `datetime` like the other purges.
  (Hidden because the SQLite unit harness compared the string lexically; a type-asserting
  regression test now guards the bind.)
- **CV view consistency — gap hints, ATS checks and match score no longer contradict
  each other** (#117, ADR-019/ADR-048 amended). "Related gaps" are now derived at read
  time from the Keyword Ledger intersected with the *current document* — a keyword
  already in the CV no longer shows as an open gap next to itself; saving a section no
  longer deletes honest-gap records from the stored analysis. Gap chips split by
  evidence: profile-backed gaps keep "Write it myself / Let Kaile help", honest gaps
  route to a profile interview instead of inviting an unsupported claim. The ATS panel
  gains a truthfulness warning for keywords present in the document but not backed by
  the profile, and the two numbers are labelled for what they measure ("Profile match"
  vs "Document coverage").
- **Concurrent positions render in the correct order** (#118). Work experience is now
  sorted reverse-chronologically by start date (ties break on end date, ongoing roles
  stay on top), enforced where the CV data is established; two overlapping "present"
  roles previously kept their incidental profile order. The ATS reading-order check's
  failure message now states what was compared instead of guessing at column
  interleaving.

## [0.37.0-beta] – 2026-07-03

The **Chocolate** release: truthful tailoring end-to-end. Everything the app claims
about a candidate is now grounded, classified, and verifiable — from ATS keyword
coverage through gap interviews to the generated CV and cover letter.

### Added
- **ATS parseability engine + panel** (ADR-039, US138–141, #33-era main commits). Deterministic
  local audit of every generated CV and cover letter (machine-readable contact, section
  extraction order, keyword coverage), persisted per document (migration 0033), surfaced
  as a compact panel with keyword ring on both previews, exposed via REST and the
  `get_cv_ats_report` MCP tool, and gated in CI by a blocking Playwright PDF
  extraction round-trip suite (`tests/ats`).
- **Keyword Ledger — truthful ATS keyword coverage** (E037/ADR-048, #107, #116). One
  ledger classifies every JD concept as *present*, *claimable* ("supported by your
  profile but not yet in the document") or an *honest gap*; the match score is re-sourced
  from the ledger (US199), CV and cover-letter generators consume claimable/forbidden
  lists (US200/201), the reviewer enforces them (US202), the ATS panel annotates them
  (US203), and honest gaps route into the interview for enrichment (US204). Score
  wobble is frozen via a gap-input fingerprint (migration 0040).
- **Profile Reconciliation Engine** (E035/ADR-046, #86, #88, #92, #94). CV imports and
  interview answers reconcile into the master profile through a typed operation
  vocabulary applied deterministically — fuzzy employer matching, hierarchy/duplicate
  migration, conflict surfacing, idempotent application, token-budget-aware prompts.
- **Unified document workspace** (E038, #109). CV and cover letter live in one flow
  document view with tabs and a shared actions sidebar.
- **Async jobs for the slow paths**: CV import (job + poll, migration 0038, #95),
  gap analysis (E037 N2), and cover-letter generation — long LLM steps survive
  refreshes and proxies instead of dying on request timeouts.
- **Master Profile Health hub** (E033/ADR-041/042, #59) with severity-tiered checks,
  profile snapshots/undo, and two hub-launched no-JD interviews (conflict resolution
  and Mode-C enrichment).
- **CV import fidelity** (E034/ADR-044, #62, #63): unified experience model so
  volunteer/project work counts toward experience years and skills; extraction prompt
  hygiene.
- **Input integrity** (E032/E024, #45): FMEA-derived mitigations incl. the no-CV guided
  onboarding path (ADR-016 amended).
- **Truthful output hardening** (E031/ADR-040, #37/#38) and **generation grounding** (#61).
- **EU provider options** (#41): Anthropic and Requesty-EU providers join the
  bring-your-own-key roster.
- **`OPENROUTER_REASONING_EFFORT`** (`low`/`medium`/`high`; default unset = model decides).
  Caps how much a thinking model reasons so reasoning tokens don't crowd out the answer.
  Accepted even by models that mandate reasoning. Deployment-wide for now; finer per-operation
  control is planned. (#85.)
- **`LLM_DEBUG_LOG`** (#96): per-call LLM request/response logging for diagnosis.
- **Rolling `:edge` images**: every merge to `main` now publishes
  `ghcr.io/applire/applire-{backend,frontend}:edge` plus an immutable `:sha-<commit>`
  tag, and a `docker-compose.edge.yml` overlay runs a persistent edge/UAT environment
  on those images. `:latest` and semver tags remain reserved for releases.

### Changed
- **Cap-safe segmented generation** (E036/ADR-047, #95, US188–196): CV generation is
  budget-aware and segmentation-first — an outline call plus per-section calls keep every
  LLM response inside the output-token cap by contract, with truncation-integrity guards
  (#84) instead of silently clipped documents.
- **Output language consistency** (ADR-038 follow-through, #39): LLM-content reviewer
  plus `labels[lang]` chrome routing fixed the four remaining mixed-language causes.
- **Completeness scoring unified** (#82) across dashboard, health hub, and profile.
- **Flow navigation** hardened against step desync (#33, `lib/flow-routing.ts`,
  migration 0034).
- **Release image tagging is now pre-release-aware.** Publishing a GitHub *pre-release*
  builds `:X.Y.Z` + `:sha` tags only and does **not** move `:latest`; `:latest` and
  `:X.Y` move only when a full (non-pre-) release is published — so self-hosters pinned
  to `:latest` never receive a beta by surprise. A qualified pre-release is promoted by
  simply unticking its "pre-release" box.

### Fixed
- **Self-hosting on SELinux hosts no longer leaves the app unreachable.** The production
  `docker-compose.yml` mounted the nginx reverse-proxy config read-only without the `:z`
  SELinux relabel flag; on enforcing hosts (RHEL, Fedora, Rocky, Alma, openSUSE) nginx
  could not read its config and exited, so nothing answered on port 80 — breaking the
  primary "no clone required" self-hosting path. The mount is now `:ro,z` (a no-op on
  non-SELinux hosts). Caught by a full production-topology install test before this
  release; the dev stack had masked it because its `dev.conf` mount already carried `:z`.
- **Blind-PQ release blockers** (2026-07-02 run, #116): refresh during multi-CV
  onboarding no longer silently drops queued CVs (all import jobs are created up-front,
  processed serially per user, with a dashboard banner while imports run); the
  cover-letter tab shows a real empty state + generate CTA instead of a fake eternal
  "Generating…"; the cover letter targets the job's role title and keeps the typed
  recipient and a role-bearing subject line; an honest interview denial can no longer
  surface as "supported by your profile" (honest-gap verdicts outrank claimable
  surface-form aliases, and gap prompts carry stance-labeled interview statements);
  certifications now flow deterministically from the master profile into the tailored
  CV and all seven templates; section-editor master saves no longer crash on date
  fields.
- **Chocolate pre-release fix batch** (#69, #77–#81): interview resume, merge review,
  partial cert dates, merge promotion collapse, profile UX cluster, import CTA and
  bullet dedup.
- **CV import no longer fails on reasoning ("thinking") models.** Provider extraction
  was capped at 8192 tokens; on a thinking model the reasoning tokens share that budget,
  so a full CV truncated mid-JSON and the upload returned a 500 ("We couldn't read any of
  your CVs"). The CV→profile extraction budget is now 16384 (`CV_EXTRACTION_MAX_TOKENS`),
  with thinking kept on for accuracy. (#85, follow-up to #84/F-B.)
- **A model that forbids disabling reasoning no longer 500s.** Short "chrome" generations
  (interview questions, CV-section assists) ask the model to skip reasoning; some models
  (e.g. Google's Gemini Flash thinking models) reject that with HTTP 400 "Reasoning is
  mandatory … cannot be disabled". The OpenRouter provider now treats `disable_thinking`
  as best-effort: it retries once with reasoning left on and the budget raised, so the
  call succeeds with no operator configuration. (#85.)
- **CV and cover-letter generation no longer truncate on reasoning ("thinking") models.**
  On a thinking model `max_tokens` covers reasoning *and* output together, and some models
  (Gemini Flash) over-think — burning the budget before the document is written, so
  generation failed with a truncation error. Two fixes: the generation budget is raised to
  16384 (`CV_GENERATION_MAX_TOKENS`), and a new `OPENROUTER_REASONING_EFFORT` setting
  (default unset) bounds reasoning via OpenRouter's cross-vendor `reasoning.effort` — set it
  to `low` to stop a model over-thinking simple transforms. (#85.)
- React StrictMode double-mount aborted every CV upload on the real browser path (#95).

### Security
- Dependency bumps closing all high-severity alerts: python-multipart 0.0.31 (both
  manifests, #50/#57), form-data 4.0.6 (#56), js-yaml 4.3.0 (#108), pypdf 6.13.3 (#60).

### Notes
- **Reasoning ("thinking") models add noticeable latency to the interview.** Interview
  questions are intentionally generated *without* reasoning — they're short and near
  deterministic, so reasoning tokens are pure overhead. Models that **mandate** reasoning
  and won't let it be disabled (e.g. Gemini Flash thinking models) therefore run each
  interview question with reasoning on, which is markedly slower. For the snappiest
  interview, configure a model that allows disabling reasoning (or a non-thinking model)
  for the conversational paths. Operator-level control of this tradeoff is planned.

## [0.36.2-beta] – 2026-06-10

Bug-fix release driven by a full Milan-persona QA run (English CVs + German job ad,
real LLM) that exercised the ADR-038 document-language path end-to-end.

### Fixed
- **Cover-letter date is now system-injected.** The prompt asked the LLM for "today's
  date", which it cannot know — every letter was dated "10. Oktober 2023". The date now
  comes from the server clock, formatted per document language ("10. Juni 2026" /
  "10 June 2026") with locale-independent month names.
- **Document language is routed deterministically** (ADR-038 amended). The cover letter
  resolved its language from `language_requirement` — an LLM-extracted *candidate*
  requirement (e.g. "Bilingual DE/EN"), which misrouted a German job ad to an English
  letter — and CV tailoring had no language input at all. A new `job_analyses.jd_language`
  column (migration 0032) stores the language the job ad is *written in*, detected in code
  by a dependency-free stopword/umlaut scorer; both document generators route on it, with
  raw-text fallback for pre-migration rows.
- **CV tailoring now translates.** The hallucination guards ("keep facts EXACTLY as
  provided") read as a translation ban, so work-history bullets stayed in the source-CV
  language. The prompt (v3) carries an explicit `OUTPUT LANGUAGE` directive and states
  that translating prose is required and is not invention; proper nouns, dates, and
  metrics stay unchanged.
- **Interview answers no longer duplicate positions.** An answer mentioning a known
  employer by a shortened name ("TWENTYONE" vs "TWENTYONE Digital") with a loose title
  created a spurious undated position. The interview enrichment path now shares the
  CV-upload merge's fuzzy employer matching: known employers are enriched in place
  (bullets accumulate as achievements, differing titles become role aliases); only dated,
  non-overlapping stints or new employers create new entries. Answer bullets — previously
  discarded on match and stored under a schema-invisible key on append — now land in
  `achievements` in both cases.
- **A null CV summary no longer fails the whole generation.** The tailoring LLM
  occasionally returns `"summary": null`; this now degrades to an empty section instead
  of a validation error requiring a manual retry.
- **The sidebar version label matches the release.** It was frozen at v0.31.0-beta
  (read from `frontend/package.json`, which releases never bumped). Release images now
  bake the GitHub tag in via an `APP_VERSION` build arg (release workflow → Dockerfile →
  `next.config.ts`); dev builds fall back to `package.json`, now kept in sync.

### Changed
- Database schema: migration 0032 adds nullable `job_analyses.jd_language` — applied
  automatically on backend startup, no manual action needed.

## [0.36.1-beta] – 2026-06-09

Documentation-only patch release — no runtime code changes.

### Changed
- **Public docs audited and repositioned.** README reframes LLM providers as
  bring-your-own-key (no advertised default; "EU-hosted" kept as a neutral note on
  Mistral), rewrites "Who is Applire for" around use cases (multi-version CV, DACH
  conversion, agent-first), corrects the CV template list to the 7 real templates,
  bumps the roadmap to v0.36.0-beta, and notes the conversation-vs-document language
  split (ADR-038).
- `docs/ARCHITECTURE.md` is now the canonical home of the port topology (new port
  table); ADR-009 summary made provider-neutral; temperature defaults grounded in code.
- GitHub org move completed: GHCR images now publish under `ghcr.io/applire/*` and all
  repo links point to `Applire/Applire` (compose files, release CI, badges,
  issue templates, `package.json`).

### Fixed
- Self-host quickstart actually works again: download `nginx/self-hosted.conf` and
  access the app via `http://localhost` (backend/frontend are internal-only).
- Corrected the gap-analysis REST path in the README to `/api/session/{id}/analyze-gaps`.
- Removed dangling references to `docs/TRACEABILITY.md` (TESTING.md) and `docs/mcp.md`
  (docker-compose.yml).
- `backend/pyproject.toml` version brought back in sync with the release tag (the
  0.36.0-beta tag shipped with the version still reading 0.35.1-beta).

## [0.36.0-beta] – 2026-06-09

### Fixed
- **Interview & enrichment questions now follow the UI language** (ADR-038, US137).
  Previously the gap-interview and profile-enrichment questions drifted to whatever
  language the input material was in — e.g. an English-UI user who pasted a German job
  description was interviewed in German, because the JD-language `jd_context` was injected
  into the question prompt with no output-language directive. Questions and their answer
  choices are now generated in the user's `ui_language` regardless of the profile/JD/context
  language. The split is explicit: **conversation** (interview/enrichment questions) follows
  the **UI language**; **documents** (tailored CV, cover letter) continue to follow the
  **job-description language**.

### Added
- `with_language()` directive applied to all question system prompts (MODE A targeted,
  MODE B guided, follow-up probes, Mode C enrichment), forcing the output language and
  instructing the model never to mirror the context language.
- Language-verification pass over generated questions, reusing the ADR-021
  `review_and_refine` loop (`prompts/review_question_language.py`), gated by
  `INTERVIEW_QUESTION_LANG_REVIEW_MAX_RETRIES` (default 1; `0` disables).

### Changed
- `UserSettings.ui_language` is now **non-nullable, default `en`** and is the single
  authoritative source for conversation language (resolved via `get_ui_language()`).
- Removed the now-dead `Accept-Language` auto-detect branch in `GET /api/settings`; the
  settings response `ui_language` is now non-optional.

### Migration
- Alembic migration 0031: backfills `user_settings.ui_language` NULL → `'en'`, then sets
  the column `NOT NULL` with server default `'en'`. No data loss; reversible.

## [0.35.1-beta] – 2026-06-02

### Fixed
- **UI color-scheme flash on load** (#30). The active palette is now injected server-side
  onto `<html>` during SSR, so the first paint already uses it. Previously the static
  `globals.css` default rendered first and the client `ThemeProvider` swapped in the DB
  scheme a few frames later — a visible flash.
- Corrected the mislabeled **"EU Blue"** built-in scheme: it now carries the canonical
  Continental Excellence EU palette (`#003399` / `#fecb00`) instead of an unrelated
  murky slate-teal. "GNOME Blue" is unchanged — its name accurately describes its palette.

### Migration
- Alembic migration 0030: re-colors the EU Blue built-in scheme in place (idempotent
  `UPDATE` by id); fixes both fresh and existing databases. No schema change.

## [0.35.0-beta] – 2026-06-02

### Changed
- **Match Score is now computed deterministically** (ADR-035). The LLM classifies each
  job requirement as `direct` / `partial` / `gap`; Python computes the score as a weighted
  ratio (required = 1.0, nice-to-have = 0.5). The headline percentage can no longer disagree
  with the gap categories, is reproducible (same inputs → same score), and is explainable.
- Recalibrated interview score bands: ≥ 60% (minor gaps), 40–59% (moderate), < 40% (low fit).

### Added
- `requirement_breakdown` field on gap analyses — stores `{requirement, source, status,
  slot, earned, reason}` per requirement for explainability and audit.

### Fixed
- Admin appearance editor no longer blacks out the UI on exit; saturation ceiling lowered
  (88 → 50) for legible palettes.
- nginx re-resolves upstreams to avoid stale-DNS `502`s after container rebuilds (self-hosting).
- Patched moderate XSS advisory in the `postcss` transitive dependency (#47).

### Migration
- Alembic migration 0029: `match_score` becomes nullable; adds `requirement_breakdown` column.
  Existing rows keep their stored scores and are not retroactively recomputed.

## [0.34.0-beta] – 2026-06-01

### Added
- **Continental Excellence design system** — Manrope type, glassmorphism, gold-pill accents,
  and AI-card light-leak styling across the app.
- Unified application shell: `AppTopbar` with section / detail / flow modes, sidebar user-strip,
  and an Admin nav entry; `/admin` and `/match` now share the shell sidebar.
- Reworked CV workspace: `CVPageActionBar` (Download · Anschreiben · Eingestellt · Weiter),
  `RefinementHeader` with a match-score ring and expiry chip, and a 2-tab `RefinementPanel`.
- **MCP agent channel expansion** — new tools `get_cv_status` (US048), `start_flow` /
  `advance_flow` / `get_flow_state` with a `flow://` resource (US109), `create_application`
  (US110), `import_cv` (US107), `add_role` (US108), and JD-URL scraping in `analyze_jd` (US056);
  CV now renders inline over stdio.
- `frontend-lint` CI job enforcing ESLint + de/en i18n key parity on every push.

### Changed
- Full i18n sweep: remaining hard-coded JSX strings replaced with `t()` calls, a11y aria-labels
  localized, and de/en catalog parity enforced via `eslint-plugin-formatjs`.

### Fixed
- Flow advance is now idempotent; stop over-drilling a gap the candidate already declined.
- Each gap maps to a single CV section; refinement panel de-duplicated.
- Master-Profil tiles derive from real profile data; in-app back/home actions route to `/dashboard`.
- Static assets (template thumbnails, favicon) served reliably in the standalone runner.

### Security
- Upgraded FastAPI 0.115.6 → 0.136.3 to patch Starlette CVEs.
- Patched `ws` and `brace-expansion` advisories via npm audit; bumped Vitest 1.6 → 4.1.

## [0.33.1-beta] – 2026-05-18

### Added
- **Post-hire flow** — "Mark as Hired" action on the dashboard, a `hired` user status, and a
  `POST /applications/{id}/mark-hired` endpoint; `application_id` exposed in the flow state.
- **Add-role / profile-update flow** — `ProfileUpdateChooser` and `AddRoleView` (manual entry,
  JD-paste, multi-role close-out, and pre-fill from an application), backed by
  `POST /api/profile/roles`; new `profileUpdate` i18n namespace.
- Retry-refinement prompts for CV extraction, profile extraction, CV tailoring, and response
  parsing — reviewers now quote source text in feedback.

### Fixed
- CI builds multi-arch images on native runners to avoid the 6-hour emulation timeout.

## [0.32.0-beta] – 2026-05-15

> Consolidates the self-hosting hardening line (tags `v0.32.0-beta`–`v0.32.4-beta`).

### Added
- **Self-hosting reverse proxy** — `applire-nginx` image with baked-in config plus a
  pull-based `docker-compose.yml` for self-hosters and a build-from-source
  `docker-compose.override.yml` for development.
- Release pipeline now publishes `applire-backend`, `applire-frontend`, and `applire-nginx`
  images to GHCR.

### Fixed
- API routing and CORS now work for non-localhost deployments.
- Made the env file optional with a `DATABASE_URL` default for platform deployments;
  renamed `.env.dev` → `.env`.

### Changed
- Bumped `next` 15.3.6 → 15.5.18, `next-intl` 4.9.1 → 4.9.2.

## [0.31.0-beta] – 2026-05-13 (First public release)

### Added
- AI-powered CV tailoring for the DACH job market (Germany, Austria, Switzerland)
- CV section editor with smart gap analysis and interview preparation
- Job description URL ingestion with skill extraction
- Cover letter generation
- Multilingual UI (de/en) via next-intl
- CV export to PDF with multiple color profiles and templates
- Photo management (upload, crop, remove)
- LLM review layer with OpenRouter / Mistral AI support
- Comprehensive CI/CD pipeline (GitHub Actions, GHCR)
- Docker Compose setup for self-hosting
- Offline mode with service worker
- MCP server integration (Kaile agent channel)
- AGPL-3.0 Community Edition open-source release

### Tech Stack
- Backend: FastAPI 0.115, Python 3.12, SQLAlchemy 2, Alembic
- Frontend: Next.js 15.2, React 19, TypeScript 5, Tailwind CSS 4
- AI: OpenRouter (multi-model), Mistral AI, MCP tool integration
- Database: SQLite (dev), PostgreSQL (prod)

[Unreleased]: https://github.com/Applire/Applire/compare/v0.35.0-beta...HEAD
[0.35.0-beta]: https://github.com/Applire/Applire/compare/v0.34.0-beta...v0.35.0-beta
[0.34.0-beta]: https://github.com/Applire/Applire/compare/v0.33.1-beta...v0.34.0-beta
[0.33.1-beta]: https://github.com/Applire/Applire/compare/v0.32.4-beta...v0.33.1-beta
[0.32.0-beta]: https://github.com/Applire/Applire/compare/v0.31.2-beta...v0.32.4-beta
[0.31.0-beta]: https://github.com/Applire/Applire/releases/tag/v0.31.0-beta
